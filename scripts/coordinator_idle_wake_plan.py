"""Who --wake should wake, and the record that keeps it to one wake per stalled Lead rotation."""

import hashlib
import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from flowstate_core.conductor_registry import bound_coordinator, is_stale, lead_number, t3_tokens
from flowstate_core.idle_check import format_row
from flowstate_core.resume_claim import try_lock
from flowstate_core.self_pull import _is_serving_orchestrator, _parse_utc

# `unsettled` is bookkeeping for the successor Lead, not a stall.
WAKE_ROW_KINDS = frozenset({"idle", "answer", "delivered", "rotation", "stuck"})
LOCK_SUFFIX = ".wake.lock"
WOKEN_SUFFIX = ".woken.json"
# `thread send` takes no request id, so the message carries one and a retry looks for it first.
DELIVERY_PREFIX = "flowstate-wake-"
DELIVERY_ID_CHARS = 16  # 64 bits of the claim key, far past any collision among one ledger's stalls.
ARRIVED, BUSY, UNREADABLE, RESEND = "arrived", "mid-run", "unreadable", "resend"
WAITING = "waiting for user input"


def delivery_id(key):
    return DELIVERY_PREFIX + key[:DELIVERY_ID_CHARS]


def pending_claim(recipient, stamp):
    """A claim not yet confirmed. A confirmed claim is the timestamp alone."""
    return {"at": stamp, "to": recipient}


def claim_time(claim):
    return claim["at"] if type(claim) is dict else claim


def restamp(claim, stamp):
    return {**claim, "at": stamp} if type(claim) is dict else stamp


def valid_claim(claim):
    if type(claim) is dict and (claim.keys() != {"at", "to"} or type(claim["to"]) is not str):
        return False
    at = claim_time(claim)
    return type(at) is str and bool(_parse_utc(at))


@contextmanager
def wake_lock(log):
    """Yield whether this run owns the wake record. Closing the file, or dying, releases it."""
    with log.with_suffix(LOCK_SUFFIX).open("a+b") as handle:
        yield try_lock(handle)


def load_woken(path, unique_object):
    """Return {key: claim}. A missing file is a first run; anything else raises."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    woken = json.loads(text, object_pairs_hook=unique_object)
    if type(woken) is not dict or not all(valid_claim(claim) for claim in woken.values()):
        raise ValueError("not a map of keys to claims")
    return woken


def keep_woken(woken, active, now, retention_days, max_history):
    """Keep every claim whose stall is active. Expire and cap only the cleared ones."""
    stamp = now.isoformat(timespec="seconds")
    oldest = now - timedelta(days=retention_days)
    live = {key: restamp(claim, stamp) for key, claim in woken.items() if key in active}
    history = sorted(((key, claim) for key, claim in woken.items()
                      if key not in active and _parse_utc(claim_time(claim)) >= oldest),
                     key=lambda item: claim_time(item[1]))
    return dict(history[-max_history:]) | live


def recheck(claim, key, recipient, read):
    """Settle a pending claim before any resend: ARRIVED, BUSY, UNREADABLE or RESEND."""
    view = read(claim["to"].removeprefix("t3:"))
    if view is None:
        # A replaced recipient that cannot be read must not hold the stall for ever.
        return UNREADABLE if claim["to"] == recipient else RESEND
    mid_run, _, texts = view
    if any(delivery_id(key) in text for text in texts):
        return ARRIVED
    return BUSY if mid_run else RESEND  # A message queued behind a run may not be listed yet.


def send_hold(recipient, read):
    """Why nothing may be sent to `recipient` now, or None. A send to a waiting thread answers its question."""
    view = read(recipient.removeprefix("t3:"))
    if view is None:
        return UNREADABLE
    return WAITING if view[1] else None


def lead_rotation_key(data, scope):
    """One key per rotation of `scope`'s Lead: a new thread or a completed in-place refresh."""
    entry = (data.get("conductors") or {}).get(scope) or {}
    session = entry.get("session", "")
    tokens = t3_tokens(session)
    refreshes = sum(1 for row in (data.get("lead_rotations") or {}).values()
                    if isinstance(row, dict) and row.get("scope") == scope
                    and row.get("old") in tokens | {session} and row.get("restored_in_place"))
    identity = {"scope": scope, "session": sorted(tokens) or session,
                "lead": lead_number(entry), "refreshes": refreshes}
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def owning_orchestrator(data, row):
    """Resolve the project Orchestrator that owns `row`'s scope, live or stale."""
    scope = row["scope"]
    if token := bound_coordinator(data, scope):
        return token
    for token in sorted(t3_tokens(row["session"])):
        if _is_serving_orchestrator(data, token):
            return token
    binding = ((data.get("conductors") or {}).get(scope) or {}).get("project_binding")
    if not binding:
        return None
    never = datetime.min.replace(tzinfo=timezone.utc)
    bound = [(_parse_utc(entry.get("seen")) or never, token)
             for token, entry in (data.get("coordinators") or {}).items()
             if isinstance(entry, dict) and entry.get("project_binding") == binding
             and _is_serving_orchestrator(data, token)]
    return max(bound)[1] if bound else None


def wake_target(data, row, now):
    """Return (role, recipient, orchestrator) for `row`: the EA when the Orchestrator is stale."""
    orch = owning_orchestrator(data, row)
    if not orch or not orch.startswith("t3:"):
        return None
    entry = (data.get("coordinators") or {}).get(orch) or {}
    if not is_stale(entry.get("seen"), now):
        return "orchestrator", orch, orch
    ea = entry.get("reports_to")
    ea_entry = (data.get("executives") or {}).get(ea) if isinstance(ea, str) else None
    if ea_entry and ea.startswith("t3:") and not is_stale(ea_entry.get("seen"), now):
        return "ea", ea, orch
    return None


def plan_wakes(data, rows, woken, now):
    """Return (keys still stalled, {(role, recipient): {key: items}} for stalls with no confirmed wake)."""
    active, pending = set(), {}
    for row in rows:
        if row["kind"] not in WAKE_ROW_KINDS:
            continue
        key = lead_rotation_key(data, row["scope"])
        active.add(key)
        target = wake_target(data, row, now)
        if type(woken.get(key)) is str or not target:
            continue
        role, recipient, orch = target
        pending.setdefault((role, recipient), {}).setdefault(key, []).append((row, orch))
    return active, pending


def wake_message(role, group):
    items = [item for rows in group.values() for item in rows]
    ids = "Delivery id: " + " ".join(sorted(delivery_id(key) for key in group))
    if role != "ea":
        lines = ["Flowstate idle-check wake: stalled or stopped Lead needs attention.", ids]
        for row, _ in items:
            lines.extend(format_row(row))
        lines.append("\nRun `flowstate.py idle-check` and inspect the listed Lead thread(s).")
        return "\n".join(lines)
    lines = ["Flowstate idle-check wake: project Orchestrator is stuck (stale).", ids]
    for orch in sorted({orch for _, orch in items}):
        lines.append(f"Orchestrator {orch}:")
        for row, item_orch in items:
            if item_orch == orch:
                lines.extend(f"  {line}" for line in format_row(row))
    lines.append("\nRun `flowstate.py portfolio` and `flowstate.py idle-check` to check the stuck Orchestrator.")
    return "\n".join(lines)
