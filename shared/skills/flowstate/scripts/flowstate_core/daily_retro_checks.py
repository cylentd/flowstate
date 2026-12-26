"""Which PRs landed in a window and how many checks failed on them, or why that cannot be known."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from .self_pull import _parse_utc

RED_CHECK_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure"})
RED_STATUS_STATES = frozenset({"failure", "error"})
PENDING_CHECK_STATUSES = frozenset({"queued", "in_progress", "pending", "waiting", "requested"})
PENDING_STATUS_STATES = frozenset({"pending", "expected"})

MISSING_GITHUB_PRS = "GitHub merged PRs (run with --github-repo OWNER/REPO or --github-json)"
MISSING_TRUNCATED_PRS = "GitHub merged PR query truncated before covering window (hasNextPage=true)"
MISSING_INCOMPLETE_PRS = "GitHub merged PR answer is incomplete (errors, empty entries or no merge time)"
MISSING_CHECK_ROLLUP = "GitHub PR statusCheckRollup (PR missing or has partial/truncated check data)"


def connection_truncated(conn: dict[str, Any], nodes: list[Any]) -> bool:
    page_info = conn.get("pageInfo")
    if isinstance(page_info, dict) and (page_info.get("hasNextPage") is True or page_info.get("hasPreviousPage") is True):
        return True
    total = conn.get("totalCount")
    return type(total) is int and total > len(nodes)


def window_prs(
    github_prs: list[dict[str, Any]] | None, cutoff: datetime, now: datetime,
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """PRs merged within [cutoff, now], or (None, reason) when that list cannot be complete."""
    if github_prs is None:
        return None, MISSING_GITHUB_PRS
    if getattr(github_prs, "incomplete", False):
        return None, MISSING_INCOMPLETE_PRS
    if getattr(github_prs, "truncated", False):
        oldest = getattr(github_prs, "oldest_updated_at", None)
        if oldest is None or oldest >= cutoff:
            return None, MISSING_TRUNCATED_PRS
    kept = []
    for pr in github_prs:
        merged = _parse_utc(pr.get("mergedAt"))
        if merged is not None and cutoff <= merged <= now:
            kept.append(pr)
    return kept, None


def _context_failed(ctx: Any) -> int | None:
    if not isinstance(ctx, dict):
        return None
    if ctx.get("__typename") == "StatusContext" or ("state" in ctx and "conclusion" not in ctx):
        state = str(ctx.get("state") or "").lower()
        if not state or state in PENDING_STATUS_STATES:
            return None
        return 1 if state in RED_STATUS_STATES else 0
    conclusion = str(ctx.get("conclusion") or "").lower()
    status = str(ctx.get("status") or "").lower()
    if not conclusion and (not status or status in PENDING_CHECK_STATUSES):
        return None
    return 1 if conclusion in RED_CHECK_CONCLUSIONS else 0


def _commit_failed_checks(commit: dict[str, Any], *, is_head: bool) -> int | None:
    """An earlier commit may have no checks at all; the head commit that merged must have them."""
    rollup = commit["statusCheckRollup"]
    if rollup is None:
        return None if is_head else 0
    contexts = rollup.get("contexts") if isinstance(rollup, dict) else None
    if not isinstance(contexts, dict) or not isinstance(contexts.get("nodes"), list):
        return None
    nodes = contexts["nodes"]
    if not nodes or connection_truncated(contexts, nodes):
        return None
    verdicts = [_context_failed(ctx) for ctx in nodes]
    return None if None in verdicts else sum(verdicts)


def _pr_failed_checks(pr: dict[str, Any]) -> int | None:
    conn = pr.get("commits")
    if not isinstance(conn, dict) or not isinstance(conn.get("nodes"), list):
        return None
    nodes = conn["nodes"]
    if not nodes or connection_truncated(conn, nodes):
        return None
    failed = 0
    for index, entry in enumerate(nodes):
        commit = entry.get("commit") if isinstance(entry, dict) else None
        if not isinstance(commit, dict) or "statusCheckRollup" not in commit:
            return None
        count = _commit_failed_checks(commit, is_head=index == len(nodes) - 1)
        if count is None:
            return None
        failed += count
    return failed


def evaluate_pr_checks(prs: list[dict[str, Any]]) -> tuple[int | None, str | None]:
    """Total failed checks across all commits of every PR, or (None, reason) if any PR is partial."""
    total = 0
    for pr in prs:
        failed = _pr_failed_checks(pr)
        if failed is None:
            return None, MISSING_CHECK_ROLLUP
        total += failed
    return total, None
