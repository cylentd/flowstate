"""Conductor registrations: hello merge, handoff to a successor thread, and the chain walk.

Pure functions on the ledger dict. conductor-ledger.py owns the lock and the file; its hello,
who, handoff and chain commands call these. Spec: shared/skills/lead/continuous.md.
"""
import os
from datetime import datetime, timezone

CONDUCTOR_STALE = 24 * 3600.0
# Longest predecessor chain `chain` accepts. Rotation is intended (it clears context): demo-app
# rotated ~45 times on 2026-12-02, so 30 days at that rate is ~1350, rounded up to 2000 for margin.
# The cycle check stops loops; this bound only stops a runaway launcher.
MAX_CHAIN = 2000
# Set on a scope that named no project when its Orchestrator was replaced (#2123). Renewal, adoption
# and handoff keep it; only an ordinary Lead launch drops it and binds the scope.
WITHHELD = "binding_withheld"
# T3 names a worker thread's id with this prefix (same rule as claude/hooks/conductor_id.py).
WORKER_PREFIX = "thread:delegated-task:"
# `hello --david` writes this mark: the thread was a top-level thread Owner typed /lead in.
# `coordinator` writes it for a top-level thread Owner typed /flowstate in (2026-11-24).
# `chain` accepts only a root that carries it, and `handoff` and `launch` never set it.
ROOT_MARK = "--david".removeprefix("--")
# Keys a re-sent hello keeps from the entry it replaces (the SessionStart hook re-sends hello on
# every compact or clear, and must not erase a rotation's state).
KEPT_ON_HELLO = ("rotate", "heartbeat", "predecessor", "path", "root", "handoff_note", "lead", "coordinator",
                 "project_binding", WITHHELD)
# Keys a successor inherits from the registration it replaces.
LEGACY_HOLD_FLAGS = ("held", "paused", "hold")
INHERITED_ON_HANDOFF = ("path", "rotate", "project_binding", WITHHELD, *LEGACY_HOLD_FLAGS)
# What an Orchestrator successor keeps: who it reports to, its project, and which user invocation
# granted the root. None of these is its place in the predecessor chain.
KEPT_ON_TRANSFER = ("role", "reports_to", "project_binding", "root_provenance")
EA, ORCHESTRATOR, LEAD, WORKER = "ea", "orchestrator", "lead", "worker"
# The number of a scope's first Lead. Each handoff or launch onto the scope adds one, so a
# restart thread gets a unique title, "Lead · <scope> #<n>" (Owner, 2026-11-25). A registration
# written before numbering has no "lead" key and counts as the first.
FIRST_LEAD = 1


SETTLE_TOOL = "t3_thread_organize"  # the T3 call that settles a retired thread; a script cannot make it


def settle_call(token):
    """(raw thread id, the exact one-line settle call) for a retired t3:<id> token."""
    raw = str(token).removeprefix("t3:")
    return raw, f"{SETTLE_TOOL} action=settle threadId={raw}"


def settle_lines(data, old_session):
    """The printed lines for each t3 token of a retired registration that landed in data["settled"]."""
    lines = []
    for token in sorted(t3_tokens(old_session)):
        if token in (data.get("settled") or {}):
            raw, call = settle_call(token)
            lines += [f"retired thread: {raw}", f"settle: {call}"]
    return lines


def thread_settled(data, token, stamp, refused=False):
    """Acknowledge that the T3 thread of a settled registration was settled (idempotent); refused clears it."""
    entry = (data.get("settled") or {}).get(token)
    if entry is None:
        raise Fail(f"{token} is not a settled registration", 2)
    if refused:
        entry.pop("thread_settled", None)
    else:
        entry.setdefault("thread_settled", stamp)


def lead_number(entry):
    try:
        return int((entry or {}).get("lead") or FIRST_LEAD)
    except (TypeError, ValueError):
        return FIRST_LEAD  # a hand-edited value must not break who, handoff or launch


class Fail(Exception):
    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


