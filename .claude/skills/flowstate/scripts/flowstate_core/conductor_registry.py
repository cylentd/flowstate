"""Conductor registrations: hello merge, handoff to a successor thread, and the chain walk.

Pure functions on the ledger dict. flowstate.py owns the lock and the file; its hello,
who, handoff and chain commands call these. Spec: lead/continuous.md.
"""
from datetime import datetime, timezone

from .schema import ROOT_MARK

CONDUCTOR_STALE = 24 * 3600.0
# Longest predecessor chain `chain` accepts. A conductor rotates about once per 150k of context,
# so 50 rotations is weeks of continuous work; anything longer is a loop or a runaway launch.
MAX_CHAIN = 50
# The host names a delegated worker thread's id with this prefix.
WORKER_PREFIX = "thread:delegated-task:"
# `hello --root` writes ROOT_MARK: the user started this top-level thread with /lead.
# `coordinator` writes it for a top-level thread the user started with /flowstate.
# `chain` accepts only a root that carries it, and `handoff` and `launch` never set it.
# Keys a re-sent hello keeps from the entry it replaces (a session-start hook may re-send hello on
# every compact or clear, and must not erase a rotation's state).
KEPT_ON_HELLO = ("rotate", "heartbeat", "predecessor", "path", "root", "handoff_note", "lead", "coordinator")
# Keys a successor inherits from the registration it replaces.
INHERITED_ON_HANDOFF = ("path", "rotate")
# The number of a scope's first Lead. Each handoff or launch onto the scope adds one, so a
# restart thread gets a unique title, "Lead · <scope> #<n>". A registration
# written before numbering has no "lead" key and counts as the first.
FIRST_LEAD = 1


def lead_number(entry):
    try:
        return int((entry or {}).get("lead") or FIRST_LEAD)
    except (TypeError, ValueError):
        return FIRST_LEAD  # a hand-edited value must not break who, handoff or launch


class Fail(Exception):
    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


def is_stale(seen, now=None):
    """True when `seen` is older than CONDUCTOR_STALE at `now` (default: the real UTC clock)."""
    try:
        stamp = datetime.fromisoformat(str(seen).replace("Z", "+00:00"))
    except ValueError:
        return True
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return ((now or datetime.now(timezone.utc)) - stamp).total_seconds() > CONDUCTOR_STALE


def session_tokens(entry):
    return str((entry or {}).get("session", "")).split()


def t3_tokens(session):
    return {t for t in str(session).split() if t.startswith("t3:")}


def live_scope(data, token):
    """The scope whose live registration holds this t3:<id> token, or None."""
    for scope, entry in data["conductors"].items():
        if token in session_tokens(entry):
            return scope

    return None


def registration(data, token):
    """The live or settled registration record for a t3:<id> token, or None."""
    scope = live_scope(data, token)
    if scope:
        return data["conductors"][scope]

    return (data.get("coordinators") or {}).get(token) or (data.get("settled") or {}).get(token)


def one_thread_token(value, what):
    """value must be exactly one t3:<id> token, and not a worker (delegated-task) thread."""
    if len(str(value).split()) != 1 or not str(value).startswith("t3:") or str(value) == "t3:":
        raise Fail(f"{what} must be exactly one t3:<thread id> token, got '{value}'", 2)
    if str(value)[len("t3:"):].startswith(WORKER_PREFIX):
        raise Fail(f"{what} {value} is a worker thread", 2)

    return str(value)


def is_worker_token(token):
    return str(token).startswith("t3:" + WORKER_PREFIX)


def root_claim_problem(session, caller):
    """Why this call may not write a root mark for session, else None.

    caller is the calling thread's id from the host ('' when the host gives none). A worker never
    claims a root, a worker token is never a root, and a known caller marks only its own token.
    """
    tokens = t3_tokens(session)
    if caller.startswith(WORKER_PREFIX):
        return f"t3:{caller} is a worker thread and cannot claim a root"
    workers = sorted(t for t in tokens if is_worker_token(t))
    if workers:
        return f"{workers[0]} is a worker thread and cannot be a root"
    if caller and f"t3:{caller}" not in tokens:
        return f"t3:{caller} can only mark its own registration a root"
    return None


def check_root_claim(session, caller):
    problem = root_claim_problem(session, caller)
    if problem:
        raise Fail(problem, 2)


def register_coordinator(data, session, stamp, caller=""):
    """Store a Coordinator root under its t3:<id> token. Not a repo key: who never lists it."""
    check_root_claim(session, caller)
    tokens = sorted(t3_tokens(session))
    if len(tokens) != 1:
        raise Fail("--session must hold exactly one t3:<thread id> token", 2)
    token = one_thread_token(tokens[0], "--session token")
    if token in (data.get("settled") or {}):
        raise Fail(f"{token} is settled in the ledger; use a non-retired Coordinator thread", 2)
    data.setdefault("coordinators", {})[token] = {"session": session, "seen": stamp, "root": ROOT_MARK}

    return token


def is_coordinator(data, token):
    """Only the Coordinator registry confers this role, not a Lead's root mark."""
    return ((data.get("coordinators") or {}).get(token) or {}).get("root") == ROOT_MARK


def coordinator_for(data, scope):
    """Use the scope binding, or the sole registered Coordinator for an unbound Lead."""
    entry = data['conductors'].get(scope)
    if not entry:
        return None
    registry = data.get('coordinators') or {}
    token = entry.get('coordinator')
    if not token and len(registry) == 1:
        token = next(iter(registry))
    if not is_coordinator(data, token) or token in (data.get('settled') or {}):
        return None
    return None if is_stale(registry[token].get('seen')) else token


