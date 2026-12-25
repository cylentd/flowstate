"""Record one land attempt across the runner, land.ps1 and git-land.sh.

For a direct PowerShell land, set AGENT_LAND_TIMER to this script's absolute
path and set AGENT_LAND_RUN from `python $env:AGENT_LAND_TIMER start $repo`.
Use `python $env:AGENT_LAND_TIMER inherited` to verify the inherited state
belongs to a live bounded runner in this process tree. Before a stage use
`python $env:AGENT_LAND_TIMER stage suites`. The next stage ends the previous
one, or call `end` explicitly. The owner alone calls `finish failed|ok`.
git-land.sh sends its successful JSON row to `landed <unix-seconds>` on stdin.
State lives beside AGENT_TIMELOG so a surviving runner can read it after a kill.
A run takes commands from its own repository (any of its worktrees) only, so a fake
land in a test cannot write into the live run it inherited. The caller is the working
directory; a script that may run from elsewhere passes `--caller $repo` before the command.
Testsched adds an optional `failure` object (suite and bounded diagnostic labels) at
its first terminal test decision. The failed or killed row copies it from the journal.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, suppress
from datetime import datetime, timezone
from pathlib import Path

from gate_log import git_out, repo_name

RUN_ENV = "AGENT_LAND_RUN"
TIMER_ENV = "AGENT_LAND_TIMER"
LANE_ENV = "AGENT_LAND_LANE"
RUN_ID = "run_id"
STAGES = "stages"
STAGE = "stage"
STAGE_STARTED = "stage_started"
STARTED = "started"
RESULT = "result"
LANDED = "landed"
FAILED = "failed"
FAILURE = "failure"
KILLED = "killed"
OK = "ok"
PREFLIGHT = "preflight"
OWNER = "owner"
RECOVERY_LOG = "recovery_log"
BOUNDED_ENV = "AGENT_BOUNDED_LAND_RUN"
PARENT_RUN = "parent_run_id"
REPO_ID = "repo_id"
INHERITED = "inherited"
# Budget under 1,000 characters for the ten pytest phase and ID strings per suite (#1118).
MAX_TEST_ID_CHARS = 96
TRUNCATION_MARK = "..."
ORPHAN_SUITE_GLOB = "land-*.run.suite-*"
DEFAULT_ORPHAN_AGE_S = 3600
MAX_FAILURE_LABEL_BYTES = 64  # ASCII suite label, without command arguments or paths.
MAX_FAILURE_LINES = 3  # Distinct canonical diagnostic labels, without messages.
_SUITE_LABEL = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]*")
_FAILURE_LABELS = frozenset({"AssertionError", "ImportError", "ModuleNotFoundError", "TypeError",
                             "ValueError", "RuntimeError", "Error", "Command failed"})


def log_path():
    override = os.environ.get("AGENT_TIMELOG")
    return Path(override) if override else Path.home() / ".agent-timelog" / "lands.jsonl"


@contextmanager
def warn_on_error():
    try:
        yield
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"land timing: {error}", file=sys.stderr)


def repo_id(path):
    """The git common dir: shared by a repository's worktrees, distinct for every other repository."""
    common = git_out(str(path), "rev-parse", "--path-format=absolute", "--git-common-dir")
    return os.path.normcase(os.path.realpath(common)) if common else None


def refusal(path, caller):
    """Why `caller` may not touch the run at `path`, or None when both are the same repository."""
    try:
        recorded = read_state(path).get(REPO_ID)
        here = repo_id(caller)
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError) as error:
        return str(error)
    if here is None or here != recorded:
        return f"ignored a command from another repository ({caller.resolve()})"
    return None


def begin(repo, owner=None, *, recovery_log=None):
    with warn_on_error():
        now = time.time()
        started = int(now)
        if not repo.is_dir():
            return None
        if not (identity := repo_id(repo)):
            return None
        branch = git_out(str(repo), "rev-parse", "--abbrev-ref", "HEAD") or "HEAD"
        state = {"repo": repo_name(str(repo)), REPO_ID: identity, "branch": branch, STARTED: started,
                 STAGE: PREFLIGHT, STAGE_STARTED: started, STAGES: {}}
        if owner is not None:
            state[OWNER] = {"pid": owner, "recorded_at": now}
        if recovery_log is not None:
            state[RECOVERY_LOG] = str(recovery_log)
        elif parent_run := os.environ.get(BOUNDED_ENV):
            parent_path = Path(parent_run)
            if not refusal(parent_path, repo):
                state[PARENT_RUN] = parent_path.name
        if lane := os.environ.get(LANE_ENV):
            state["lane"] = lane
        parent = log_path().resolve().parent
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=parent, prefix="land-", suffix=".new", delete=False) as file:
            file.write(json.dumps(state).encode("utf-8"))
        pending = Path(file.name)
        return pending.replace(pending.with_suffix(".run"))