def with_fix(message, hint, code=2):
    """A Fail whose message ends with what to do next, in the form brief_lint's refusal lines use (#1038)."""
    return Fail(f"{message}; fix: {hint}", code)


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
    """Prefer a current inherited registration, and keep stale registrations available for renewal."""
    held = [(scope, entry) for scope, entry in (data.get("conductors") or {}).items() if token in session_tokens(entry)]
    best = min(held, key=lambda row: (is_stale(row[1].get("seen")), not row[1].get("predecessor")), default=None)
    return best[0] if best else None


def agent_led(data, token):
    """The scopes this thread leads for an Orchestrator. A Lead the user started, and its successors,
    lead for the user. An unreadable chain counts as launched."""
    def launched(entry):
        try:
            return launched_by_orchestrator(data, token, entry)
        except Fail:
            return True
    return [scope for scope, entry in (data.get("conductors") or {}).items()
            if token in session_tokens(entry) and entry.get("predecessor") and launched(entry)]


def registration(data, token):
    """The live or settled registration record for a t3:<id> token, or None."""
    scope = live_scope(data, token)
    if scope:
        return data["conductors"][scope]

    for registry in ("coordinators", "executives", "settled"):
        if entry := (data.get(registry) or {}).get(token):
            return entry
    return None


def never_registered(data, token):
    """Proof that a thread is outside Flowstate: every registration is readable and none names it, not even an
    empty record. A damaged ledger proves nothing."""
    try:
        sessions = [entry["session"].split() for entry in data["conductors"].values()]
        others = [data.get(name, {}) for name in ("coordinators", "executives", "settled")]
    except (KeyError, TypeError, AttributeError):
        return False
    return (all(held and token not in held for held in sessions)
            and all(isinstance(rows, dict) and token not in rows for rows in others))


def one_thread_token(value, what):
    """value must be exactly one t3:<id> token, and not a worker (delegated-task) thread."""
    if not isinstance(value, str) or value.split() != [value] or not value.startswith("t3:") or value == "t3:":
        raise Fail(f"{what} must be exactly one t3:<thread id> token, got '{value}'", 2)
    if str(value)[len("t3:"):].startswith(WORKER_PREFIX):
        raise Fail(f"{what} {value} is a worker thread", 2)

    return value


def lead_role_collision(data, token):
    if token in (data.get("coordinators") or {}):
        return ORCHESTRATOR
    if token in (data.get("executives") or {}):
        return EA
    return None


def require_available_lead_role(data, token):
    if role := lead_role_collision(data, token):
        raise Fail(f"{token} is already a registered {role}; use a separate Lead thread", 2)
    if token in (data.get("settled") or {}):
        raise Fail(f"{token} is settled; use a fresh Lead thread", 2)


def current_t3_thread():
    return one_thread_token(f"t3:{os.environ.get('T3CODE_THREAD_ID', '').strip()}", "caller")


def check_root_claim(tokens):
    """Validate root identities and bind the claim to the reported T3 caller when available."""
    if os.environ.get("T3CODE_THREAD_ID", "").strip():
        caller = current_t3_thread()
        if tokens != {caller}:
            raise Fail(f"{caller} can only mark its own registration a root", 2)
    for token in sorted(tokens):
        one_thread_token(token, "--session token")


def caller_lead_scopes(data):
    """Return the scopes registered to the calling T3 Lead."""
    try:
        token = current_t3_thread()
    except Fail:
        return ()
    return tuple(scope for scope, entry in data["conductors"].items() if token in session_tokens(entry))


def register_coordinator(data, session, stamp):
    """Register a root or renew a Coordinator under its t3:<id> token."""
    tokens = t3_tokens(session)
    if len(tokens) != 1:
        raise Fail("--session must hold exactly one t3:<thread id> token", 2)
    check_root_claim(tokens)
    token, = tokens
    if token in (data.get("settled") or {}):
        raise Fail(f"{token} is settled in the ledger; use a non-retired Orchestrator thread", 2)
    if token in (data.get("executives") or {}):
        raise Fail(f"{token} is the Executive Assistant; an Orchestrator needs its own thread", 2)
    registry = data.setdefault("coordinators", {})
    if token not in registry and (scopes := agent_led(data, token)):
        raise Fail(f"{token} is the Lead of {', '.join(scopes)}; an Orchestrator needs its own thread", 2)
    registry.setdefault(token, {
        "root": ROOT_MARK, "registered": stamp, "role": ORCHESTRATOR,
        "root_provenance": {"via": "/flowstate", "token": token},
    }).update(session=session, seen=stamp)

    return token


