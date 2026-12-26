"""Read-only evidence of outstanding work after Lead and managed Orchestrator rotations."""
from .attempt_receipts import EXPIRED, expiry_due
from .conductor_registry import session_tokens
from .constants import DELIVERED_GRACE_MINUTES, ROTATION_GRACE_MINUTES
from .scope_keys import scope_key
from .self_pull import (_minutes_since, _parse_utc, eligible_queue, item_is_held, scope_is_held,
                        scope_items)


def latest_rotations(data):
    """Only the newest checkpoint for the current holder can require follow-through."""
    latest = {}
    for key, row in (data.get("lead_rotations") or {}).items():
        scope = row["scope"]
        session = row.get("new") or row["old"]
        created = _parse_utc(row.get("created"))
        if not created or session not in session_tokens(data["conductors"].get(scope)):
            continue
        if scope not in latest or created > latest[scope][0]:
            latest[scope] = (created, key, session, row)
    return latest


def needs_work(data, scope, session, since, now):
    """A live worker can keep a Lead busy. Delivery still needs action, and expiry is automatic."""
    def later(value):
        stamp = _parse_utc(value)
        return stamp is not None and since < stamp <= now

    delivered = in_flight = False
    for attempt in (data.get("attempts") or {}).values():
        expected = (attempt.get("expected") or {}).get("scope")
        if not expected or scope_key(data, expected) != scope_key(data, scope):
            continue
        outcome = attempt.get("outcome")
        if later(attempt.get("started")) or (outcome != EXPIRED and later(attempt.get("closed"))):
            return False
        if outcome == "open":
            waited = _minutes_since(attempt.get("delivered"), now)
            if waited is not None and waited >= DELIVERED_GRACE_MINUTES:
                delivered = True
            elif waited is not None or not expiry_due(attempt, now):
                in_flight = True
    running = False
    for item in scope_items(data, scope):
        if session in (item.get("owner"), (item.get("lock") or {}).get("holder")):
            if later(item.get("started")) or later(item.get("acted_at")):
                return False
        if item.get("state") == "running" and not item_is_held(data, item):
            running = True
    return delivered or (not in_flight and (running or bool(eligible_queue(data, scope))))


def missing_progress(data, now):
    rows = []
    for scope, (_, key, session, row) in latest_rotations(data).items():
        abandoned = row.get("abandoned")
        stamp = abandoned.get("at") if isinstance(abandoned, dict) else abandoned
        stamp = stamp or row.get("restored_in_place") or row.get("restored")
        waited = _minutes_since(stamp, now)
        if waited is None or waited < ROTATION_GRACE_MINUTES or scope_is_held(data, scope):
            continue
        if needs_work(data, scope, session, _parse_utc(stamp), now):
            rows.append(dict(kind="rotation-progress", scope=scope, session=session, id=key,
                             phase="cancel" if abandoned else "restore", minutes=int(waited)))
    return rows


def incomplete_transfers(data, now):
    """The managed successor settles its predecessor after resume and wake verification."""
    rows = []
    for key, row in (data.get("coordinator_rotations") or {}).items():
        new = row.get("new")
        if row.get("status") != "transferred" or not new or row.get("abandoned"):
            continue
        old = (data.get("settled") or {}).get(row.get("old")) or {}
        current = (data.get("coordinators") or {}).get(new) or {}
        if old.get("coordinator_successor") != new or old.get("thread_settled") or not current.get("reports_to"):
            continue
        waited = _minutes_since(old.get("settled"), now)
        if waited is not None and waited >= ROTATION_GRACE_MINUTES:
            rows.append(dict(kind="orchestrator-rotation", scope="", session=new, id=key, minutes=int(waited)))
    return rows
