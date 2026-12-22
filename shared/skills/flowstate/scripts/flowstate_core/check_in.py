"""What a refused worker check-in says to change."""
from __future__ import annotations

from .conductor_registry import Fail

NEEDS_ASSIGNED = (
    "isolated worker requires assigned checkout\n"
    "add --assigned-checkout with the worktree path the host assigned"
)
BASE_AS_WORKTREE = (
    "isolated worker checkout mismatch\n"
    "the assigned checkout is the one this attempt started from; close the attempt, then "
    "restart without --isolated to work in this checkout, or assign a separate worktree"
)


def differing(expected: dict[str, str], observed: dict[str, str]) -> list[str]:
    return [f"{field}: assigned {value}, got {observed[field]}"
            for field, value in expected.items() if observed[field] != value]


def mismatch(expected: dict[str, str], observed: dict[str, str]) -> str:
    """The refusal, with one line for each field that differs."""
    return "\n".join(["worker checkout mismatch; stop before work", *differing(expected, observed)])


def with_scope(refusal: Fail, assigned: str, got: str) -> Fail:
    """A refused checkout stops before Git runs, so add the one other field already known."""
    return Fail("\n".join([str(refusal), *differing({"scope": assigned}, {"scope": got})]), refusal.code)
