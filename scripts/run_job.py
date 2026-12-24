"""run-job.ps1 for macOS: move ~/.agent-config-code to origin/main, then run a job's script from it.

Usage: python run_job.py scripts/<job>.py [args...]
A failed fetch is not fatal: the job runs on the copy already there.
"""
from pathlib import Path
import subprocess
import sys

from repo_home import repo_home

CODE = ".agent-config-code"
GIT_TIMEOUT_S = 120
JOB_TIMEOUT_S = 2 * 60 * 60  # the limit register-jobs.ps1 sets


def _git(path, *args):
    """git's output, or None after printing why it failed."""
    try:
        done = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, timeout=GIT_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"run_job: git {args[0]}: {error}", file=sys.stderr)
        return None
    if done.returncode:
        print(f"run_job: git {args[0]}: {done.stderr.strip()}", file=sys.stderr)
        return None
    return done.stdout.strip()


def refresh(home):
    """Bring the detached copy to origin/main and return its path."""
    repo, code = repo_home(home), home / CODE
    _git(repo, "fetch", "--quiet", "origin", "main")
    if not (code / ".git").exists():
        _git(repo, "worktree", "add", "--quiet", "--detach", str(code), "origin/main")
        return code
    want = _git(repo, "rev-parse", "origin/main")
    if want and want != _git(code, "rev-parse", "HEAD"):
        _git(code, "checkout", "--quiet", "--detach", "--force", want)
    return code


def run(home, argv):
    script = refresh(home) / argv[0]
    try:
        return subprocess.run([sys.executable, str(script), *argv[1:]], timeout=JOB_TIMEOUT_S).returncode
    except subprocess.TimeoutExpired:
        print(f"run_job: {argv[0]} stopped after {JOB_TIMEOUT_S}s", file=sys.stderr)
        return 1


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sys.exit(run(Path.home(), sys.argv[1:]))
