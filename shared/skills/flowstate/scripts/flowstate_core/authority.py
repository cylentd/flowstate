"""Who may run a privileged ledger command: one check for every host.

Codex sessions run no Claude hooks, so the CLI itself decides. Each privileged command calls one of
the `authorize_*` or `require_*` functions below on the locked ledger.

The caller is read from T3CODE_THREAD_ID. With no thread id the caller is `local`: the user's own
terminal, the Flowstate page server or a plain Claude Code session. This stops mistakes and
mislabelled roles. A process that forges its environment or writes the ledger file is outside it.
"""
import os
from dataclasses import dataclass

from .conductor_registry import (
    EA, LEAD, ORCHESTRATOR, ROOT_MARK, WORKER, WORKER_PREFIX, Fail, bound_coordinator, is_coordinator, is_stale,
    live_scope, session_tokens)
from .constants import EXIT_UNAUTHORIZED

LOCAL, RETIRED, UNREGISTERED = "local", "retired", "unregistered"

OPERATIONAL, EA_STEERABLE, OWNER_HARD_GATE = "operational", "ea-steerable", "owner-hard-gate"
DECISION_KINDS = {
    "engineering": OPERATIONAL, "test-disclosure": OPERATIONAL, "bounded-fix": OPERATIONAL,
    "priority": EA_STEERABLE, "capacity": EA_STEERABLE, "operational-hold": EA_STEERABLE, "scope-ux": EA_STEERABLE,
    "prod-release": OWNER_HARD_GATE, "look-direction": OWNER_HARD_GATE, "destructive-action": OWNER_HARD_GATE,
    "external-message": OWNER_HARD_GATE, "limit-change": OWNER_HARD_GATE, "spend-increase": OWNER_HARD_GATE,
    "routing-mode": OWNER_HARD_GATE,
}
OWNER_CHANNELS = ("terminal", "discord", "page")  # The user typed it there, so no agent thread may claim it.
RELAY_FIX = "record the user's exact words with `relay-owner {id} --quote ... --message ... --verdict ...`"


@dataclass(frozen=True)
class Caller:
    role: str
    token: str = ""
    entry: dict | None = None

    @property
    def stale(self):
        return self.entry is not None and is_stale(self.entry.get("seen"))


def refuse(message):
    raise Fail(message, EXIT_UNAUTHORIZED)


def identify(data, env=None):
    """The calling thread's current role. A retired or worker thread never keeps an earlier role."""
    thread = (os.environ if env is None else env).get("T3CODE_THREAD_ID", "").strip()
    if not thread:
        return Caller(LOCAL)
    token = f"t3:{thread}"
    if thread.startswith(WORKER_PREFIX):
        return Caller(WORKER, token)
    settled = token in (data.get("settled") or {})
    if (entry := (data.get("executives") or {}).get(token)) and not settled:
        return Caller(EA, token, entry)
    if is_coordinator(data, token) and not settled:
        return Caller(ORCHESTRATOR, token, data["coordinators"][token])
    if scope := live_scope(data, token):
        return Caller(LEAD, token, data["conductors"][scope])
    return Caller(RETIRED if settled else UNREGISTERED, token)


def require_role(caller, roles, action):
    """The caller must hold one of these roles, live."""
    if caller.role not in roles:
        refuse(f"{caller.token or 'this session'} ({caller.role}) may not {action}; allowed: {', '.join(roles)}")
    if caller.stale:
        refuse(f"{caller.token} ({caller.role}) is a stale registration; register again before you {action}")


def ea_manages(data, token, scope):
    """True when the scope's Orchestrator, live or stale, reports to this EA."""
    manager = bound_coordinator(data, scope, allow_unbound=False)
    return bool(manager) and data["coordinators"][manager].get("reports_to") == token


def orchestrator_owns(data, token, scope):
    """True when the scope reports to this Orchestrator, or nobody is bound to it and both name the
    same project. Two registrations from before projects both name none, which keeps the older rule."""
    if manager := bound_coordinator(data, scope, allow_unbound=False):
        return manager == token
    entry = data["conductors"].get(scope) or {}
    return entry.get("project_binding") == data["coordinators"][token].get("project_binding")


