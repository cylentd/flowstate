"""Root causes seen often enough in a window to be promoted to P1, and what could not be counted."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from . import review_rollup
from .attempt_receipts import compact_receipt
from .daily_retro_repo import Repository, checkout_in, scope_in, verdict_in
from .daily_retro_sources import WakeLog, wake_window_issue
from .daily_retro_stalls import dedup_wake_observations
from .self_pull import _parse_utc

PROMOTION_MIN_COUNT = 2  # Flag any root cause seen 2+ times in 7 days for P1 promotion.
PROMOTION_TARGET_PRIORITY = 1  # Suggested priority for recurring root causes.
MAX_PROMOTION_EXAMPLES = 3  # Cap example strings per flagged root cause.
FAILED_ATTEMPT_OUTCOMES = frozenset({"failed", "rejected", "cancelled", "limit"})


def failed_reviews(
    verdicts: list[dict[str, Any]], repository: Repository | None, cutoff: datetime, now: datetime,
) -> list[dict[str, Any]]:
    """Reviewer fail verdicts for the repository within [cutoff, now]."""
    kept = []
    for record in verdicts:
        if record.get("verdict") != "fail" or record.get("by") != "reviewer":
            continue
        stamp = _parse_utc(record.get("time"))
        if stamp is not None and cutoff <= stamp <= now and verdict_in(repository, record):
            kept.append(record)
    return kept


def _verdict_causes(records: list[dict[str, Any]], add) -> None:
    for record in records:
        for category in review_rollup.categories(record):
            if category not in review_rollup.REPORT_ONLY:
                add(f"review:{category.strip().lower()}", str(record.get("note") or "").strip())


def _attempt_causes(
    data: dict[str, Any], repository: Repository | None, cutoff: datetime, now: datetime, add,
) -> None:
    for attempt_id, row in sorted((data.get("attempts") or {}).items()):
        if not isinstance(row, dict) or not scope_in(repository, (row.get("expected") or {}).get("scope")):
            continue
        outcome = row.get("outcome")
        stamp = _parse_utc(row.get("closed") or row.get("expired_at") or row.get("started"))
        if stamp is None or not (cutoff <= stamp <= now):
            continue
        if outcome == "expired":
            reason = compact_receipt(row).get("reason", "expired")
            add(f"attempt:expired:{reason}", f"{attempt_id} ({row.get('stage', '')})")
        elif outcome in FAILED_ATTEMPT_OUTCOMES:
            raw_cause = row.get("switch_cause") or row.get("reason")
            if isinstance(raw_cause, str) and raw_cause.strip():
                cause = " ".join(raw_cause.strip().lower().split())
                add(f"attempt:{cause}", f"{attempt_id} ({outcome})")


def _incident_and_wake_causes(
    data: dict[str, Any], repository: Repository | None, wake_log: WakeLog | None,
    cutoff: datetime, now: datetime, add,
) -> None:
    for inc_id, row in sorted((data.get("incidents") or {}).items()):
        if not isinstance(row, dict) or not checkout_in(repository, row.get("project")):
            continue
        stamp = _parse_utc(row.get("event_at"))
        issue = row.get("owning_issue")
        if stamp is not None and cutoff <= stamp <= now and type(issue) is int:
            add(f"incident:issue-{issue}", str(row.get("impact") or inc_id).strip())
    for ts, row in dedup_wake_observations(data, wake_log, repository):
        if not (cutoff <= ts <= now):
            continue
        kind = row["kind"]
        cause = f"stall:stuck:{row['source']}" if kind == "stuck" and row.get("source") else f"stall:{kind}"
        add(cause, f"{row.get('scope', '')} {row.get('session', '')}".strip())


def promotion_flags(
    data: dict[str, Any],
    repository: Repository | None,
    wake_log: WakeLog | None,
    verdicts: list[dict[str, Any]],
    cutoff: datetime,
    now: datetime,
    *,
    window_days: int,
    scope_issue: str | None,
    verdicts_missing: str | None,
) -> tuple[list[dict[str, Any]], str | None]:
    """(flag rows, why counts are incomplete). A row from an incomplete source has no count."""
    counts: Counter[str] = Counter()
    examples: dict[str, list[str]] = defaultdict(list)

    def add(cause: str, example: str) -> None:
        counts[cause] += 1
        if example and len(examples[cause]) < MAX_PROMOTION_EXAMPLES:
            examples[cause].append(example)

    _verdict_causes(failed_reviews(verdicts, repository, cutoff, now), add)
    _attempt_causes(data, repository, cutoff, now, add)
    _incident_and_wake_causes(data, repository, wake_log, cutoff, now, add)

    gaps = {"review:": verdicts_missing, "stall:": wake_window_issue(wake_log, cutoff, now)}
    ranked = sorted(
        (cause for cause, total in counts.items() if total >= PROMOTION_MIN_COUNT),
        key=lambda cause: (-counts[cause], cause),
    )
    rows = []
    for cause in ranked:
        partial = scope_issue or any(reason and cause.startswith(prefix) for prefix, reason in gaps.items())
        rows.append({
            "root_cause": cause,
            "count": None if partial else counts[cause],
            "window_days": window_days,
            "suggested_priority": PROMOTION_TARGET_PRIORITY,
            "action": "promote-to-p1",
            "examples": examples[cause],
        })
    missing = "; ".join(reason for reason in (scope_issue, *gaps.values()) if reason)
    return rows, missing or None