def launch(data, by_token, to_token, scope, note, stamp, path=None, replace=False):
    """A marked Coordinator launches a Lead for scope: the Lead's entry names it as predecessor.
    A registration already on the scope is settled, as hand_off does. A live one needs replace."""
    by_token = one_thread_token(by_token, "--by")
    to_token = one_thread_token(to_token, "--to")
    if by_token == to_token:
        raise Fail("--to is the launching coordinator itself", 2)
    if not is_coordinator(data, by_token):
        raise Fail(f"{by_token} is not a registered coordinator (conductor-ledger coordinator)", 2)
    if to_token in (data.get("coordinators") or {}):
        raise Fail(f"{to_token} is a registered coordinator, not a Lead", 2)
    if live_scope(data, to_token):
        raise Fail(f"{to_token} is already a live registration", 2)
    old = data["conductors"].get(scope)
    if old and not replace and not is_stale(old.get("seen")):
        raise Fail(f"{scope} has a live registration ({old.get('session')}); pass --replace only "
                   "when the user retired its owner", 2)
    if not old and not path:
        raise Fail(f"{scope} has no registration to inherit a path from; pass --path", 2)
    entry = {"session": to_token, "seen": stamp, "predecessor": by_token, "coordinator": by_token, "handoff_note": note,
             "lead": lead_number(old) + 1 if old else FIRST_LEAD}
    if old:
        entry.update({k: old[k] for k in INHERITED_ON_HANDOFF if old.get(k)})
        for token in t3_tokens(old.get("session")):
            data.setdefault("settled", {})[token] = dict(old, scope=scope, settled=stamp, note=note)
    if path:
        entry["path"] = path
    data["conductors"][scope] = entry

    return scope


def hello_entry(old, session, stamp, fields):
    """The entry hello stores. fields holds the given path, heartbeat, rotate and root flags.
    An entry for the same t3 token is merged, not replaced."""
    entry = {"session": session, "seen": stamp}
    if old and t3_tokens(old.get("session")) & t3_tokens(session):
        entry.update({k: old[k] for k in KEPT_ON_HELLO if k in old})
    if fields.get("path"):
        entry["path"] = fields["path"]  # the conductor's repo folder; a scope key needs it
    if fields.get("heartbeat"):
        entry["heartbeat"] = fields["heartbeat"]  # a T3 scheduled task id
    if fields.get("rotate"):
        entry["rotate"] = True  # the guard says rotate, not clear, at the context limits
    if fields.get("root"):
        entry["root"] = ROOT_MARK
    return entry


def who_rows(conductors):
    rows = []
    for repo in sorted(conductors):
        reg = conductors[repo]
        row = {"repo": repo, "session": reg["session"], "seen": reg["seen"], "stale": is_stale(reg["seen"]),
               "lead": lead_number(reg)}
        for key in ("path", "predecessor", "handoff_note"):
            if reg.get(key):
                row[key] = reg[key]
        rows.append(row)
    return rows


def hand_off(data, old_token, new_token, note, stamp, scope=None):
    """Move one scope of old_token to new_token. Returns (scope, old registration).
    A thread holding several keys must name the one it moves (each key gets its own successor)."""
    held = [k for k, e in data["conductors"].items() if old_token in session_tokens(e)]
    if scope is not None and scope not in held:
        raise Fail(f"{old_token} does not hold the live registration for {scope}", 2)
    if scope is None and len(held) > 1:
        raise Fail(f"{old_token} holds {len(held)} keys ({', '.join(held)}); pass --scope", 2)
    scope = scope or (held[0] if held else None)
    if scope is None:
        raise Fail(f"{old_token} is not the live registration for any scope", 2)
    if live_scope(data, new_token):
        raise Fail(f"{new_token} is already a live registration", 2)
    old = data["conductors"][scope]
    entry = {"session": new_token, "seen": stamp, "predecessor": old_token, "handoff_note": note,
             "coordinator": old.get("coordinator"),
             "lead": lead_number(old) + 1}
    entry.update({k: old[k] for k in INHERITED_ON_HANDOFF if old.get(k)})
    data.setdefault("settled", {})[old_token] = dict(old, scope=scope, settled=stamp, note=note)
    data["conductors"][scope] = entry
    return scope, old


def chain_root(data, token):
    """Walk predecessor links from token to the registration nobody handed off to. That root
    must carry the ROOT_MARK: the user typed /lead there. Refuses an unknown id, a cycle, a
    chain over MAX_CHAIN, an unmarked root and a worker-thread root."""
    seen = []
    while True:
        reg = registration(data, token)
        if reg is None:
            raise Fail(f"{token} is not a known registration", 2)
        if token in seen:
            raise Fail(f"cycle in the predecessor chain at {token}", 2)
        seen.append(token)
        if len(seen) > MAX_CHAIN:
            raise Fail(f"predecessor chain is longer than {MAX_CHAIN}", 2)
        if not reg.get("predecessor"):
            if reg.get("root") != ROOT_MARK:
                raise Fail(f"{token} is a chain root the user did not mark (hello --root)", 2)
            if is_worker_token(token):
                raise Fail(f"{token} is a worker thread and cannot be a root", 2)
            return token
        token = reg["predecessor"]
