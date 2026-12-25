"""Which queued items a live Lead must pull, shared by the Lead reply guard and `idle-check` (#1498).

Pure functions on the ledger dict. A hold comes only from the ledger (a structured hold, a held, paused
or hold flag on the conductor entry or the item, or an item in state blocked), never from a Lead's reply text.
"""
from datetime import datetime, timezone

from .attempt_receipts import expiry_due
from .conductor_registry import Fail, is_coordinator, is_stale, launched_by_orchestrator, live_scope, t3_tokens
from .constants import (
    ANSWER_GRACE_MINUTES, ATTEMPT_EXPIRY_HOURS, DEFAULT_PRIORITY, DELIVERED_GRACE_MINUTES, MINUTES_PER_HOUR,
    SECONDS_PER_MINUTE, SELF_PULL_PRIORITIES)
from .holds import item_hold, scope_hold
from .play_gate import DROPPED, LANDED, blocking_gate
from .scope_keys import scope_key


def effective_priority(item: dict):
    """Priority for self-pull ranking: omitted or None defaults to P2."""
    priority = item.get("priority")
    return DEFAULT_PRIORITY if priority is None else priority


def is_runnable(data: dict, item: dict) -> bool:
    """A queued item with no structured hold whose prerequisites (its and its parent's depends_on,
    play gates) are met."""
    if item.get("state") != "queued" or item_hold(data, item):
        return False
    by_id = {row.get("id"): row for row in data.get("items", [])}
    parent = by_id.get(item.get("parent"), {})
    for dep in (*item.get("depends_on", ()), *parent.get("depends_on", ())):
        row = by_id.get(dep)
        if row and row.get("state") not in (LANDED, DROPPED):
            return False
    return blocking_gate(data, item) is None


def is_eligible_self_pull(data: dict, item: dict) -> bool:
    """An unblocked queued P1/P2 item not explicitly held or paused."""
    if effective_priority(item) not in SELF_PULL_PRIORITIES:
        return False
    return not item_is_held(data, item) and is_runnable(data, item)


def item_is_held(data: dict, item: dict) -> bool:
    """A legacy flag on the item, or an active structured hold on it or its scope."""
    return bool(item.get("held") or item.get("paused") or item.get("hold") or item_hold(data, item))


def _parse_utc(stamp) -> datetime | None:
    if not isinstance(stamp, str) or not stamp.strip():
        return None
    try:
        dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _minutes_since(stamp, now):
    then = _parse_utc(stamp)
    if then is None:
        return None
    return (now - then).total_seconds() / SECONDS_PER_MINUTE


def _has_direct_child_after(data: dict, item: dict, answered: datetime) -> bool:
    item_id = item.get("id")
    if item_id is None:
        return False
    for child in data.get("items", []):
        if child is item or child.get("id") == item_id or child.get("parent") != item_id:
            continue
        started = _parse_utc(child.get("started"))
        if started is not None and started > answered:
            return True
    return False


def is_handled_answer(data: dict, item: dict) -> bool:
    """True when an answered item was acted on: state left queued, valid `acted_at` >= `answered_at`,
    or a direct child started strictly after `answered_at`. Missing or malformed stamps do not count."""
    if not item.get("answer"):
        return False
    answered = _parse_utc(item.get("answered_at"))
    if answered is None:
        return False
    if item.get("state") != "queued":
        return True
    acted = _parse_utc(item.get("acted_at"))
    if acted is not None and acted >= answered:
        return True
    return _has_direct_child_after(data, item, answered)


def answer_lines(data: dict, scope: str) -> list[str]:
    """One printed line per answer in `scope` no one acted on, with no grace: the handing-over Lead
    lists them in its handoff and `launch --replace` prints them for the successor (#1513)."""
    now = datetime.now(timezone.utc)
    return [f"unacted answer: #{item['id']} ({item.get('answered_via', '')}) {item.get('title', '')}"
            for item, _ in unacted_answers(data, now, grace=0) if item.get("repo") == scope]


def unacted_answers(data: dict, now: datetime, grace: int = ANSWER_GRACE_MINUTES) -> list[tuple[dict, int]]:
    """(item, minutes waiting) for queued, unheld items answered over ANSWER_GRACE_MINUTES ago that
    nobody acted on since: no `acted_at` at or after `answered_at` and no direct child started
    strictly after `answered_at`. Only a note, a state change, an attempt start or a child item
    counts, so owner, priority and wake edits do not hide an answer. Any priority."""
    found = []
    for item in data.get("items", []):
        if item.get("state") != "queued" or not item.get("answer") or not item.get("answered_at"):
            continue
        if item_is_held(data, item) or is_handled_answer(data, item):
            continue
        waited = _minutes_since(item["answered_at"], now)
        if waited is not None and waited >= grace:
            found.append((item, int(waited)))
    return found


