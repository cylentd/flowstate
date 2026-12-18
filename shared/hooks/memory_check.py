"""Shape check for agent memory files, shared by every tool's adapter.

A memory index is injected every turn and a memory file loads whole on recall, so anything bulky
or stale in memory is paid for on every later turn. check() returns a refusal reason, or "" to allow.
"""
import re

# Entry lines (one per memory) allowed in MEMORY.md. 2026-10-29: Owner asked for a cap; 40 keeps
# the per-turn index near 4k characters.
INDEX_CAP = 40
# Body lines a memory may hold before it belongs in docs/. From the CLAUDE.md shape check (~8 lines).
MAX_BODY_LINES = 8

_POOL = re.compile(r"/\.claude/projects/[^/]+/memory/[^/]+\.md$", re.IGNORECASE)
_TABLE = re.compile(r"^\s*\|.*\|\s*$", re.MULTILINE)
_FENCE = re.compile(r"^\s*```", re.MULTILINE)
# 7-40 hex chars with at least one digit and one letter, so "facade" and "2026" don't match.
_HASH = re.compile(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b")
_FILE_LINE = re.compile(r"\b[\w./-]+\.\w+:\d+\b")
_FRONTMATTER = re.compile(r"\A---\n.*?\n---\n", re.DOTALL)

DOCS_HINT = "Put the detail in ~/.claude/docs/{projects,reference}/ and keep a 2-line pointer here."


def is_memory_path(path: str) -> bool:
    return bool(_POOL.search(path.replace("\\", "/")))


def _entries(text: str) -> int:
    return sum(1 for line in text.splitlines() if line.startswith("- "))


def _check_index(old: str | None, new: str) -> str:
    before, after = _entries(old or ""), _entries(new)
    if after > INDEX_CAP and after > before:
        return (f"MEMORY.md would hold {after} entries; the cap is {INDEX_CAP}. "
                "Prune first: delete a memory that is stale, duplicated, or derivable from a repo, "
                "or merge two, then add this one.")
    return ""


def _check_memory(new: str) -> str:
    body = _FRONTMATTER.sub("", new.replace("\r\n", "\n"), count=1)
    if _TABLE.search(body):
        return "Memory holds a table. " + DOCS_HINT
    if _FENCE.search(body):
        return "Memory holds a code block. " + DOCS_HINT
    lines = [line for line in body.splitlines() if line.strip()]
    if len(lines) > MAX_BODY_LINES:
        return f"Memory body is {len(lines)} lines; the limit is {MAX_BODY_LINES}. " + DOCS_HINT
    if _HASH.search(body):
        return "Memory holds a commit hash, which is state that rots. Record the rule, not the commit."
    if _FILE_LINE.search(body):
        return "Memory holds a file:line reference, which rots. Name the file or concept instead."
    return ""


def check(path: str, old: str | None, new: str) -> str:
    """old is the file before the write (None if new); new is the file after it."""
    if not is_memory_path(path):
        return ""
    if path.replace("\\", "/").rsplit("/", 1)[-1].upper() == "MEMORY.MD":
        return _check_index(old, new)
    return _check_memory(new)
