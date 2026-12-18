"""Tests for memory_check. Run: python test_memory_check.py"""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from memory_check import INDEX_CAP, MAX_BODY_LINES, check, is_memory_path  # noqa: E402

POOL = "~/.claude/projects/C--Users-Owner-Github/memory"
FRONT = "---\nname: x\ndescription: y\nmetadata:\n  type: feedback\n---\n\n"


def index(n: int) -> str:
    return "## Group\n" + "".join(f"- [M{i}](m{i}.md) - hook\n" for i in range(n))


# (path, expected)
PATHS = [
    (POOL + "/feedback_x.md", True),
    (POOL.replace("/", "\\") + "\\MEMORY.md", True),
    ("~/.claude/projects/C--Users-Owner/memory/user_x.md", True),
    ("~/Github\x2fagent-config/claude/CLAUDE.md", False),
    ("~/.claude/docs/reference/x.md", False),
    (POOL + "/notes.txt", False),
]

# (name, path, old, new, refused)
CASES = [
    ("short rule passes", POOL + "/f.md", None,
     FRONT + "Rule.\n\n**Why:** reason.\n**How to apply:** do it.\n", False),
    ("table refused", POOL + "/f.md", None, FRONT + "| a | b |\n|---|---|\n", True),
    ("code fence refused", POOL + "/f.md", None, FRONT + "```\nrm x\n```\n", True),
    ("long body refused", POOL + "/f.md", None,
     FRONT + "".join(f"line {i}\n" for i in range(MAX_BODY_LINES + 1)), True),
    ("body at the limit passes", POOL + "/f.md", None,
     FRONT + "".join(f"line {i}\n" for i in range(MAX_BODY_LINES)), False),
    ("commit hash refused", POOL + "/f.md", None, FRONT + "Fixed in d8b0e57.\n", True),
    ("file:line refused", POOL + "/f.md", None, FRONT + "See app.py:42 for it.\n", True),
    ("date is not a hash", POOL + "/f.md", None, FRONT + "Verified 2026-10-28.\n", False),
    ("plain hex word is not a hash", POOL + "/f.md", None, FRONT + "A decade of facade.\n", False),
    ("index growing past cap refused", POOL + "/MEMORY.md",
     index(INDEX_CAP), index(INDEX_CAP + 1), True),
    ("index shrinking while over cap passes", POOL + "/MEMORY.md",
     index(INDEX_CAP + 5), index(INDEX_CAP + 4), False),
    ("index growing under cap passes", POOL + "/MEMORY.md",
     index(INDEX_CAP - 1), index(INDEX_CAP), False),
    ("non-memory file ignored", "C:/x/CLAUDE.md", None, "| a | b |\n", False),
]


@pytest.mark.parametrize("path, want", PATHS)
def test_is_memory_path_matches_only_markdown_in_a_memory_pool(path, want):
    assert is_memory_path(path) == want


@pytest.mark.parametrize("name, path, old, new, refused", CASES, ids=[c[0] for c in CASES])
def test_check_refuses_state_in_memory_and_an_index_over_the_cap(name, path, old, new, refused):
    assert bool(check(path, old, new)) == refused


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
