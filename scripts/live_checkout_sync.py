"""Fast-forward the live flowstate checkout to origin/main between lands.

Usage: python scripts/live_checkout_sync.py --repo ROOT [--ref origin/main | --before-dispatch] [--log FILE]
Why: merges made outside a local land (remote merges, cloud PRs) left the live checkout behind. This
fetches, then reuses land_worktree's fast-forward and loud skip line. See the live-checkout-sync job
in jobs.ps1. Scheduled mode reports a skip without failing. The pre-dispatch mode requires a ready checkout.
It also runs install.py when ROOT is the Flowstate checkout this machine is installed from, so settings and
generated files follow the update. An install problem is reported and never blocks worker setup.
"""
import argparse
import os
import shlex
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "testsched"))
import land_worktree as lw  # noqa: E402
from testsched.gitproc import git_raw, run_process  # noqa: E402

DEFAULT_REF = "origin/main"
SHORT = 9  # abbreviated commit length in the one-line status
DISPATCH_REMOTE_TIMEOUT_S = 30  # A slow origin must not stall worker setup indefinitely.
INSTALL_TIMEOUT_S = 45  # Below the 60 s that another update waits for the post-land lock.


def say(line, log):
    """Print the line and, when a log path is given, append it so the job log moves every run."""
    print(line, flush=True)
    if log:
        os.makedirs(os.path.dirname(os.path.abspath(log)), exist_ok=True)
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(f"{datetime.now().isoformat(timespec='seconds')} {line}\n")


def sync(root, ref, log=None):
    """Fetch, fast-forward and report. Returns the process exit code."""
    code, output = git_raw(root, "fetch", "origin")
    if code:
        say(f"LIVE CHECKOUT BEHIND: {root} cannot fetch origin: {output.strip()}", log)
        return 1
    target = lw.git(root, "rev-parse", ref)
    before = lw.git(root, "rev-parse", "HEAD")
    reason = lw.refresh_installed_main(root, target)
    lw.report_live_checkout(root, target, reason)
    after = lw.git(root, "rev-parse", "HEAD")
    state = f"skipped: {reason}" if reason else "fast-forwarded" if after != before else "already level"
    say(f"live-checkout-sync: {root} at {after[:SHORT]} ({state})", log)
    return 0


def dispatch_remote_git(root, *args):
    """Run pre-dispatch remote Git without credential prompts. Parse successful stdout only."""
    command = f"git {' '.join(args)}"
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", SSH_ASKPASS_REQUIRE="never")
    stream_options = dict(mode="w+t", encoding="utf-8", errors="replace")
    try:
        # A child that outlives Git can hold an output pipe open on Windows.
        with tempfile.TemporaryFile(**stream_options) as stdout, tempfile.TemporaryFile(**stream_options) as stderr:
            # OpenSSH can open a controlling terminal even with stdin closed.
            result = run_process(["git", "-C", str(root), *args], default=subprocess.run,
                                 stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                                 env=env, timeout=DISPATCH_REMOTE_TIMEOUT_S,
                                 start_new_session=os.name != "nt",
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            stdout.seek(0)
            output = stdout.read().strip()
            if result.returncode:
                stderr.seek(0)
                raise ValueError(f"{command} failed: {stderr.read().strip() or output}")
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"{command} timed out after {DISPATCH_REMOTE_TIMEOUT_S}s") from exc
    return output


def dispatch_default(root):
    """Read the default branch and commit from the configured origin."""
    lw.git(root, "remote", "get-url", "origin")
    advertised = dispatch_remote_git(root, "ls-remote", "--symref", "--exit-code", "origin", "HEAD")
    ref_line, _, oid_line = advertised.partition("\n")
    ref = ref_line.removeprefix("ref: ").removesuffix("\tHEAD")
    if not (ref.startswith("refs/heads/") and oid_line.endswith("\tHEAD")):
        raise ValueError("origin HEAD does not identify a default branch and commit")
    return ref, oid_line.removesuffix("\tHEAD")