@contextmanager
def recording(repo, *, recovery_log=None):
    # The top-level owner outlives all of the child commands on this run.
    previous = {key: os.environ.get(key) for key in (RUN_ENV, TIMER_ENV, BOUNDED_ENV)}
    path = begin(repo, owner=os.getpid(), recovery_log=recovery_log)
    if path:
        os.environ.update({RUN_ENV: path.as_posix(), TIMER_ENV: Path(__file__).resolve().as_posix()})
        if recovery_log is not None:
            os.environ[BOUNDED_ENV] = path.as_posix()
    try:
        yield path
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def read_state(path):
    return json.loads(path.read_bytes())


def child_path(path):
    return path.with_suffix(".child")


def write_state(path, state, *, sync=False):
    pending = path.with_name(path.name + ".tmp")
    with pending.open("w", encoding="utf-8") as file:
        file.write(json.dumps(state))
        if sync:
            file.flush()
            os.fsync(file.fileno())
    pending.replace(path)


def unverified(error):
    cause = " ".join(f"{type(error).__name__}: {error}".split())
    print(f"land timing: cannot verify the inherited run ({cause}); starting a fresh run", file=sys.stderr)
    return False


def inherited(path):
    with suppress(OSError, ValueError, KeyError, TypeError):
        owner = read_state(path)[OWNER]
        try:
            import psutil
        except ImportError as error:
            return unverified(error)
        try:
            return any(parent.pid == owner["pid"] and parent.create_time() <= owner["recorded_at"]
                       and parent.is_running() and parent.status() != psutil.STATUS_ZOMBIE
                       for parent in psutil.Process().parents())
        except psutil.Error as error:
            return unverified(error)
    return False


def close_stage(state, now):
    started = state.pop(STAGE_STARTED, None)
    if started is not None:
        stages = state[STAGES]
        name = state[STAGE]
        stages[name] = stages.get(name, 0) + max(0, now - started)


def mark(path, name, now=None):
    if not path:
        return
    with warn_on_error():
        now = int(time.time()) if now is None else now
        state = read_state(path)
        close_stage(state, now)
        if name:
            state.update({STAGE: name, STAGE_STARTED: now})
        write_state(path, state)


def suite_run(caller):
    """Return the active run only when it belongs to the suite runner's repository."""
    if active := os.environ.get(RUN_ENV):
        path = Path(active)
        if why := refusal(path, caller):
            print(f"land timing: {why}", file=sys.stderr)
        else:
            return path
    return None


def _short_test_id(test_id):
    if len(test_id) <= MAX_TEST_ID_CHARS:
        return test_id
    return test_id[:MAX_TEST_ID_CHARS - len(TRUNCATION_MARK)] + TRUNCATION_MARK


def record_suite(path, name, seconds, slowest):
    """Save a completed suite without sharing a writable file across batch checks or workers."""
    entry = {"name": name, "wall_s": round(seconds, 3)}
    if slowest is not None:
        entry["slowest"] = [(seconds, _short_test_id(test_id)) for seconds, test_id in slowest]
    with warn_on_error():
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f"{path.name}.suite-", delete=False) as receipt:
            receipt.write(json.dumps(entry).encode("utf-8"))


def record_failure(path, suite, lines):
    """Validate and commit testsched's first terminal failure."""
    with warn_on_error():
        valid_suite = len(suite) <= MAX_FAILURE_LABEL_BYTES and _SUITE_LABEL.fullmatch(suite)
        valid_lines = (1 <= len(lines) <= MAX_FAILURE_LINES and len(set(lines)) == len(lines)
                       and _FAILURE_LABELS.issuperset(lines))
        if not (valid_suite and valid_lines):
            raise ValueError("invalid test failure receipt")
        state = read_state(path)
        if FAILURE in state:
            return
        state[FAILURE] = {"suite": suite, "lines": lines}
        write_state(path, state, sync=True)


def _suite_receipts(path):
    return path.parent.glob(f"{path.name}.suite-*")


def _suite_times(path):
    """Keep the slowest completed run of each suite, including its own pytest durations."""
    suites = {}
    for receipt in _suite_receipts(path):
        with warn_on_error():
            entry = json.loads(receipt.read_bytes())
            name = entry.pop("name")
            if name not in suites or entry["wall_s"] > suites[name]["wall_s"]:
                suites[name] = entry
    return suites


@contextmanager
def log_lock(path, purpose):
    # Keep the lock file so all callers lock the same inode after a crash.
    with path.with_name(f"{path.name}.{purpose}.lock").open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _drop_test_ids(suites):
    """Keep only the durations: a pytest ID can carry parameter data a stored record must not hold."""
    for entry in suites.values():
        if "slowest" in entry:
            entry["slowest"] = [[seconds] for seconds, _ in entry["slowest"]]


