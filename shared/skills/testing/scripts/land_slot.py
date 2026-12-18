"""Per-repo land slot: suites from different lands in the same repo run one at a time.

Overlapping suites in one repo made every run much slower, while lands in different repos
(for example flowstate and demo-app) stay independent. A holder takes a slot file under its
repo's slot directory for the length of its suites; the next one waits. Slots free themselves
when their owner dies.
Use: python land_slot.py run [--repo PATH] -- COMMAND ARGS...
"""
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import psutil
from constants_landing import (
    DEFAULT_SLOTS,
    GIT_REPO_TIMEOUT_SECONDS,
    REPO_KEY_HASH_LENGTH,
    RUN_ARGS_MIN,
    SLOT_POLL_SECONDS,
    SLOTS_ENV,
    SLOTS_HOME,
)


def slot_count(env=None):
    """Slots from LAND_SLOTS; a missing or bad value means the default."""
    text = (os.environ if env is None else env).get(SLOTS_ENV, "")
    return int(text) if text.isdigit() and int(text) >= 1 else DEFAULT_SLOTS


def repo_key(repo):
    """Stable per-repo directory key shared across worktrees of the same Git repo."""
    target = Path(repo).resolve()
    try:
        done = subprocess.run(
            ["git", "-C", str(target), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True, text=True, timeout=GIT_REPO_TIMEOUT_SECONDS,
        )
        if done.returncode == 0 and done.stdout.strip():
            common = Path(done.stdout.strip()).resolve()
            target = common.parent if common.name == ".git" else common
    except (OSError, subprocess.SubprocessError):
        pass  # swallow-ok: non-git path falls back to the resolved directory key
    label = re.sub(r"[^A-Za-z0-9._-]+", "_", target.name).strip("._") or "repo"
    digest = hashlib.sha256(os.path.normcase(str(target)).encode("utf-8")).hexdigest()[:REPO_KEY_HASH_LENGTH]
    return f"{label}-{digest}"


def slot_root(base=None, repo=None):
    """Slot directory for `repo` under `base` (or LAND_SLOTS_HOME / SLOTS_HOME)."""
    root = Path(base) if base is not None else Path(os.environ.get("LAND_SLOTS_HOME") or SLOTS_HOME)
    return root if repo is None else root / repo_key(repo)


def me():
    return {"pid": os.getpid(), "started": psutil.Process().create_time()}


def is_alive(owner):
    try:
        return psutil.Process(owner["pid"]).create_time() == owner["started"]
    except (psutil.Error, KeyError, TypeError):
        return False


def read_owner(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def try_take(path, owner, alive):
    """Create the slot file for `owner`; False when a live owner holds it."""
    for _ in range(2):
        try:
            with open(path, "x", encoding="utf-8") as handle:
                json.dump(owner, handle)
            return True
        except FileExistsError:
            holder = read_owner(path)
            if holder is not None and alive(holder):
                return False
            path.unlink(missing_ok=True)
    return False


def acquire(root, count, owner, sleep=time.sleep, alive=is_alive, say=print):
    """Take the first free slot under `root`, waiting for one. The slot file's path."""
    root.mkdir(parents=True, exist_ok=True)
    announced = False
    while True:
        for index in range(count):
            path = root / f"slot-{index}.json"
            if try_take(path, owner, alive):
                return path
        if not announced:
            holders = [read_owner(root / f"slot-{i}.json") or {} for i in range(count)]
            say(f"land slot: waiting for a free slot ({count}); held by PID {', '.join(str(h.get('pid')) for h in holders)}")
            announced = True
        sleep(SLOT_POLL_SECONDS)


def release(path):
    path.unlink(missing_ok=True)


def run_in_slot(command, root, count, runner=lambda command: subprocess.run(command).returncode, **options):
    """Run `command` while holding a slot; its exit code."""
    slot = acquire(root, count, me(), **options)
    try:
        return runner(command)
    finally:
        release(slot)


@contextlib.contextmanager
def holding(repo=None):
    """Hold a slot from the environment's settings (scoped to `repo` when given) for the block."""
    slot = acquire(slot_root(repo=repo), slot_count(), me())
    try:
        yield
    finally:
        release(slot)


def _parse_run_args(args):
    """Parse `run [--repo PATH] -- COMMAND ARGS...` into `(repo, command)` or `None`."""
    if len(args) < RUN_ARGS_MIN or args[0] != "run" or "--" not in args:
        return None
    sep = args.index("--")
    opts, command = args[1:sep], args[sep + 1:]
    if not command:
        return None
    if not opts:
        return Path.cwd(), command
    if len(opts) == 2 and opts[0] == "--repo":
        return Path(opts[1]), command
    return None


def main(argv=None):
    parsed = _parse_run_args(list(sys.argv[1:] if argv is None else argv))
    if parsed is None:
        print("usage: land_slot.py run [--repo PATH] -- COMMAND ARGS...", file=sys.stderr)
        return 2
    repo, command = parsed
    return run_in_slot(command, slot_root(repo=repo), slot_count())


if __name__ == "__main__":
    sys.exit(main())
