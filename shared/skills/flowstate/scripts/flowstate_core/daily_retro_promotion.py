"""Repeated observations for triage and independent incidents for P1 promotion."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from . import holds, review_rollup
from .attempt_receipts import compact_receipt
from .daily_retro_repo import Repository, checkout_in, scope_in, verdict_in
from .daily_retro_sources import WakeLog, wake_window_issue
from .daily_retro_stalls import dedup_wake_observations
from .scope_keys import scope_key
from .self_pull import _parse_utc

PROMOTION_MIN_COUNT = 2  # Repeated observations warrant triage. Only independent incidents warrant P1.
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


def _held(data, stamp, scope, item):
    """Check the hold interval at observation time, including holds lifted since then."""
    for hold in (data.get("holds") or {}).values():
        if not scope or scope_key(data, hold.get("scope")) != scope_key(data, scope):
            continue
        if hold.get("item") is not None and hold["item"] != item:
            continue
        start = _parse_utc(hold.get("created_at"))
        lifted = _parse_utc((hold.get("lifted") or {}).get("at"))
        if start and start <= stamp and (not lifted or stamp < lifted):
            if holds.is_active(dict(hold, lifted=None), stamp):
                return True
    return False


def _attempt_causes(
    data: dict[str, Any], repository: Repository | None, cutoff: datetime, now: datetime, add, links,
) -> None:
    for attempt_id, row in sorted((data.get("attempts") or {}).items()):
        if not isinstance(row, dict) or not scope_in(repository, (row.get("expected") or {}).get("scope")):
            continue
        outcome = row.get("outcome")
        stamp = _parse_utc(row.get("closed") or row.get("expired_at") or row.get("started"))
        if stamp is None or not (cutoff <= stamp <= now):
            continue
        if outcome != "expired" and outcome not in FAILED_ATTEMPT_OUTCOMES:
            continue
        expected = row.get("expected") or {}
        held = _held(data, stamp, expected.get("scope"), row.get("item"))
        project = expected.get("repo") or expected.get("scope")
        groups = links.get((project, attempt_id)) if isinstance(project, str) else None
        work = f" {row['task']}/{row['stage']}" if row.get("task") and row.get("stage") else ""
        if outcome == "expired":
            reason = compact_receipt(row).get("reason", "expired")
            add(f"attempt:expired:{reason}", f"{attempt_id} ({reason}){work}", held=held, groups=groups)
        else:
            raw_cause = row.get("switch_cause") or row.get("reason")
            if isinstance(raw_cause, str) and raw_cause.strip():
                cause = " ".join(raw_cause.strip().lower().split())
                add(f"attempt:{cause}", f"{attempt_id} ({outcome}){work}", held=held, groups=groups)


def _incident_links(data, repository, cutoff, now, add):
    """Only the current affected list links attempts. Integer item IDs never identify attempts."""
    links = defaultdict(set)
    for inc_id, row in sorted((data.get("incidents") or {}).items()):
        if not isinstance(row, dict) or not checkout_in(repository, row.get("project")):
            continue
        stamp = _parse_utc(row.get("event_at"))
        issue = row.get("owning_issue")
        if stamp is not None and cutoff <= stamp <= now and type(issue) is int and issue > 0:
            # incident-record keeps updates in history under the original occurrence ID.
            project = row.get("project")
            incident = row.get("incident_id", inc_id)
            add(f"incident:issue-{issue}", str(inc_id), project=project, incident=incident)
            affected = row.get("affected_ids")
            if not isinstance(affected, list) or not _identified(project, incident):
                continue
            for key in affected:
                if isinstance(key, str) and key.strip():
                    links[project, key].add((project, incident))
    return links


def _wake_causes(data, repository, wake_log, cutoff, now, add):
    for ts, row in dedup_wake_observations(data, wake_log, repository):
        if not (cutoff <= ts <= now):
            continue
        kind = row["kind"]
        cause = f"stall:stuck:{row['source']}" if kind == "stuck" and row.get("source") else f"stall:{kind}"
        item = row.get("id") if kind == "answer" else None
        if kind == "delivered":
            item = (data.get("attempts") or {}).get(row.get("attempt"), {}).get("item")
        add(cause, f"{row.get('scope', '')} {row.get('session', '')}".strip(),
            held=_held(data, ts, row.get("scope"), item))


def _identified(project, incident):
    return all(isinstance(value, str) and value.strip() for value in (project, incident))


def _project_counts(occurrences):
    """Keep exact project identities internal. Git directory paths are private."""
    counts = {key: len(ids) for key, ids in occurrences.items() if "/" not in key and "\\" not in key}
    for key, ids in occurrences.items():
        if key not in counts:
            label = f"project-{len(counts) + 1}"
            while label in counts:
                label += "-"
            counts[label] = len(ids)
    return counts


def promotion_flags(
    data: dict[str, Any], repository: Repository | None, wake_log: WakeLog | None,
    verdicts: list[dict[str, Any]], cutoff: datetime, now: datetime,
    *, window_days: int, scope_issue: str | None, verdicts_missing: str | None,
) -> tuple[list[dict[str, Any]], str | None]:
    """(flag rows, why counts are incomplete). A row from an incomplete source has no count."""
    counts: Counter[str] = Counter()
    held_counts: Counter[str] = Counter()
    linked = Counter()
    linked_groups = defaultdict(set)
    incidents = defaultdict(lambda: defaultdict(set))
    examples: dict[str, list[str]] = defaultdict(list)

    def add(cause: str, example: str, *, held=False, project=None, incident=None, groups=None) -> None:
        counts[cause] += 1
        held_counts[cause] += held
        if groups:
            linked[cause] += 1
            linked_groups[cause].update(groups)
        if _identified(project, incident):
            incidents[cause][project].add(incident)
        if example and len(examples[cause]) < MAX_PROMOTION_EXAMPLES:
            examples[cause].append(example)

    _verdict_causes(failed_reviews(verdicts, repository, cutoff, now), add)
    links = _incident_links(data, repository, cutoff, now, add)
    _attempt_causes(data, repository, cutoff, now, add, links)
    _wake_causes(data, repository, wake_log, cutoff, now, add)

    gaps = {"review:": verdicts_missing, "stall:": wake_window_issue(wake_log, cutoff, now)}
    ranked = sorted(
        (cause for cause, total in counts.items() if total >= PROMOTION_MIN_COUNT),
        key=lambda cause: (-counts[cause], cause),
    )
    rows = []
    for cause in ranked:
        partial = scope_issue or any(reason and cause.startswith(prefix) for prefix, reason in gaps.items())
        # Issue numbers are local to a project. Never sum occurrences across projects.
        projects = {} if partial else _project_counts(incidents[cause])
        attempts = not partial and cause.startswith("attempt:")
        independent = max(projects.values(), default=None)
        promote = independent is not None and independent >= PROMOTION_MIN_COUNT
        rows.append({
            "root_cause": cause,
            "count": None if partial else counts[cause],
            "window_days": window_days,
            "independent_count": independent,
            "incidents_by_project": projects or None,
            "linked_count": linked[cause] if attempts else None,
            "linked_groups": len(linked_groups[cause]) if attempts else None,
            "unattributed_count": counts[cause] - linked[cause] if attempts else None,
            "held_count": None if partial or cause.startswith(("review:", "incident:")) else held_counts[cause],
            "suggested_priority": PROMOTION_TARGET_PRIORITY if promote else None,
            "action": "promote-to-p1" if promote else "triage",
            "examples": examples[cause],
        })
    missing = "; ".join(reason for reason in (scope_issue, *gaps.values()) if reason)
    return rows, missing or None