def append(path, row, result, now=None):
    state = read_state(path)
    if now is not None:
        close_stage(state, now)
        row["run_s"] = max(0, now - state[STARTED])
    row.update({RUN_ID: path.name, REPO_ID: state[REPO_ID], RESULT: result, STAGES: state[STAGES]})
    if parent := state.get(PARENT_RUN):
        row[PARENT_RUN] = parent
    if lane := state.get("lane"):
        row["lane"] = lane
    if suites := _suite_times(path):
        if result in (FAILED, KILLED):
            _drop_test_ids(suites)
        row["suites"] = suites
    if result in (FAILED, KILLED) and FAILURE in state:
        row[FAILURE] = state[FAILURE]
    target = log_path().resolve()
    with log_lock(target, "write"), target.open("a+b", buffering=0) as log:
        record = (json.dumps(row) + "\n").encode("utf-8")
        if log.seek(0, os.SEEK_END):
            log.seek(-1, os.SEEK_END)
            if log.read(1) != b"\n":
                record = b"\n" + record
        if log.write(record) != len(record):
            raise OSError("incomplete land outcome append")
        os.fsync(log.fileno())


def sync_log():
    """Make an existing outcome durable before its journal is removed."""
    target = log_path().resolve()
    with log_lock(target, "write"), target.open("r+b") as log:
        os.fsync(log.fileno())


def log_offset():
    """Snapshot the byte length so even rows written in the same second stay distinct."""
    with warn_on_error():
        try:
            return log_path().stat().st_size
        except FileNotFoundError:
            return 0


def has_row(path, *, since=None):
    state = read_state(path) if since is not None else None
    try:
        with log_path().open("rb") as log:
            if since is not None:
                log.seek(since)
            for line in log:
                with suppress(ValueError):
                    row = json.loads(line)
                    if not isinstance(row, dict):
                        continue
                    if path.name in (row.get(RUN_ID), row.get(PARENT_RUN)):
                        return True
                    # A child that cannot verify inheritance records its own terminal row.
                    if (state is not None and row.get(RESULT) in (FAILED, KILLED, LANDED)
                            and row.get(REPO_ID) and row[REPO_ID] == state.get(REPO_ID)
                            and row.get("branch") == state["branch"]):
                        return True
    except FileNotFoundError:
        pass
    return False


def sweep_orphaned_suite_files(directory=None, *, max_age_s=DEFAULT_ORPHAN_AGE_S, now=None):
    """Remove stale orphaned land-*.run.suite-* temp files older than max_age_s."""
    target = log_path().resolve().parent if directory is None else Path(directory)
    if not target.is_dir():
        return []
    cutoff = (time.time() if now is None else now) - max_age_s
    removed = []
    for entry in target.glob(ORPHAN_SUITE_GLOB):
        with suppress(OSError):
            if entry.is_symlink() or not entry.is_file():
                continue
            run_name, _, _ = entry.name.rpartition(".suite-")
            if (target / run_name).exists():
                continue
            if entry.stat().st_mtime <= cutoff:
                entry.unlink(missing_ok=True)
                removed.append(entry)
    return removed


def cleanup(path):
    child = child_path(path)
    for entry in (path, path.with_suffix(".tmp"), path.with_name(path.name + ".tmp"), child,
                  child.with_name(child.name + ".tmp"), *_suite_receipts(path)):
        with suppress(OSError):
            entry.unlink(missing_ok=True)


def finish(path, result, *, since=None, now=None):
    if not path:
        return
    with warn_on_error():
        if has_row(path, since=since):
            sync_log()
        elif result != OK:
            state = read_state(path)
            now = int(time.time()) if now is None else now
            row = {key: state[key] for key in ("repo", "branch", STAGE)}
            row["finished"] = datetime.fromtimestamp(now, timezone.utc).isoformat()
            append(path, row, result, now)
        cleanup(path)
        sweep_orphaned_suite_files(path.parent)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--caller", type=Path, default=Path("."))
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("start").add_argument("repo", type=Path)
    commands.add_parser(INHERITED)
    stage = commands.add_parser("stage")
    stage.add_argument("name")
    stage.add_argument("now", nargs="?", type=int)
    commands.add_parser("end")
    failure = commands.add_parser("test-failure")
    failure.add_argument("suite")
    failure.add_argument("lines", nargs="+")
    commands.add_parser("finish").add_argument("result", choices=(FAILED, KILLED, OK))
    commands.add_parser(LANDED).add_argument("now", type=int)
    args = parser.parse_args()
    if args.action == "start":
        if path := begin(args.repo):
            print(path.as_posix())
        return
    if not (state := os.environ.get(RUN_ENV)):
        return
    path = Path(state)
    if why := refusal(path, args.caller):
        if args.action == LANDED:  # non-zero makes git-land.sh append its own plain row
            sys.exit(f"land timing: {why}")
        print(f"land timing: {why}", file=sys.stderr)
        return
    if args.action == INHERITED:
        if inherited(path):
            print(path.as_posix())
    elif args.action == "stage":
        mark(path, args.name, args.now)
    elif args.action == "end":
        mark(path, None)
    elif args.action == "finish":
        finish(path, args.result)
    elif args.action == "test-failure":
        record_failure(path, args.suite, args.lines)
    else:
        try:
            append(path, json.load(sys.stdin), LANDED, args.now)
        except (OSError, ValueError, KeyError) as error:
            sys.exit(str(error))


if __name__ == "__main__":
    main()
