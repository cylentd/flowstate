"""Check free space, manage scratch jobs and assets, sample frames and review sweeps."""

import argparse
from collections import Counter
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from typing import BinaryIO


TEMP_KEYS = ("TMP", "TEMP", "TMPDIR", "AGENT_SCRATCH")
SAMPLE_LIMIT = 12  # AC2 caps the number of frames selected before rendering.
GIB = 1024**3
# AC5 thresholds apply independently to both volumes, before rounding for display.
WARN_GIB = 100
MIN_GIB = 50
ROW_FIELDS = ("repo", "folder", "path", "action", "reason", "outcome")
PROTECTED_REASONS = {
    "open ledger item",
    "open T3 thread",
    "recent activity",
    "locked",
    "in use by a running process",
    "served by the dev server",
    "mid-operation (rebase, merge, cherry-pick, revert or bisect)",
}


def unique_fields(pairs: list[tuple[str, object]]) -> dict:
    # Duplicate keys could silently replace a scratch root or hide sweep rows.
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON object field")
    return fields


def reject_constant(token: str) -> None:
    raise ValueError(f"Invalid JSON number {token}")


def read_object(path: Path, label: str, *, optional: bool = False) -> dict:
    try:
        with regular_file(path.absolute(), label) as stream:
            data = json.loads(
                stream.read().decode("utf-8-sig"),
                object_pairs_hook=unique_fields,
                parse_constant=reject_constant,
            )
    except (OSError, ValueError, RecursionError) as exc:
        if optional and isinstance(exc, FileNotFoundError):
            return {}
        raise ValueError(f"Cannot read {label} {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {label} {path}")
    return data


def storage_config(override: Path | None) -> dict:
    if override is not None:
        return read_object(override, "config")
    path = Path.home() / ".flowstate" / "config.json"
    config = read_object(path, "config", optional=True).get("agent_storage", {})
    if not isinstance(config, dict):
        raise ValueError("Expected an agent_storage object in the Flowstate config")
    return config


def config_path(config: dict, field: str) -> Path:
    value = config.get(field)
    if not isinstance(value, str) or "\0" in value:
        raise ValueError(f"Invalid config path for {field}")
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError(f"Config field {field} requires an absolute path without '..'")
    return path


def unlinked_stat(path: Path, label: str) -> os.stat_result:
    info = path.lstat()
    attributes = getattr(info, "st_file_attributes", 0)
    if stat.S_ISLNK(info.st_mode) or (attributes and attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError(f"Link or reparse point in {label}: {path}")
    return info


def check_directory(path: Path, label: str) -> None:
    # Inspect each component before advancing. Resolving first would hide links.
    for component in (*reversed(path.parents), path):
        info = unlinked_stat(component, label)
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"{label} component is not a directory: {component}")


@contextmanager
def regular_file(path: Path, label: str):
    check_directory(path.parent, label)
    info = unlinked_stat(path, label)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Expected a regular file for {label}: {path}")
    if info.st_nlink != 1:
        raise ValueError(f"Hard link in {label}: {path}")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(info, opened) or opened.st_nlink != 1:
            raise ValueError(f"{label} changed while opening {path}")
        yield stream


def check_space(root: Path) -> str:
    readings = []
    errors = []
    for label, path in (("home", Path.home()), ("scratch", root)):
        try:
            check_directory(path, label)
            free = shutil.disk_usage(path).free
        except (OSError, ValueError) as exc:
            errors.append(f"Cannot check {label} volume {path}: {exc}")
            continue
        # Round down so even one byte below a threshold reads below it.
        reading = f"{label}: {free // GIB} GiB free ({path})"
        readings.append(reading)
        if free < WARN_GIB * GIB:
            print(f"Warning: {reading}, below {WARN_GIB} GiB", file=sys.stderr)
        if free < MIN_GIB * GIB:
            errors.append(f"{label} volume {path} requires at least {MIN_GIB} GiB free")
    if errors:
        raise ValueError("\n".join(errors))
    return "\n".join(readings)


def new_job(root: Path, job: str) -> Path:
    # Keep slugs portable, including when a job is moved to Windows.
    reserved = re.fullmatch(r"CON|PRN|AUX|NUL|(?:COM|LPT)[1-9]", job, re.I)
    if reserved or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", job):
        raise ValueError("Use a job slug starting with a letter or digit")
    return Path(tempfile.mkdtemp(dir=root, prefix=job + "-"))


def run_job(root: Path, job: str, command: list[str]) -> int:
    if not command or not command[0].strip():
        raise ValueError("Expected run JOB -- COMMAND [ARG ...]")
    # Windows can implicitly launch a command interpreter for batch files.
    if os.name == "nt" and command[0].rstrip(" .").lower().endswith((".bat", ".cmd")):
        raise ValueError("Run an executable directly instead of a batch file")
    directory = new_job(root, job)
    env = os.environ.copy()
    env.update(dict.fromkeys(TEMP_KEYS, str(directory)))
    try:
        child = subprocess.Popen(command, env=env, shell=False)
    except (OSError, ValueError):
        directory.rmdir()  # Only the empty directory from this failed launch.
        raise
    with child:
        return child.wait()


