"""Stalls for `daily-retro`: those open now, and each past stall once across the ledger and wake log."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
from typing import Any

from . import idle_check
from .aliases import canon
from .constants import (
    ANSWER_GRACE_MINUTES, DELIVERED_GRACE_MINUTES, MINUTES_PER_HOUR, ROTATION_GRACE_MINUTES,
    SECONDS_PER_MINUTE, SLOT_HOLD_HOURS,
)
from .daily_retro_repo import Repository, checkout_in, scope_in
from .daily_retro_sources import WakeLog
from .scope_keys import scope_key
from .self_pull import _minutes_since, _parse_utc, delivered_unclosed
from .stuck_queue import stuck_leads


@dataclass(frozen=True)
class Stall:
    key: tuple[Any, ...]
    event_at: datetime
    unstick_minutes: float | None


def _wake_stall_key(data: dict[str, Any], row: dict[str, Any]) -> tuple[Any, ...]:
    kind = row["kind"]
    sk = scope_key(data, row.get("scope"))
    if kind == "delivered" and row.get("attempt"):
        return ("attempt", sk, str(row["attempt"]))
    if kind == "answer" and row.get("id") is not None:
        return ("answer", sk, str(row["id"]))
    if kind == "rotation" and row.get("id") is not None:
        return ("rotation", sk, str(row["id"]))
    if kind == "unsettled":
        return ("unsettled", sk, str(row.get("session", "")))
    if kind == "stuck":
        return ("stuck", sk, str(row.get("thread") or row.get("session") or ""),
                str(row.get("source", "")), str(row.get("ask", "")))
    if kind == "idle":
        ids = tuple(sorted(i["id"] for i in (row.get("items") or []) if isinstance(i, dict) and "id" in i))
        return ("idle", sk, str(row.get("session", "")), ids)
    identity = {k: v for k, v in row.items() if k != "minutes"}
    return (kind, sk, json.dumps(identity, sort_keys=True))


def dedup_wake_observations(
    data: dict[str, Any], wake_log: WakeLog | None, repository: Repository | None,
) -> list[tuple[datetime, dict[str, Any]]]:
    """Deduplicate wake observations by canonical stall identity, keeping earliest timestamp."""
    if wake_log is None:
        return []
    by_key: dict[tuple[Any, ...], tuple[datetime, dict[str, Any]]] = {}
    for ts, row in wake_log.observations:
        if not scope_in(repository, row.get("scope")):
            continue
        key = _wake_stall_key(data, row)
        if key not in by_key or ts < by_key[key][0]:
            by_key[key] = (ts, row)
    return sorted(by_key.values(), key=lambda entry: entry[0])


def _attempt_stalls(data: dict[str, Any], repository: Repository | None):
    for attempt_id, row in sorted((data.get("attempts") or {}).items()):
        if not isinstance(row, dict):
            continue
        scope = (row.get("expected") or {}).get("scope")
        if not scope_in(repository, scope):
            continue
        key = ("attempt", scope_key(data, scope), str(attempt_id))
        if row.get("outcome") == "expired":
            stamp = _parse_utc(row.get("closed") or row.get("expired_at") or row.get("started"))
            if stamp is not None:
                yield Stall(key=key, event_at=stamp, unstick_minutes=None)
            continue
        delivered, closed = _parse_utc(row.get("delivered")), _parse_utc(row.get("closed"))
        if delivered and closed:
            minutes = (closed - delivered).total_seconds() / SECONDS_PER_MINUTE
            if minutes >= DELIVERED_GRACE_MINUTES:
                yield Stall(key=key, event_at=closed, unstick_minutes=minutes)


def _resolved_stalls(data: dict[str, Any], repository: Repository | None):
    """Answered asks that were acted on and rotations that were restored, past their grace time."""
    for item in data.get("items") or []:
        if not isinstance(item, dict) or not scope_in(repository, item.get("repo")):
            continue
        answered, acted = _parse_utc(item.get("answered_at")), _parse_utc(item.get("acted_at"))
        if answered and acted:
            minutes = (acted - answered).total_seconds() / SECONDS_PER_MINUTE
            if minutes >= ANSWER_GRACE_MINUTES:
                key = ("answer", scope_key(data, item.get("repo")), str(item.get("id", "")))
                yield Stall(key=key, event_at=acted, unstick_minutes=minutes)
    for rot_id, row in sorted((data.get("lead_rotations") or {}).items()):
        if not isinstance(row, dict) or not scope_in(repository, row.get("scope")):
            continue
        created = _parse_utc(row.get("created"))
        restored = _parse_utc(row.get("restored") or row.get("restored_in_place"))
        if created and restored:
            minutes = (restored - created).total_seconds() / SECONDS_PER_MINUTE
            if minutes >= ROTATION_GRACE_MINUTES:
                key = ("rotation", scope_key(data, row.get("scope")), str(rot_id))
                yield Stall(key=key, event_at=restored, unstick_minutes=minutes)


def collect_stalls(data: dict[str, Any], wake_log: WakeLog | None, repository: Repository | None) -> list[Stall]:
    """Each stall once, for both the rate and the median. A ledger record wins over a wake observation."""
    ledger = [*_attempt_stalls(data, repository), *_resolved_stalls(data, repository)]
    stalls = {stall.key: stall for stall in ledger}
    for ts, row in dedup_wake_observations(data, wake_log, repository):
        key = _wake_stall_key(data, row)
        stalls.setdefault(key, Stall(key=key, event_at=ts, unstick_minutes=None))
    return list(stalls.values())


def stalled_threads(data: dict[str, Any], now: datetime, repository: Repository | None) -> list[dict[str, Any]]:
    rows = (
        idle_check.idle_leads(data, now)
        + idle_check.waiting_answers(data, now)
        + idle_check.unsettled_leads(data, now)
        + stuck_leads(data, now)
    )
    return [row for row in rows if scope_in(repository, row.get("scope"))]


def stalled_workers(data: dict[str, Any], now: datetime, repository: Repository | None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for attempt_id, record, minutes in delivered_unclosed(data, now):
        scope = canon(data, record["expected"]["scope"])
        if not scope_in(repository, scope):
            continue
        rows.append({
            "kind": "delivered", "attempt": attempt_id, "scope": scope,
            "id": record.get("item", record.get("task", "")), "stage": record.get("stage", ""),
            "model": record.get("model", ""), "minutes": minutes,
        })
    hold_minutes = SLOT_HOLD_HOURS * MINUTES_PER_HOUR
    for attempt_id, record in sorted((data.get("attempts") or {}).items()):
        if not isinstance(record, dict) or record.get("outcome") != "open" or record.get("delivered"):
            continue
        scope = canon(data, (record.get("expected") or {}).get("scope"))
        if not scope_in(repository, scope):
            continue
        waited = _minutes_since(record.get("started"), now)
        if waited is not None and waited >= hold_minutes:
            rows.append({
                "kind": "stalled_worker", "attempt": attempt_id, "scope": scope or "",
                "id": record.get("item", record.get("task", "")), "stage": record.get("stage", ""),
                "model": record.get("model", ""), "minutes": int(waited),
            })
    return rows


def missed_rotations(data: dict[str, Any], now: datetime, repository: Repository | None) -> list[dict[str, Any]]:
    rows = [row for row in idle_check.unrestored_rotations(data, now) if scope_in(repository, row.get("scope"))]
    for key, rotation in sorted((data.get("coordinator_rotations") or {}).items()):
        if not isinstance(rotation, dict) or rotation.get("status") != "prepared" or rotation.get("abandoned"):
            continue
        bound = rotation.get("bound_keys") or []
        if not (any(scope_in(repository, scope) for scope in bound)
                or checkout_in(repository, rotation.get("project"))):
            continue
        waited = _minutes_since(rotation.get("created"), now)
        if waited is not None and waited >= ROTATION_GRACE_MINUTES:
            rows.append({
                "kind": "coordinator_rotation", "scope": "", "project": rotation.get("project", ""),
                "session": rotation.get("old", ""), "id": key, "minutes": int(waited),
            })
    return rows
