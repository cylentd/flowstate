"""The worker's check-in: the command to run, and what a refusal says to change."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .conductor_registry import Fail

SCRIPT = Path(__file__).resolve().parents[1] / "flowstate.py"
# Text that Bash and PowerShell both pass through unquoted, and argparse never reads as a flag.
PLAIN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*")
PLAIN_PATH = re.compile(r"([A-Za-z]:)?[A-Za-z0-9_./-]+")
NEEDS_ASSIGNED = (
    "isolated worker requires assigned checkout\n"
    "add --assigned-checkout with the worktree path the host assigned"
)
BASE_AS_WORKTREE = (
    "isolated worker checkout mismatch\n"
    "the assigned checkout is the one this attempt started from; close the attempt, then "
    "restart without --isolated to work in this checkout, or assign a separate worktree"
)


def command(attempt: str, row: dict[str, Any]) -> str | None:
    """The attempt-check line a local worker runs in its checkout, or None when a value would need quoting.

    The host assigns an isolated worktree after attempt-start, so that path is left to fill in."""
    script, scope = SCRIPT.as_posix(), row["expected"]["scope"]
    if not (PLAIN_PATH.fullmatch(script) and PLAIN.fullmatch(attempt) and PLAIN.fullmatch(scope)):
        return None
    assigned = " --assigned-checkout 'WORKTREE_PATH'" if row["isolated"] else ""
    return f"python {script} attempt-check {attempt} --checkout .{assigned} --scope {scope}"


def differing(expected: dict[str, str], observed: dict[str, str]) -> list[str]:
    return [f"{field}: assigned {value}, got {observed[field]}"
            for field, value in expected.items() if observed[field] != value]


def mismatch(expected: dict[str, str], observed: dict[str, str]) -> str:
    """The refusal, with one line for each field that differs."""
    return "\n".join(["worker checkout mismatch; stop before work", *differing(expected, observed)])


def with_scope(refusal: Fail, assigned: str, got: str) -> Fail:
    """A refused checkout stops before Git runs, so add the one other field already known."""
    return Fail("\n".join([str(refusal), *differing({"scope": assigned}, {"scope": got})]), refusal.code)
