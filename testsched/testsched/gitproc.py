"""Process and git helpers for batch land (SPEC 12): each call is one child process, its output returned or
printed as one `batch:` line. No state of their own."""
import os
import pathlib
import subprocess
import sys
from contextlib import contextmanager
from contextvars import ContextVar

_process_runner = ContextVar("batch_process_runner", default=None)


@contextmanager
def using_process_runner(runner):
    token = _process_runner.set(runner)
    try:
        yield
    finally:
        _process_runner.reset(token)


def run_process(argv, *, default, **kwargs):
    runner = _process_runner.get()
    return (default if runner is None else runner)(argv, **kwargs)


def say(msg):
    print(f"batch: {msg}", flush=True)


def git_raw(worktree, *args, **env):
    """(exit code, unstripped stdout + stderr) of git in `worktree`, with `env` added to its environment."""
    try:
        out = run_process(["git", "-C", str(worktree), *args], default=subprocess.run, capture_output=True,
                             encoding="utf-8", errors="replace",
                             stdin=subprocess.DEVNULL, env=dict(os.environ, GIT_EDITOR="true", **env))
    except OSError as exc:
        return 128, str(exc)
    return out.returncode, (out.stdout or "") + (out.stderr or "")


def status_lines(worktree):
    """`git status --porcelain` lines as "XY path", rename sources dropped, untracked files listed one each."""
    code, out = git_raw(worktree, "status", "--porcelain=v1", "-z", "--untracked-files=all", GIT_OPTIONAL_LOCKS="0")
    entries, lines = out.split("\0") if code == 0 else [], []
    skip = False
    for entry in entries:
        if skip or not entry:
            skip = False
            continue
        lines.append(entry)
        skip = "R" in entry[:2] or "C" in entry[:2]
    return lines


def git_land(worktree, *, checked_head=None, checked_base=None, verified_branch=None, require_update=False):
    """`git land` in `worktree`; its exit code (scripts/git-land.sh: 0, 1, 2, 3, 4 or 5, where 5 is the
    stale-base refusal from scripts/stale_base.py). The marker tells the
    global pre-push hook this land ran its tests: `ts.py land` and the queue reach here without a land.ps1."""
    args = []
    if checked_head:
        args.extend(["--checked-head", checked_head])
    if checked_base:
        args.extend(["--checked-base", checked_base])
    if verified_branch:
        args.extend(["--verified-branch", verified_branch])
    if require_update:
        args.append("--require-update")
    code, out = git_raw(worktree, "land", *args, LAND_VIA="ts.py")
    for line in out.strip().splitlines():
        say(f"  {line}")
    return code


def _python_first(argv):
    return [sys.executable if i == 0 and a == "python" else a for i, a in enumerate(argv)]


def run(argv, cwd, extra_env=None):
    """(exit code, stdout + stderr) of one command; a leading `python` runs as this interpreter."""
    try:
        out = run_process(_python_first(argv), default=subprocess.run, cwd=str(cwd), capture_output=True,
                             encoding="utf-8", errors="replace",
                             env=dict(os.environ, **(extra_env or {})), stdin=subprocess.DEVNULL)
    except OSError as exc:
        return 127, str(exc)
    return out.returncode, (out.stdout or "") + (out.stderr or "")


DETACHED_STRIP_ENV = ("POSTLAND_INSTALL_LOCK", "POSTLAND_INSTALL_LOCK_TOKEN")


def start_detached(argv, cwd, log, extra_env=None, strip_env=()):
    """Start `argv` so it outlives this process, output to `log`."""
    log.parent.mkdir(parents=True, exist_ok=True)
    flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
    env = dict(os.environ)
    for key in (*DETACHED_STRIP_ENV, *strip_env):
        env.pop(key, None)
    for key, value in (extra_env or {}).items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    with open(log, "ab") as out:
        subprocess.Popen(_python_first(argv), cwd=str(cwd), stdout=out, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, env=env, creationflags=flags, start_new_session=os.name != "nt")


def testing_scripts():
    return os.environ.get("TESTING_SKILL") or str(pathlib.Path.home() / ".agents/skills/testing/scripts")
