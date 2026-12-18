"""Install or inspect the managed subset of a checkout's Claude settings.

Default: the Lead fragment into <repo>/.claude/settings.local.json.
--wake: the Lead fragment plus the wake fragment into <repo>/.claude/wake-home, a detached
worktree at origin/main where Flowstate ticket-wake Leads run (created when missing).
"""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

CLAUDE_DIR = Path(__file__).resolve().parents[1] / "claude"
FRAGMENT = CLAUDE_DIR / "lead-settings.local.json"
WAKE_FRAGMENT = CLAUDE_DIR / "wake-settings.local.json"
WAKE_HOME = ".claude/wake-home"
WAKE_ADD_ARGS = ["worktree", "add", "--detach", WAKE_HOME, "origin/main"]


def _refuse_worktree(candidate):
    parts = [part.casefold() for part in candidate.parts]
    if any(parent in {".claude", ".t3"} and child == "worktrees"
           for parent, child in zip(parts, parts[1:])):
        raise ValueError(f"refusing worktree target: {candidate}")


def destination(repo):
    settings = repo / ".claude/settings.local.json"
    for candidate in (settings, settings.resolve()):
        _refuse_worktree(candidate)
    if settings.resolve() != repo.resolve() / ".claude/settings.local.json":
        raise ValueError(f"refusing redirected settings: {settings}")
    return settings


def wake_destination(repo):
    """The wake home's settings file; refuses a repo that is itself a worktree or the wake home."""
    for candidate in (repo, repo.resolve()):
        _refuse_worktree(candidate)
        if candidate.parts[-2:] == tuple(Path(WAKE_HOME).parts):
            raise ValueError(f"refusing the wake home as the repo: {candidate}")
    return destination(repo / WAKE_HOME)


def merge(local, required):
    if not isinstance(local, dict):
        raise ValueError("expected a settings object")
    result = local.copy()
    for key, value in required.items():
        if isinstance(value, dict):
            result[key] = merge(local.get(key, {}), value)
        elif isinstance(value, list):
            existing = local.get(key, [])
            if not isinstance(existing, list):
                raise ValueError(f"expected an array for {key}")
            result[key] = existing + [entry for entry in value if entry not in existing]
        else:
            result[key] = value
    return result


def _write_atomic(path, merged):
    path.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _apply(path, fragments, check, root):
    """Merge the fragments into the settings file at path: present, missing or drifted."""
    exists = path.exists()
    try:
        local = json.loads(path.read_bytes()) if exists else {}
        merged = local
        for fragment in fragments:
            merged = merge(merged, json.loads(fragment.read_bytes()))
    except ValueError:
        return "drifted"
    if exists and json.dumps(local) == json.dumps(merged):
        return "present"
    if check:
        return "drifted" if exists else "missing"
    if not root.is_dir():
        raise ValueError(f"checkout missing: {root}")
    _write_atomic(path, merged)
    return "present"


def sync(repo, check):
    return _apply(destination(repo), [FRAGMENT], check, repo)


def _git_in(repo):
    def run(args):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)
    return run


def sync_wake(repo, check, git=None):
    """Lead plus wake fragments into the wake home, creating the detached worktree if missing."""
    path = wake_destination(repo)
    home = repo / WAKE_HOME
    if not home.is_dir():
        if check:
            return "missing"
        if not repo.is_dir():
            raise ValueError(f"checkout missing: {repo}")
        (git or _git_in(repo))(WAKE_ADD_ARGS)
    return _apply(path, [FRAGMENT, WAKE_FRAGMENT], check, home)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--wake", action="store_true")
    args = parser.parse_args()
    try:
        print((sync_wake if args.wake else sync)(args.repo, args.check))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(getattr(error, "stderr", None) or error))