def is_coordinator(data, token):
    """A current Coordinator registration can be a root or an inherited role."""
    entry = (data.get("coordinators") or {}).get(token) or {}
    return entry.get("root") == ROOT_MARK or bool(entry.get("predecessor"))


def coordinator_successor(data, token):
    """Follow rotations for existing authority grants without changing the grant's root."""
    settled = data.get("settled") or {}
    seen = set()
    while successor := (settled.get(token) or {}).get("coordinator_successor"):
        if token in seen or len(seen) >= MAX_CHAIN:
            raise Fail(f"invalid Orchestrator rotation chain at {token}", 2)
        seen.add(token)
        token = successor
    if seen and not is_coordinator(data, token):
        raise Fail(f"{token} is no longer a registered Orchestrator", 2)
    return token


def bound_coordinator(data, scope, *, allow_unbound=True):
    """The registered, unsettled Coordinator a scope reports to, live or stale; None when none."""
    entry = data['conductors'].get(scope)
    if not entry:
        return None
    registry = data.get('coordinators') or {}
    token = (data.get('coordinator_bindings') or {}).get(scope, entry.get('coordinator'))
    if allow_unbound and not token and len(registry) == 1 and not portfolio_managed(data):
        token = next(iter(registry))
    if not is_coordinator(data, token) or token in (data.get('settled') or {}):
        return None
    return None if projects_conflict(entry, registry[token]) else token


def portfolio_managed(data):
    """True once an EA or a project-bound Orchestrator is registered. The only Orchestrator in the
    ledger may then belong to another project, so an unbound scope must not fall back to it."""
    return bool(data.get("executives")) or any(
        entry.get("project_binding") or entry.get("reports_to") for entry in (data.get("coordinators") or {}).values())


def projects_conflict(left, right):
    """True when both registrations name a project and the names differ."""
    mine, theirs = (left or {}).get("project_binding"), (right or {}).get("project_binding")
    return bool(mine and theirs and mine != theirs)


def require_same_project(data, scope, token):
    """A scope bound to a project moves only to an Orchestrator bound to that same project."""
    project = (data["conductors"].get(scope) or {}).get("project_binding")
    mine = data["coordinators"][token].get("project_binding")
    if project and project != mine:
        raise Fail(f"{scope} belongs to project {project}, not {mine or 'an Orchestrator that names none'}", 2)


def bind_scope(data, scope, token):
    """Route a registered scope's reports to an Orchestrator of the same project."""
    require_same_project(data, scope, token)
    project = data["coordinators"][token].get("project_binding")
    if project and not data["conductors"][scope].get(WITHHELD):
        data["conductors"][scope]["project_binding"] = project
    data.setdefault("coordinator_bindings", {})[scope] = token


def coordinator_for(data, scope, *, allow_unbound=True, now=None):
    """Resolve the live bound Coordinator, with an optional fallback for report routing."""
    token = bound_coordinator(data, scope, allow_unbound=allow_unbound)
    if token is None:
        return None
    return None if is_stale(data['coordinators'][token].get('seen'), now) else token


def launch_coordinator(data, scope):
    """The t3:<id> token of the Coordinator that launched this scope's Lead (the launch --by token),
    recorded as the scope's report binding; None when no launch recorded one."""
    entry = data['conductors'].get(scope) or {}
    token = (data.get('coordinator_bindings') or {}).get(scope, entry.get('coordinator'))
    return token if token and str(token).startswith('t3:') else None


def stale_coordinator_lines(data, scopes, now=None):
    """One warning per registered Coordinator, bound to one of scopes, whose registration is stale."""
    lines, seen = [], set()
    for scope in sorted(scopes):
        token = bound_coordinator(data, scope)
        if token is None or token in seen or not is_stale(data['coordinators'][token].get('seen'), now):
            continue
        seen.add(token)
        lines.append(f"warning: Orchestrator {token} (bound to {scope}) is stale, last seen "
                     f"{data['coordinators'][token].get('seen')}; its reports are not delivered until it "
                     "renews with `orchestrator --session`")
    return lines