def require_manager(data, caller, scope, action, roles=(LOCAL, ORCHESTRATOR, EA)):
    """The user's own session, the scope's Orchestrator, or the EA that Orchestrator reports to."""
    require_role(caller, roles, action)
    if caller.role == ORCHESTRATOR and not orchestrator_owns(data, caller.token, scope):
        refuse(f"{caller.token} may not {action}: {scope} reports to another Orchestrator or project")
    if caller.role == EA and not ea_manages(data, caller.token, scope):
        refuse(f"{caller.token} may not {action}: no Orchestrator that reports to it is bound to {scope}")


def owner_words(caller, quote, message, action):
    """The record of a decision only the user makes: {} from the user's own session, else their words.
    Under an EA the user talks to the EA, so its Orchestrators have no words to pass on."""
    if caller.role == LOCAL:
        return {}
    if caller.role == ORCHESTRATOR and caller.entry.get("reports_to"):
        refuse(f"{caller.token} may not {action}: the user answers in the Executive Assistant thread")
    if not (quote or "").strip() or not (message or "").strip():
        refuse(f"only the user may {action}; pass their exact words and the host id of the message holding them")
    return {"quote": quote, "message": message}


def decision_class(item):
    return DECISION_KINDS.get((item.get("decision") or {}).get("kind"))


def owns_as_user_lead(data, caller, scope):
    """A Lead the user started directly is also its own scope's Orchestrator."""
    return (caller.role == LEAD and caller.entry.get("root") == ROOT_MARK
            and caller.token in session_tokens(data["conductors"].get(scope)))


def authorize_answer(data, item, scope, via, caller):
    """Check that this caller may record an answer under this `--via` label."""
    action = f"answer #{item['id']} --via {via}"
    hard, fix = decision_class(item) == OWNER_HARD_GATE, RELAY_FIX.format(id=item["id"])
    if hard and via not in OWNER_CHANNELS:
        refuse(f"#{item['id']} is an owner-hard-gate ({item['decision']['kind']}): only the user answers it; {fix}")
    if via in OWNER_CHANNELS:
        if caller.role != LOCAL:
            refuse(f"{caller.token} ({caller.role}) may not {action}: that label means the user typed it there; {fix}")
    elif via == EA:
        require_manager(data, caller, scope, action, (EA,))
        if decision_class(item) != EA_STEERABLE:
            refuse(f"#{item['id']} is not marked ea-steerable, so the Executive Assistant may not decide it; {fix}")
    elif not owns_as_user_lead(data, caller, scope):
        require_manager(data, caller, scope, action, (LOCAL, ORCHESTRATOR))


def authorize_ask(data, item, scope, caller):
    """Only the item's own Lead or its managers may replace a decision already recorded on it."""
    owner = caller.role == LEAD and caller.token in session_tokens(data["conductors"].get(scope))
    if item.get("decision") and not owner:
        require_manager(data, caller, scope, f"change the decision on #{item['id']}")


def bind_message(data, message, item, decision, hard):
    """One message from the user settles one hard gate: the same item, kind and commit every time."""
    use = {"item": item["id"], "kind": decision.get("kind"), "candidate": decision.get("candidate"), "hard": hard}
    uses = data.setdefault("owner_messages", {}).setdefault(message.strip(), [])
    other = next((old for old in uses if old != use and (hard or old["hard"])), None)
    if other:
        refuse(f"message {message.strip()} already answered #{other['item']} ({other['kind'] or 'unclassified'}, "
               f"{other['candidate'] or 'no commit'}); ask the user again for #{item['id']}")
    if use not in uses:
        uses.append(use)


def authorize_launch(caller, by_token):
    """A T3 caller launches Leads only as itself, while live. launch() checks the rest."""
    if caller.role == LOCAL:
        return
    require_role(caller, (ORCHESTRATOR,), "launch a Lead")
    if caller.token != by_token:
        refuse(f"{caller.token} may not launch a Lead as {by_token}")


def audit(data, caller, action, item_id, text, stamp):
    """One line per EA decision, read back to the user in its next brief."""
    if caller.role == EA:
        data.setdefault("ea_audit", []).append(
            {"at": stamp, "by": caller.token, "action": action, "item": item_id, "text": " ".join(text.split())})