def verify_cache(path: Path, digest: str) -> None:
    with regular_file(path, "cache entry") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"Cache digest mismatch for {path}")


def publish_asset(source: BinaryIO, entry: Path) -> None:
    check_directory(entry.parent, "cache")
    stage = tempfile.NamedTemporaryFile(dir=entry.parent, prefix=".partial-", delete=False)
    pending = Path(stage.name)
    try:
        with stage:
            shutil.copyfileobj(source, stage)
        verify_cache(pending, entry.name)
        try:
            # Only Windows rename refuses to replace an existing destination.
            # On POSIX link the verified inode, then drop its staging name.
            if os.name == "nt":
                pending.rename(entry)
                pending = None
            else:
                os.link(pending, entry)
        except FileExistsError:
            # A concurrent writer won. Its bytes need the same check as any hit.
            verify_cache(entry, entry.name)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def cache_asset(root: Path, source: Path) -> Path:
    source = source.absolute()
    with regular_file(source, "asset source") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        cache = root / "cache"
        check_directory(root, "scratch root")
        try:
            cache.mkdir()
        except FileExistsError:
            check_directory(cache, "cache")
        entry = cache / digest
        try:
            verify_cache(entry, digest)
        except FileNotFoundError:
            stream.seek(0)
            publish_asset(stream, entry)
    return entry


def sample_frames(value: str) -> range | list[int]:
    if not value.isdecimal() or (count := int(value)) < 1:
        raise ValueError("Frame count must be a positive integer")
    if count <= SAMPLE_LIMIT:
        return range(count)
    # Integer interpolation keeps both endpoints exact, even for huge counts.
    return [i * (count - 1) // (SAMPLE_LIMIT - 1) for i in range(SAMPLE_LIMIT)]


def validate_row(row: dict, index: int) -> None:
    if not isinstance(row, dict):
        raise ValueError(f"Expected an object at sweep report rows[{index}]")
    for field in ROW_FIELDS:
        if not isinstance(row.get(field), str) or not row[field].strip():
            raise ValueError(f"Invalid sweep report rows[{index}].{field}")
    if "branch" not in row or not isinstance(row["branch"], (str, type(None))):
        raise ValueError(f"Invalid sweep report rows[{index}].branch")


def review(report: dict) -> dict:
    rows = report.get("rows")
    if not isinstance(report.get("summary"), str) or not isinstance(rows, list):
        raise ValueError("Sweep report requires a string summary and a rows array")
    outcomes = Counter()
    manual = []
    protected = []
    for index, row in enumerate(rows):
        validate_row(row, index)
        outcome = row["outcome"]
        outcomes[outcome] += 1
        # The sweep reports "saved" after preserving a branch and removing the copy.
        if outcome in ("removed", "saved"):
            continue
        item = {"path": row["path"], "reason": row["reason"]}
        if outcome in ("keep", "skip") and row["reason"] in PROTECTED_REASONS:
            protected.append(item)
        else:
            manual.append(item)
    return {"outcomes": outcomes, "manual_review": manual, "protected": protected}


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, allow_abbrev=False,
        usage="%(prog)s [--config FILE] {status | start JOB | run JOB -- COMMAND ... | "
              "asset FILE | sample COUNT | review}",
    )
    parser.add_argument("--config", type=Path, metavar="FILE", help="Use a standalone storage config")
    parser.add_argument("command", choices=("status", "start", "run", "asset", "sample", "review"))
    parser.add_argument("operands", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.command == "sample":
        if len(args.operands) != 1:
            parser.error("Expected sample COUNT")
        print(*sample_frames(args.operands[0]))
        return 0

    config = storage_config(args.config)
    if "sweep_report" in config:
        report = config_path(config, "sweep_report")
    else:
        report = Path.home() / ".agent-jobs" / "worktree-sweep.json"
    if args.command == "review":
        if args.operands:
            parser.error("Expected review without arguments")
        print(json.dumps(review(read_object(report, "sweep report"))))
        return 0

    root = config_path(config, "scratch_root")
    status = check_space(root)
    match [args.command, *args.operands]:
        case ["status"]:
            print(status)
        case ["asset", source]:
            print(cache_asset(root, Path(source)))
        case ["start", job]:
            print(new_job(root, job))
        case ["run", job, "--", *command]:
            return run_job(root, job, command)
        case _:
            parser.error("Invalid arguments for " + args.command)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError) as error:
        print(f"storage: {error}", file=sys.stderr)
        sys.exit(1)
