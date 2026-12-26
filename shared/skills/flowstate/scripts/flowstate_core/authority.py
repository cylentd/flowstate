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
    agent_led, lead_role_collision, live_scope, one_thread_token, session_tokens)
from .constants import EXIT_UNAUTHORIZED, STANDING_ROTATION
from .scope_keys import canon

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
    scope = canon(data, scope)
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


def leads(data, caller, scope):
    return caller.role == LEAD and caller.token in session_tokens(data["conductors"].get(scope))


def require_fresh_lead(data, caller, scope, action):
    """A thread may lead several scopes; the one it acts on must itself be live."""
    if is_stale(data["conductors"][scope].get("seen")):
        refuse(f"{caller.token}'s registration for {scope} is stale; register again before you {action}")


def owns_as_user_lead(data, caller, scope):
    """A Lead the user started directly is also its own scope's Orchestrator."""
    return leads(data, caller, scope) and data["conductors"][scope].get("root") == ROOT_MARK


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
    elif owns_as_user_lead(data, caller, scope):
        require_fresh_lead(data, caller, scope, action)
    else:
        require_manager(data, caller, scope, action, (LOCAL, ORCHESTRATOR))


def authorize_decision(data, item, scope, caller, action):
    """Only the scope's live Lead or its managers may record, replace or move a classified decision."""
    scope = canon(data, scope)
    if leads(data, caller, scope):
        require_fresh_lead(data, caller, scope, action)
    else:
        require_manager(data, caller, scope, f"{action} on #{item['id']}")


def require_scope_control(data, caller, scope, action):
    """The caller's own Lead registration must be fresh. Bound scopes also allow their managers."""
    scope = canon(data, scope)
    entry = data["conductors"].get(scope) or {}
    if leads(data, caller, scope):
        require_fresh_lead(data, caller, scope, action)
    elif entry.get("project_binding") or entry.get("coordinator") or scope in (data.get("coordinator_bindings") or {}):
        require_manager(data, caller, scope, action)
    elif entry and caller.role != LOCAL:
        refuse(f"{caller.token} may not {action}: only the registered Lead or the user controls {scope}")


def authorize_hello(data, scope, session, caller, root):
    """Who may register a scope's Lead. The user may open a fresh thread on a project scope whose Lead is
    gone, but an agent-launched Lead never becomes a root by renewing itself. A thread registers only
    itself: putting another thread in its place is a handoff, which records who it came from."""
    tokens = [part for part in session.split() if part.startswith("t3:")]
    if len(tokens) > 1:
        refuse("--session must hold exactly one t3:<thread id> token")
    if caller.role != LOCAL and tokens != [caller.token]:
        refuse(f"{caller.token} may not register {session} for {scope}; use handoff or launch")
    token = one_thread_token(tokens[0], "--session token") if tokens else None
    if role := lead_role_collision(data, token):
        refuse(f"{token} is already a registered {role}; use a separate Lead thread")
    launched = agent_led(data, token) if root and token else []
    if launched:
        refuse(f"{session} was launched as the Lead of {', '.join(launched)}; only a thread the user started is a root")
    entry = data["conductors"].get(scope) or {}
    if caller.role != LOCAL and token in (data.get("settled") or {}) and token not in session_tokens(entry):
        refuse(f"{token} is retired and may not register for {scope}")
    if leads(data, caller, scope) or (caller.role == UNREGISTERED and is_stale(entry.get("seen"))):
        return  # hello is how a stale Lead renews or a fresh thread takes over a stale registration
    require_scope_control(data, caller, scope, f"register a Lead for {scope}")


def _message_conflicts(old, purpose, hard):
    # Relay receipts identify items by "#<id>", including receipts already in the ledger.
    if purpose.startswith("#") and old["for"].startswith("#"):
        return old["for"] == purpose
    return hard or old["hard"]


def bind_message(data, message, purpose, hard, *, rotation=False, **details):
    """Allow one relay per item per message. Other uses stay exclusive if either use is a hard gate.

    The standing rotation authorization is reused at every rotation and authorizes nothing else."""
    if not message:
        return
    if message.strip() == STANDING_ROTATION:
        if rotation:
            return
        refuse(f"{STANDING_ROTATION} only rotates an Orchestrator or EA to a fresh thread; ask the user for {purpose}")
    uses = data.setdefault("owner_messages", {}).setdefault(message.strip(), [])
    if other := next((old for old in uses if _message_conflicts(old, purpose, hard)), None):
        refuse(f"message {message.strip()} was already used for {other['for']}; ask the user again for {purpose}")
    uses.append({"for": purpose, "hard": hard, **details})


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
