"""Which PRs landed in a window and how many checks failed on them, or why that cannot be known."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from .self_pull import _parse_utc

RED_CHECK_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure"})
RED_STATUS_STATES = frozenset({"failure", "error"})
OTHER_CONCLUSIONS = frozenset({"success", "skipped", "neutral", "cancelled", "action_required", "stale"})

MISSING_GITHUB_PRS = "GitHub merged PRs (run with --github-repo OWNER/REPO or --github-json)"
MISSING_TRUNCATED_PRS = "GitHub merged PR query truncated before covering window (hasNextPage=true)"
MISSING_INCOMPLETE_PRS = "GitHub merged PR answer is incomplete (errors, empty entries or no merge time)"
MISSING_CHECK_ROLLUP = "GitHub PR statusCheckRollup or complete check history (missing, invalid or truncated)"


class GraphQLPR(dict):
    """GraphQL rollups show current contexts. Plain PR lists supply their own historical contexts."""


def connection_truncated(conn: dict[str, Any], nodes: list[Any]) -> bool:
    page_info = conn.get("pageInfo")
    if "pageInfo" in conn and (not isinstance(page_info, dict) or page_info.get("hasNextPage") is not False
                              or page_info.get("hasPreviousPage", False) is not False):
        return True
    total = conn.get("totalCount")
    return "totalCount" in conn and (type(total) is not int or total != len(nodes))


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
    seen = {}
    for pr in github_prs:
        merged = _parse_utc(pr.get("mergedAt"))
        if merged is None:
            return None, MISSING_INCOMPLETE_PRS
        number = pr.get("number")
        if type(number) is int:
            if number in seen:
                if seen[number] != pr:
                    return None, MISSING_INCOMPLETE_PRS
                continue
            seen[number] = pr
        if cutoff <= merged <= now:
            kept.append(pr)
    return kept, None


def _context_failed(ctx: Any) -> int | None:
    if not isinstance(ctx, dict):
        return None
    kind = ctx.get("__typename", "StatusContext" if "state" in ctx else "CheckRun")
    if kind == "StatusContext":
        state = str(ctx.get("state") or "").lower()
        return 1 if state in RED_STATUS_STATES else 0 if state == "success" else None
    if kind != "CheckRun" or str(ctx.get("status", "completed")).lower() != "completed":
        return None
    conclusion = str(ctx.get("conclusion") or "").lower()
    return 1 if conclusion in RED_CHECK_CONCLUSIONS else 0 if conclusion in OTHER_CONCLUSIONS else None


def _complete_nodes(conn, *, require_page=True):
    if not isinstance(conn, dict) or (require_page and "pageInfo" not in conn):
        return None
    nodes = conn.get("nodes")
    return nodes if isinstance(nodes, list) and not connection_truncated(conn, nodes) else None


def _run_history(commit):
    suites = _complete_nodes(commit.get("checkSuites"))
    if suites is None:
        return None
    history = []
    for suite in suites:
        runs = _complete_nodes(suite.get("allRuns")) if isinstance(suite, dict) else None
        if runs is None:
            return None
        history.extend(runs)
    return history


def _count_contexts(nodes, history, seen):
    """Count stable IDs once. A current run must also appear in the all-attempts answer."""
    run_ids = set()
    failed = 0
    for index, ctx in enumerate(nodes if history is None else history + nodes):
        verdict = _context_failed(ctx)
        if verdict is None:
            return None
        key = ctx.get("id")
        if history is not None or "id" in ctx:
            if not isinstance(key, str) or not key.strip():
                return None
            if history is not None:
                # StatusContext is a snapshot, with no corresponding CheckRun history.
                if "state" in ctx or (index >= len(history) and key not in run_ids):
                    return None
                run_ids.add(key)
            signature = (ctx.get("name"), ctx.get("context"), ctx.get("conclusion"), ctx.get("state"))
            if key in seen:
                if seen[key] != signature:
                    return None
                continue
            seen[key] = signature
        failed += verdict
    return failed


def _commit_failed_checks(commit: dict[str, Any], seen: dict, *, is_head: bool, graphql: bool) -> int | None:
    """An earlier commit may have no checks at all; the head commit that merged must have them."""
    rollup = commit["statusCheckRollup"]
    history = None
    if graphql or "checkSuites" in commit:
        history = _run_history(commit)
        if history is None:
            return None
    if rollup is None and not history:
        return None if is_head else 0
    contexts = rollup.get("contexts") if isinstance(rollup, dict) else None
    nodes = _complete_nodes(contexts, require_page=graphql)
    return _count_contexts(nodes, history, seen) if nodes else None


def _pr_failed_checks(pr: dict[str, Any]) -> int | None:
    graphql = isinstance(pr, GraphQLPR)
    nodes = _complete_nodes(pr.get("commits"), require_page=graphql)
    if not nodes:
        return None
    seen = {}
    failed = 0
    for index, entry in enumerate(nodes):
        commit = entry.get("commit") if isinstance(entry, dict) else None
        if not isinstance(commit, dict) or "statusCheckRollup" not in commit:
            return None
        count = _commit_failed_checks(commit, seen, is_head=index == len(nodes) - 1, graphql=graphql)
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