def require_dispatch_checkout(root, branch):
    if lw.git(root, "branch", "--show-current") != branch:
        raise ValueError(f"expected local default branch {branch}")
    if lw.has_tracked_changes(root):  # Untracked files pass; the ff-only merge refuses a collision.
        raise ValueError("checkout has local changes or an in-progress Git operation")
    return lw.git(root, "rev-parse", "--verify", "HEAD")


def dispatch_refresh(root):
    ref, advertised = dispatch_default(root)
    branch = ref.removeprefix("refs/heads/")
    before = require_dispatch_checkout(root, branch)
    dispatch_remote_git(root, "fetch", "--no-tags", "--no-recurse-submodules", "--", "origin", ref)
    target = lw.git(root, "rev-parse", "--verify", "FETCH_HEAD^{commit}")
    if advertised != target:
        raise ValueError("origin default moved during fetch")
    if require_dispatch_checkout(root, branch) != before:
        raise ValueError("local default moved during fetch")
    if before == target:
        return "already level"
    if not lw.ancestor(root, before, target):
        reason = "ahead of" if lw.ancestor(root, target, before) else "diverged from"
        raise ValueError(f"local default is {reason} origin/{branch}")
    lw.git(root, "merge", "--quiet", "--ff-only", "--no-autostash", "--no-overwrite-ignore", target)
    return "fast-forwarded"


def installed_python(home):
    """The Python in the installed hook commands, or None when Flowstate is not installed here. The installer
    writes the Python that runs it into every hook command, so another one would rewrite them all."""
    from install_settings import BASELINE, command_entries, load_object
    saved = home / ".flowstate" / BASELINE
    if not saved.is_file():
        return None
    command = next(command_entries(load_object(saved.read_bytes())), {}).get("command")
    return shlex.split(command)[0] if command else None


def run_installer(root, python):
    """Run install.py from the updated checkout. Returns the changes it made."""
    try:
        result = run_process([python, os.path.join(root, "install.py")], default=subprocess.run, cwd=root,
                             capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                             timeout=INSTALL_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"install.py timed out after {INSTALL_TIMEOUT_S}s") from exc
    if result.returncode:
        lines = (result.stderr or result.stdout).strip().splitlines()
        raise ValueError(lines[-1] if lines else f"install.py exited with {result.returncode}")
    return [line for line in result.stdout.splitlines() if line.startswith("FIX ")]


def refresh_install(root, log):
    """Bring this machine's installed files in step with its Flowstate checkout."""
    try:
        # Loaded here so a problem in the installer's code cannot stop worker setup or the scheduled sync.
        from repo_home import repo_home
        home, root = Path.home(), os.path.abspath(root)
        python = installed_python(home) if repo_home(home).resolve() == Path(root).resolve() else None
        if python:
            changes = run_installer(root, python)
            say(f"Flowstate install: {'; '.join(changes) or 'up to date'}", log)
    except (ImportError, SyntaxError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        say(f"FLOWSTATE INSTALL OUT OF DATE: {root}: {exc}. Workers can start. Run install.py --check there.", log)


def sync_before_dispatch(root, log):
    try:
        with lw.postland_state.postland_lock(root):
            state = dispatch_refresh(root)
            refresh_install(root, log)
    except (OSError, RuntimeError, ValueError) as exc:
        say(f"Mac worker setup refused: {root}: {exc}", log)
        return 1
    say(f"Mac worker setup ready: {root} ({state})", log)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--ref", default=DEFAULT_REF)
    mode.add_argument("--before-dispatch", action="store_true",
                      help="require the local default without tracked changes, fast-forward to origin, "
                           "and fail if unsuitable")
    parser.add_argument("--log", help="append each run's status line to this file (the job log)")
    args = parser.parse_args(argv)
    if args.before_dispatch:
        return sync_before_dispatch(args.repo, args.log)
    return sync(args.repo, args.ref, args.log)


if __name__ == "__main__":
    sys.exit(main())