def delivered_unclosed(data: dict, now: datetime) -> list[tuple[str, dict, int]]:
    """(attempt id, record, minutes since delivery) for open attempts delivered over
    DELIVERED_GRACE_MINUTES ago, and under ATTEMPT_EXPIRY_HOURS ago, that no Lead has closed
    (#1503). Older ones are stale session debris. A missing or unparseable `delivered` stamp,
    or a record without a scope, is skipped."""
    found = []
    for attempt_id, record in (data.get("attempts") or {}).items():
        if record.get("outcome") != "open" or not record.get("delivered"):
            continue
        if not (record.get("expected") or {}).get("scope"):
            continue
        waited = _minutes_since(record["delivered"], now)
        if waited is not None and DELIVERED_GRACE_MINUTES <= waited < ATTEMPT_EXPIRY_HOURS * MINUTES_PER_HOUR:
            found.append((attempt_id, record, int(waited)))
    return found


def same_scope(key, scope):
    return isinstance(key, str) and isinstance(scope, str) and key.casefold() == scope.casefold()


def scope_items(data: dict, scope: str):
    key = scope_key(data, scope)
    return (item for item in data.get("items", []) if scope_key(data, item.get("repo")) == key)


def scope_is_held(data: dict, scope: str) -> bool:
    """True when the scope has an active structured hold, or its conductors entry is held, paused or
    on hold (idle by order)."""
    return bool(scope_hold(data, scope)) or any(entry.get("held") or entry.get("paused") or entry.get("hold")
               for key, entry in (data.get("conductors") or {}).items()
               if scope_key(data, key) == scope_key(data, scope) and isinstance(entry, dict))


def scope_has_open_attempt(data: dict, scope: str) -> bool:
    current = datetime.now(timezone.utc)
    key = scope_key(data, scope)
    for row in (data.get("attempts") or {}).values():
        if not isinstance(row, dict) or row.get("outcome") != "open":
            continue
        expected = row.get("expected")
        if isinstance(expected, dict) and scope_key(data, expected.get("scope")) == key and not expiry_due(row, current):
            return True
    return False


def scope_has_running_work(data: dict, scope: str) -> bool:
    """True when the scope has an item in state running or an open attempt. A wake task or a
    parked ask is not running work."""
    return any(i.get("state") == "running" for i in scope_items(data, scope)) or scope_has_open_attempt(data, scope)


def scope_has_live_work(data: dict, scope: str, now: datetime) -> bool:
    """`scope_has_running_work` for `idle-check`: a running item with no open attempt, untouched for
    ATTEMPT_EXPIRY_HOURS, is a stale label and not work (#2246). One with no stamp still counts."""
    for item in scope_items(data, scope):
        if item.get("state") != "running":
            continue
        untouched = _minutes_since(item.get("updated"), now)
        if untouched is None or untouched < ATTEMPT_EXPIRY_HOURS * MINUTES_PER_HOUR:
            return True
    return scope_has_open_attempt(data, scope)


def eligible_queue(data: dict, scope: str) -> list[dict]:
    """The scope's eligible queued P1/P2 items, highest priority first, then lowest id."""
    return sorted((i for i in scope_items(data, scope) if is_eligible_self_pull(data, i)),
                  key=lambda i: (effective_priority(i), i.get("id", 0)))


def sweep_session(data: dict, entry: dict) -> str | None:
    """Who `idle-check` reports for a scope: its live Lead, or its Orchestrator when that acts as the
    Lead (registered as one, or the Lead is stale and both are bound to one project). An Orchestrator
    counts however long ago it was seen: a stopped one is what the sweep is for (#2246)."""
    session = entry.get("session", "")
    if any(is_live_lead_token(data, t) or _is_serving_orchestrator(data, t) for t in t3_tokens(session)):
        return session
    binding = entry.get("project_binding")
    if not binding or not is_stale(entry.get("seen")):
        return None
    never = datetime.min.replace(tzinfo=timezone.utc)
    bound = [(_parse_utc(row.get("seen")) or never, token)
             for token, row in (data.get("coordinators") or {}).items()
             if row and row.get("project_binding") == binding and _is_serving_orchestrator(data, token)]
    return max(bound)[1] if bound else None


def _is_serving_orchestrator(data: dict, token: str) -> bool:
    """A registered Orchestrator that has not been retired."""
    return is_coordinator(data, token) and token not in (data.get("settled") or {})


def is_live_lead_token(data: dict, token: str) -> bool:
    """A live, non-stale Lead an Orchestrator launched: an Orchestrator sits above it in its
    predecessor chain, whether the chain ends there or at an Executive Assistant. Owner's own
    `hello --david` thread and its rotation successors have none, so they are never checked; a
    broken chain is not checked either."""
    scope = live_scope(data, token)
    if scope is None or is_coordinator(data, token):
        return False
    entry = data["conductors"][scope]
    if is_stale(entry.get("seen")) or not entry.get("predecessor"):
        return False
    try:
        return launched_by_orchestrator(data, token)
    except Fail:
        return False