def lead_for(data, scope, now=None):
    """The address of the scope's live Lead: its t3:<id> token, else the session name of a terminal
    Lead. None when no Lead is registered or the registration is stale."""
    entry = data['conductors'].get(scope)
    if not entry or is_stale(entry.get('seen'), now):
        return None
    return next((t for t in session_tokens(entry) if t.startswith('t3:')), entry.get('session'))


def require_rotation_dispatch(data, scope, token):
    for row in (data.get("lead_rotations") or {}).values():
        if row["scope"] != scope or row.get("restored_in_place") or row.get("abandoned"):
            continue
        if row["old"] == token:
            reason = "rotation predecessor is retired" if row.get("new") else "Lead rotation is pending"
            raise Fail(reason, 2)
        if row.get("new") == token and not row.get("restored"):
            raise Fail("rotation successor has not restored the checkpoint", 2)


def require_unretired(data, scope, token):
    retired = (data.get("settled") or {}).get(token, {})
    if retired.get("scope") == scope and retired.get("rotation"):
        raise Fail("rotation predecessor is retired", 2)


def launch(data, by_token, to_token, scope, note, stamp, path=None, replace=False, rotate=True):
    """A marked Coordinator launches a Lead for scope: the Lead's entry names it as predecessor.
    A registration already on the scope is settled, as hand_off does. A live one needs replace."""
    by_token = one_thread_token(by_token, "--by")
    to_token = one_thread_token(to_token, "--to")
    if by_token == to_token:
        raise Fail("--to is the launching orchestrator itself", 2)
    if not is_coordinator(data, by_token):
        raise Fail(f"{by_token} is not a registered orchestrator (conductor-ledger orchestrator)", 2)
    require_available_lead_role(data, to_token)
    require_same_project(data, scope, by_token)
    held = [entry for entry in data["conductors"].values() if to_token in session_tokens(entry)]
    if any(not is_stale(entry.get("seen")) for entry in held):
        raise Fail(f"{to_token} is already a live registration", 2)
    if any(projects_conflict(entry, data["coordinators"][by_token]) for entry in held):
        raise Fail(f"{to_token} already leads a scope in another project", 2)
    old = data["conductors"].get(scope)
    if old and not replace and not is_stale(old.get("seen")):
        raise Fail(f"{scope} has a live registration ({old.get('session')}); pass --replace only "
                   "when the user retired its owner", 2)
    if not old and not path:
        raise Fail(f"{scope} has no registration to inherit a path from; pass --path", 2)
    entry = {"session": to_token, "seen": stamp, "predecessor": by_token, "handoff_note": note,
             "lead": lead_number(old) + 1 if old else FIRST_LEAD}
    if old:
        entry.update({k: old[k] for k in INHERITED_ON_HANDOFF if old.get(k) and k != WITHHELD})
        for token in t3_tokens(old.get("session")) - {to_token}:  # a re-registered thread is not retired
            data.setdefault("settled", {})[token] = dict(old, scope=scope, settled=stamp, note=note)
    if rotate:
        entry["rotate"] = True
    elif rotate is False:
        entry.pop("rotate", None)
    if path:
        entry["path"] = path
    data["conductors"][scope] = entry
    bind_scope(data, scope, by_token)

    return scope


def hello_entry(old, session, stamp, fields):
    """The entry hello stores. fields holds the given path, heartbeat, rotate and owner flags.
    An overlapping registration may keep its chain authority only for previously registered identities."""
    old = old or {}
    tokens = t3_tokens(session)
    previous_tokens = t3_tokens(old.get("session"))
    if fields.get("owner"):
        check_root_claim(tokens)
    entry = {"session": session, "seen": stamp, **{key: old[key] for key in LEGACY_HOLD_FLAGS if key in old}}
    if previous_tokens & tokens:
        if (old.get("root") == ROOT_MARK or old.get("predecessor")) and tokens - previous_tokens:
            raise Fail("registration renewal cannot add T3 identities", 2)
        entry.update({k: old[k] for k in KEPT_ON_HELLO if k in old})
    if fields.get("path"):
        entry["path"] = fields["path"]  # the conductor's repo folder; a scope key needs it
    if fields.get("heartbeat"):
        entry["heartbeat"] = fields["heartbeat"]  # a T3 scheduled task id
    if fields.get("rotate"):
        entry["rotate"] = True  # the guard says rotate, not clear, at the context limits
    if fields.get("owner"):
        entry["root"] = ROOT_MARK
    return entry


