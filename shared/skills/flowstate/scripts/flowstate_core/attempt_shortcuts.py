"""Review-miss rollup and one-step dispatch/close shortcuts extracted from attempt_receipts."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from .conductor_registry import Fail
from .constants import REVIEW_TRIAL_END, REVIEW_TRIAL_START
from .model_fallback import SECONDS_PER_HOUR, split


def accepted_review(row: dict[str, Any]) -> bool:
    return row.get("kind") == "review" and row.get("outcome") == "accepted"


def record_review_miss(rows: dict[str, Any], attempt: str, evidence: str) -> dict[str, Any]:
    row = rows.get(attempt, {})
    if not accepted_review(row):
        raise Fail("expected an accepted review attempt", 2)
    evidence = evidence.strip()
    if not evidence:
        raise Fail("review miss evidence is required", 2)
    if "review_miss" in row and row["review_miss"] != evidence:
        raise Fail("review miss already recorded", 2)
    row["review_miss"] = evidence
    return row


def review_miss_rates(rows: dict[str, Any]) -> dict[str, Any]:
    counts: dict[str, dict[str, int]] = {}
    for row in rows.values():
        if not accepted_review(row) or not row.get("closed"):
            continue
        closed = datetime.fromisoformat(row["closed"]).astimezone(timezone.utc).date()
        if REVIEW_TRIAL_START <= closed <= REVIEW_TRIAL_END:
            totals = counts.setdefault(row["model"], dict(passed=0, misses=0))
            totals["passed"] += 1
            totals["misses"] += bool(row.get("review_miss"))
    return {
        model: dict(totals, miss_rate=totals["misses"] / totals["passed"])
        for model, totals in sorted(counts.items())
    }


def split_report(rows: dict[str, Any], args) -> dict[str, Any]:
    if args.review_misses:
        return review_miss_rates(rows)
    return split(rows, time.time() - args.hours * SECONDS_PER_HOUR)


def stamp_reviewed(row: dict[str, Any], stamp: str) -> None:
    if not row.get("delivered"):
        raise Fail("attempt has no delivery to review", 2)
    row.setdefault("reviewed", stamp)
