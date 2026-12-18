"""Local source adapters for the observer. None means the source cannot be read."""
import json
import os
import re
import subprocess
from pathlib import Path


def project_dir(root):
    name = re.sub(r"[^A-Za-z0-9]", "-", str(root.resolve()))
    return Path.home() / ".claude" / "projects" / name


def recent_transcripts(directory, cutoff, limit, summarise):
    try:
        files = [(path.stat().st_mtime, path) for path in directory.iterdir() if path.suffix == ".jsonl"]
        recent = sorted((entry for entry in files if entry[0] >= cutoff), reverse=True)
        rows = []
        for modified, path in recent[:limit]:
            with path.open(encoding="utf-8", errors="replace") as stream:
                rows.append((path.stem, modified, summarise(stream)))
        return rows
    except OSError:
        return None


def git_output(root, *args):
    try:
        result = subprocess.run(["git", *args], cwd=root,
                                capture_output=True, encoding="utf-8",
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, UnicodeError):
        return ""
    return result.stdout if result.returncode == 0 else ""


def worktree_paths(root):
    listing = git_output(root, "worktree", "list", "--porcelain", "-z")
    paths = (Path(line.removeprefix("worktree ")).resolve()
             for line in listing.split("\0") if line.startswith("worktree "))
    return {root.resolve(), *paths}


def verdict_matches(record, common_dir, worktrees, resolved=None):
    """`resolved` is an optional per-read memo of text -> resolved Path; resolving is slow on Windows."""
    def resolve(text):
        if resolved is None:
            return Path(text).resolve()
        if text not in resolved:
            resolved[text] = Path(text).resolve()
        return resolved[text]

    if not isinstance(record, dict) or not record.get("time"):
        return False
    identity = record.get("git_common_dir")
    if identity is not None:
        return isinstance(identity, str) and bool(identity) and resolve(identity) == common_dir
    checkout = record.get("repo")
    if not isinstance(checkout, str) or not checkout:
        return False
    return resolve(checkout) in worktrees


# path -> ((mtime_ns, size), parsed record or None): the store holds thousands of files that
# rarely change, and every project re-reads all of them (#1962).
_parsed = {}


def _load_verdict(path):
    try:
        stat = path.stat()
    except OSError:
        return None
    stamp = (stat.st_mtime_ns, stat.st_size)
    hit = _parsed.get(path)
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = None
    record = record if isinstance(record, dict) and record.get("time") else None
    _parsed[path] = (stamp, record)
    return record


def read_verdicts(root=None, *, include_diff_key=False):
    """Read verdicts across the store, or only for root and its worktrees."""
    home = Path(os.environ.get("AGENT_LAND_HOME") or Path.home() / ".agent-land")
    try:
        files = sorted(path for path in (home / "verdicts").iterdir() if path.suffix == ".json")
    except OSError:
        return None
    if not files:
        return []
    if root is not None:
        identity = git_output(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
        common_dir = Path(identity).resolve() if identity else None
        worktrees = worktree_paths(root)
    verdicts = []
    resolved = {}
    for path in files:
        record = _load_verdict(path)
        if record is None:
            continue
        if root is not None and not verdict_matches(record, common_dir, worktrees, resolved):
            continue
        record = dict(record)  # callers add keys; never mutate the cached parse
        if include_diff_key:
            record.setdefault("diff_key", path.stem)
        verdicts.append(record)
    return verdicts
