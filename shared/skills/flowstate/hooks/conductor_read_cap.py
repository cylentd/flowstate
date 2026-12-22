"""Claude Code PreToolUse hook (matcher Read|Glob): keep a conductor's inline reads small.

On 2026-11-15 one conductor made 74 inline Read calls that returned 9.9 MB, and every later
turn re-read them. In a conductor session (conductor_id.py) a Read of a file over
READ_CAP_BYTES with no `limit`, or with a `limit` over READ_CAP_LINES, is denied with the
way out: a ranged read, or a `researcher` (haiku) agent that returns a summary.
A Glob into the ledger store is denied too: the ledger CLI answers it in a few lines.
Any other session, and any small file, passes. Never fails a call by error: exit 0, no output.
"""
import json
import os
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "flowstate.hooks"

from ..scripts.flowstate_core.store import store_dir  # noqa: E402
from .conductor_id import can_be_conductor_env, conductor_repo, is_t3_ea, read_index  # noqa: E402

GLOB_TOOL = "Glob"
GLOB_WILDCARDS = frozenset("*?[{")

# 40 KB is about 10k tokens: the largest read a conductor takes whole. The skill's own rule
# is "never a file over ~400 lines inline"; 400 lines is the ranged-read cap to match.
READ_CAP_BYTES = 40_000
READ_CAP_LINES = 400
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif")  # the Lead playbook: never open an image


def glob_root(info, cwd):
    """The folder a Glob searches: its path or cwd, plus the pattern's wildcard-free start."""
    base = Path(info.get("path") or cwd or os.getcwd()).expanduser()
    fixed = []
    for part in Path(info.get("pattern") or "").expanduser().parts:
        if GLOB_WILDCARDS & set(part):
            break
        fixed.append(part)
    return Path(os.path.abspath(base.joinpath(*fixed)))  # abspath folds any ".."


def decide_glob(info, cwd, repo, *, ea=False):
    if not info.get("pattern") or not glob_root(info, cwd).is_relative_to(os.path.abspath(store_dir())):
        return None
    if ea:
        return ("Executive Assistant ledger-store Glob denied. Use `flowstate.py portfolio` and "
                "`flowstate.py ea-inbox` for the project summary.")
    return (f"Lead ledger-store Glob denied. Ask the ledger instead: `flowstate.py list --repo {repo} "
            f"--running` for running work, `flowstate.py brief --repo {repo}` for queued work.")


def decide(payload):
    """Return the deny reason, or None to let the call through."""
    info = payload.get("tool_input") or {}
    path = info.get("file_path") or ""
    limit = info.get("limit")
    if payload.get("agent_id") or not can_be_conductor_env():
        return None  # a subagent or non-conductor session needs no ledger check
        # agent_type alone is not enough: a Lead started with --agent carries it on the main thread
    index = read_index()
    ea = is_t3_ea(index)
    repo = conductor_repo(index)
    if not (repo or ea):
        return None
    if payload.get("tool_name") == GLOB_TOOL:
        return decide_glob(info, payload.get("cwd"), repo, ea=ea)
    if ea:
        return ea_read_problem(path, limit)
    if Path(path).suffix.lower() in IMAGE_SUFFIXES:
        return (f"Lead image read denied: {path}. A capture is ~13k tokens and every later "
                f"turn re-reads it (2026-12-11 audit: 8 reads of 38 KB .jpg files in one Lead). "
                f"Send a taste-reviewer or researcher agent and take its verdict.")
    if limit is None:
        try:
            size = os.path.getsize(path)
        except OSError:
            return None
        if size <= READ_CAP_BYTES:
            return None
        return (f"Lead read capped: {path} is {size // 1000} KB and every later turn re-reads it. "
                f"Read a range (offset and limit up to {READ_CAP_LINES} lines), or send a "
                f"researcher (haiku) agent and take its summary.")
    if isinstance(limit, int) and limit > READ_CAP_LINES:
        return (f"Lead read capped: limit {limit} is over {READ_CAP_LINES} lines. "
                f"Read a smaller range, or send a researcher (haiku) agent.")
    return None


def ea_read_problem(path, limit):
    hint = ("Use `flowstate.py portfolio` or `flowstate.py ea-inbox`, or read a range of up to "
            f"{READ_CAP_LINES} lines.")
    if Path(path).suffix.lower() in IMAGE_SUFFIXES:
        return "Executive Assistant image read denied. Ask the project Orchestrator for its evidence summary."
    if limit is not None:
        return f"Executive Assistant read capped. {hint}" if isinstance(limit, int) and limit > READ_CAP_LINES else None
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    return f"Executive Assistant read capped. {hint}" if size > READ_CAP_BYTES else None


def main():
    payload = json.loads(sys.stdin.read())
    reason = decide(payload)
    if reason:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