def settle_launched(data, scope, session, stamp):
    """Keep the record of an agent-launched Lead that another registration replaces, so its thread does
    not come back as one nobody launched."""
    old = data["conductors"].get(scope) or {}
    for token in t3_tokens(old.get("session")) - t3_tokens(session):
        if scope in agent_led(data, token):
            data.setdefault("settled", {})[token] = dict(old, scope=scope, settled=stamp, note="replaced by hello")


def kept_binding(old):
    """What a scope keeps when another thread registers it: its project, or the lack of one."""
    return {key: old[key] for key in ("project_binding", WITHHELD) if old.get(key)}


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


def handoff_scope(data, old_token, scope=None):
    """Find the one scope being handed off, requiring a choice when several are held."""
    one_thread_token(old_token, "--from")
    held = [k for k, e in data["conductors"].items() if old_token in session_tokens(e)]
    if scope is not None and scope not in held:
        raise Fail(f"{old_token} does not hold the live registration for {scope}", 2)
    if scope is None and len(held) > 1:
        raise Fail(f"{old_token} holds {len(held)} keys ({', '.join(held)}); pass --scope", 2)
    scope = scope or (held[0] if held else None)
    if scope is None:
        raise Fail(f"{old_token} is not the live registration for any scope", 2)
    return scope


def hand_off(data, old_token, new_token, note, stamp, scope=None):
    """Move one scope of old_token to new_token. Returns (scope, old registration)."""
    scope = handoff_scope(data, old_token, scope)
    new_token = one_thread_token(new_token, "--to")
    require_available_lead_role(data, new_token)
    if live_scope(data, new_token):
        raise Fail(f"{new_token} is already a live registration", 2)
    old = data["conductors"][scope]
    if old.get("coordinator"):
        # Move a legacy report binding to the scope where future rebinds update it.
        data.setdefault("coordinator_bindings", {}).setdefault(scope, old["coordinator"])
    entry = {"session": new_token, "seen": stamp, "predecessor": old_token, "handoff_note": note,
             "lead": lead_number(old) + 1}
    entry.update({k: old[k] for k in INHERITED_ON_HANDOFF if old.get(k)})
    data.setdefault("settled", {})[old_token] = dict(old, scope=scope, settled=stamp, note=note)
    data["conductors"][scope] = entry
    return scope, old


def chain_tokens(data, token, entry=None):
    """The predecessor chain from token to the registration nobody handed off to, root last. That
    root must carry the ROOT_MARK: Owner typed the entry command there. Refuses an unknown id, a
    cycle, a chain over MAX_CHAIN and an unmarked root."""
    seen = {}  # a dict keeps the walk order and finds a cycle in constant time
    while True:
        reg = entry if not seen and entry is not None else registration(data, token)
        if reg is None:
            raise Fail(f"{token} is not a known registration", 2)
        if token in seen:
            raise Fail(f"cycle in the predecessor chain at {token}", 2)
        seen[token] = True
        if len(seen) > MAX_CHAIN:
            raise Fail(f"predecessor chain is longer than {MAX_CHAIN}", 2)
        if not reg.get("predecessor"):
            if reg.get("root") != ROOT_MARK:
                raise Fail(f"{token} is a chain root the user did not mark (hello --david)", 2)
            one_thread_token(token, "chain root")
            return list(seen)
        token = reg["predecessor"]


def chain_root(data, token):
    return chain_tokens(data, token)[-1]


def launched_by_orchestrator(data, token, entry=None):
    """True when an Orchestrator, live or rotated away, sits above this registration in its chain.
    The root above that Orchestrator may be itself or the Executive Assistant, so asking what the
    root is would miss every Lead under an EA."""
    settled = data.get("settled") or {}
    return any(is_coordinator(data, above) or settled.get(above, {}).get("coordinator_successor")
               for above in chain_tokens(data, token, entry)[1:])
