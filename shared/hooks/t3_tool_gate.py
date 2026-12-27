"""T3 tool gate for PreToolUse on the t3-code MCP tools (plan 852, unit U4; rules d-T3 and f).

1. Workers may not delegate or launch threads. The Executive Assistant may only launch individual
   project Orchestrators, their successors, or its own successor from a matching ledger request.
2. Sends to known retired or stale registrations are denied with instructions for finding the
   current route. Unknown or live targets pass.

3. claude_routine_worker: implementation accepts Haiku or Sonnet, or Opus with a hard-slice
   rationale and independent review plan. Test, research and general
   accept those Claude models only with `Fallback:` (case-insensitive). Design routing separately
   refuses Sol. These rules take effect immediately after the nested-dispatch check.
4. Rule 3 and routing.json bind registered sessions. A thread the ledger proves unregistered may delegate to
   any named provider, model and role, except Fable, which keeps every rule (Owner, 2026-12-22). Without the
   house rules it may delegate to any model.

Rollout for rules 1 and 2 (Owner, 2026-11-29: warn 7 days): before ENFORCE_FROM a match is allowed with a warning,
from it the call is denied. `decide` takes the clock, so tests cover both sides. The date is a
constant here. The adapter reads T3_TOOL_GATE_TODAY to move the clock, for tests only.
Reserve dispatch denials apply even when the nested-dispatch rule would only warn.
Staleness is judged against `now` (default: the real UTC clock), so tests do not age.
Claude adapter: claude/hooks/t3-tool-gate.py.
"""
import os
import sys
from datetime import date, datetime, timezone
from functools import cache

import house_rules
from warn_log import append_event
from worker_role import is_native_subagent, may_not_delegate
from worker_routing_hook import (
    RESERVE_RULE, is_unregistered, mode_problem, owner_problem, t3_fable_problem, t3_plan_advice, t3_problem,
)

SKILLS_DIR = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "skills")
if SKILLS_DIR not in sys.path:
    sys.path.insert(0, SKILLS_DIR)
from flowstate.scripts.flowstate_core.aliases import canon  # noqa: E402
from flowstate.scripts.flowstate_core.fable_grant import is_fable  # noqa: E402
from flowstate.scripts.flowstate_core import owner_named, route_verification, worker_routing  # noqa: E402
from flowstate.scripts.flowstate_core.model_fallback import (  # noqa: E402
    CLAUDE_OPUS_MODEL, CLAUDE_ROUTINE_MODELS, OPUS_BUILD_EVIDENCE, allowed_claude_build, design_model_problem,
    normalize_provider,
)

# Owner 2026-11-29, warn 7 days: 2026-11-29 plus 7 days.
ENFORCE_FROM = date(2026, 12, 7)

DELEGATE_TOOLS = {"delegate_task", "t3_thread_launch", "create_threads"}
EA_RULE = "ea_orchestrator_launch"
SEND_TOOL = "t3_thread_send"
THREAD_PREFIX = "t3:"

ROUTED_TOOL = "delegate_task"
RULE_ROUTING = "claude_routine_worker"
DESIGN_RULE = "design_worker_model"
ADVICE_RULE = "plan_route_advice"  # only ever a warning
IMPLEMENTATION = "implementation"
ROUTINE_ROLES = {IMPLEMENTATION, "test", "research", "general"}
REVIEW_ROLES = {"review", "validate", "validation"}  # judge another vendor's work
CLAUDE_VENDOR = "claude"  # every Claude instance normalizes to this
CLAUDE_MODEL_PREFIX = "claude-"
FALLBACK_MARKER = "fallback:"  # compared against the lowercased task text
CLAUDE_ROUTINE = ("Role {role} uses Codex gpt-6.2-sol (test) or "
                  "gpt-6-luna (research/lookup) per shared/model-routing.md. If attempt-fallback "
                  "switched this stage to Claude, put `Fallback: <attempt id>` in the task text.")
BUILD_TIER = ("Implementation on Claude requires claude-haiku-5-5, claude-sonnet-5-5 or a qualifying Opus brief. "
              "Select a model using shared/model-routing.md.")
FALLBACK_TIER = ("Role {role} falls back to claude-haiku-5-5 or claude-sonnet-5-5 only, not "
                 "{model!r}: attempt-fallback maps Luna to Haiku and Sol to Sonnet.")

MODEL_UNNAMED = ("Set `target.providerInstanceId` and `target.model` on this delegate_task call. This session is not "
                 "registered with Flowstate, so it may use any provider and model except Fable, but it must name one.")
NESTED_DISPATCH = ("Workers never delegate or launch threads ({tool}); only the parent delegates. "
                   "Queue the out-of-scope work in your report.")
RUNNING_TASK = (" A running task started by the retired thread reports through `attempt-deliver` into the "
                "ledger; the live Lead reads it there, so no message to the retired thread is needed.")
RETIRED = ("Thread {token} was handed off ({scope}); its live thread is {live}. Send to {live} "
           "(check `flowstate.py lead-for --repo {scope}` right before a send)." + RUNNING_TASK)
RETIRED_NO_LIVE = ("Thread {token} was retired and {scope} has no live registration. "
                   "Run `flowstate.py lead-for --repo {scope}`.")
STALE = ("Thread {token} is a stale registration ({scope}, last seen {seen}). Run "
         "`flowstate.py lead-for --repo {scope}` for the live Lead before sending.")
STALE_COORDINATOR = ("Thread {token} is a stale registration (orchestrator, last seen {seen}). Run "
                     "`flowstate.py orchestrator-for --repo <your key>` before sending.")
STALE_EA = ("Thread {token} is a stale registration (Executive Assistant, last seen {seen}). Run "
            "`flowstate.py portfolio` for the current Executive Assistant; leave pending events in the inbox.")
RETIRED_PORTFOLIO = ("Thread {token} was retired. Its recorded successor is {successor}. "
                     "Verify the current recipient with `flowstate.py portfolio` before sending.")
EA_LAUNCH_ONLY = ("The Executive Assistant may only launch one idle project Orchestrator or EA successor using "
                  "a matching launch-orchestrator, launch-ea or rotation request, on the user's direct launch turn "
                  "or for a standing rotation.")
EA_REQUEST_PREFIX = "ea-launch-"  # the request id prefix `launch-ea prepare` writes
EA_LEDGER_UNREAD = ("A mapped project's ledger cannot be checked, so the EA successor launch is refused. "
                    "Run `flowstate.py portfolio` to find the unreadable or mismatched store.")
WARNING = "Warning, denied from {date}: {msg}"


def _registry():
    """The flowstate registry functions."""
    from flowstate.scripts.flowstate_core import conductor_registry
    return conductor_registry


def _tool(payload: dict) -> str:
    return str(payload.get("tool_name") or "").rsplit("__", 1)[-1]


def _is_registered(data: dict, token: str) -> bool:
    reg = _registry()
    return bool(reg.live_scope(data, token) or reg.is_coordinator(data, token)
                or token in (data.get("executives") or {}))


def is_nested(payload: dict, thread: str, data_fn, read_first) -> bool:
    """Use direct host worker markers first. Fall back to the brief for unregistered threads."""
    if is_native_subagent(payload) or thread.startswith(_registry().WORKER_PREFIX):
        return True
    if thread:
        try:
            if _is_registered(data_fn(), THREAD_PREFIX + thread):
                return False
        except Exception:
            pass  # no readable ledger: fall back to the brief prefix
    return may_not_delegate(payload, read_first)


def _portfolio_ledgers(current):
    """(ledgers, complete): the current ledger plus distinct mapped portfolio ledgers.

    `complete` is False when any mapped ledger could not be checked."""
    ledgers, complete = [current], True
    try:
        from flowstate.scripts.flowstate_core import ledger_io, portfolio
        from flowstate.scripts.flowstate_core.store import store_dir

        seen = set()
        try:
            seen.add(os.path.normcase(str(store_dir().resolve())))
        except Exception:
            pass  # swallow-ok: no store of its own, so no mapped ledger is skipped as a duplicate
        for project in portfolio.read():
            if not os.path.isdir(project["root"]):  # A removed folder holds no ledger.
                continue
            try:
                folder = portfolio.ledger_store(project).resolve()
                key = os.path.normcase(str(folder))
                if key in seen:
                    continue
                seen.add(key)
                path = ledger_io.ledger_path(folder)
                if path.exists():
                    ledgers.append(ledger_io.load(path))
            except Exception:
                complete = False  # swallow-ok: reported to the caller, which denies an EA successor
    except Exception:
        complete = False  # swallow-ok: reported to the caller, which denies an EA successor
    return ledgers, complete


def _targets_ea_launch(ledgers, info):
    request = info.get("clientRequestId") if isinstance(info, dict) else None
    if not request:
        return False
    if str(request).startswith(EA_REQUEST_PREFIX):
        return True
    return any(row.get("launch_request_id") == request
               for ledger in ledgers for row in (ledger.get("ea_launches") or {}).values())


def _ea_launch_matches(data, ledgers, token, info):
    from flowstate.scripts.flowstate_core.portfolio import find

    if not isinstance(info, dict):
        return False
    request = info.get("clientRequestId")
    if not request or info.get("message") or info.get("attachments") or info.get("delegatedFrom"):
        return False
    host = info.get("environmentId"), info.get("projectId")
    for row in (data.get("orchestrator_launches") or {}).values():
        if row.get("launch_request_id") == request and row.get("by") == token and row.get("authorized_by"):
            return row.get("status") == "prepared" and host == (row["environment_id"], row["project_id"])
    for row in (data.get("coordinator_rotations") or {}).values():
        if row.get("launch_request_id") != request or row.get("status") != "prepared":
            continue
        old = (data.get("coordinators") or {}).get(row.get("old")) or {}
        if old.get("reports_to") == token:
            project = find(row["project"])
            return host == (project["environmentId"], project["projectId"])
    open_rows = {
        (row.get("id"), row.get("launch_request_id")): row
        for ledger in ledgers for row in (ledger.get("ea_launches") or {}).values()
        if row.get("status") == "prepared" and row.get("predecessor") == token
    }
    if len(open_rows) != 1:
        return False
    row = next(iter(open_rows.values()))
    return (row.get("launch_request_id") == request and bool(str(row.get("authorized_by") or "").strip())
            and host == (row["environment_id"], row["project_id"]))


def _ea_dispatch_problem(data_fn, token, tool, info, now):
    try:
        data = data_fn()
        ledgers, complete = _portfolio_ledgers(data)
        entries = [e for ledger in ledgers if (e := (ledger.get("executives") or {}).get(token))]
        retired = [r for ledger in ledgers if (r := (ledger.get("settled") or {}).get(token))]
        is_ea = bool(entries) or any(r.get("role") == _registry().EA or r.get("ea_successor") for r in retired)
        ea_launch = tool == "t3_thread_launch" and _targets_ea_launch(ledgers, info)
        if not is_ea and not ea_launch:
            return ""
    except Exception:
        # An unreadable record leaves the caller's role unknown, so the routing policy still applies. An EA
        # successor launch is the exception: its prepared row cannot be checked without the record.
        request = str((info or {}).get("clientRequestId") or "")
        unchecked = tool == "t3_thread_launch" and request.startswith(EA_REQUEST_PREFIX)
        return EA_LEDGER_UNREAD if unchecked else ""
    if (tool != "t3_thread_launch" or not entries or retired
            or any(_registry().is_stale(e.get("seen"), now) for e in entries)):
        return EA_LAUNCH_ONLY
    if not complete and str((info or {}).get("clientRequestId") or "").startswith(EA_REQUEST_PREFIX):
        return EA_LEDGER_UNREAD
    try:
        return "" if _ea_launch_matches(data, ledgers, token, info) else EA_LAUNCH_ONLY
    except (OSError, ValueError, KeyError, _registry().Fail):
        return EA_LAUNCH_ONLY


def _send_problem(data: dict, thread_id: str, now: datetime) -> str:
    """The denial text for a send to this thread, or '' when it is live, unknown or unverifiable."""
    reg = _registry()
    token = THREAD_PREFIX + str(thread_id)
    scope = reg.live_scope(data, token)
    settled = (data.get("settled") or {}).get(token)
    if settled and not scope:
        successor = settled.get("ea_successor") or settled.get("coordinator_successor")
        if successor:
            return RETIRED_PORTFOLIO.format(token=token, successor=successor)
        scope = settled.get("scope")
        if not scope:
            return (f"Thread {token} was retired. Verify the current recipient with "
                    "`flowstate.py portfolio` before sending.")
        scope = canon(data, scope)
        live = ((data.get("conductors") or {}).get(scope) or {}).get("session")
        if live:
            return RETIRED.format(token=token, scope=scope, live=live)
        return RETIRED_NO_LIVE.format(token=token, scope=scope)
    ea = (data.get("executives") or {}).get(token)
    entry = data["conductors"][scope] if scope else ea or (data.get("coordinators") or {}).get(token)
    if entry and reg.is_stale(entry.get("seen"), now):
        text = STALE if scope else STALE_EA if ea else STALE_COORDINATOR
        return text.format(token=token, scope=scope, seen=entry.get("seen"))
    return ""


def _named(tool_input: dict) -> bool:
    """The task says the Owner named this target's model."""
    return bool(owner_named.for_target(tool_input.get("task"), tool_input.get("target")))


def _owner_problem(tool_input: dict, data_fn) -> str:
    """Why the task's `Owner named model:` line cannot be honored, or ''."""
    target = tool_input.get("target") if isinstance(tool_input, dict) else None
    if not isinstance(target, dict):
        return ""
    review = str(tool_input.get("role") or "").lower() in REVIEW_ROLES
    return owner_problem(tool_input.get("task"), target.get("providerInstanceId"), target.get("model"), data_fn,
                         review=review)


def _routing_problem(tool_input: dict) -> str:
    """The denial text for a routine worker role sent to a Claude target, or ''."""
    role = str(tool_input.get("role") or "").lower()
    target = tool_input.get("target") or {}
    claude = (normalize_provider(target.get("providerInstanceId")) == CLAUDE_VENDOR
              or str(target.get("model") or "").startswith(CLAUDE_MODEL_PREFIX))
    if role not in ROUTINE_ROLES or not claude:
        return ""
    model = str(target.get("model") or "")
    if role == IMPLEMENTATION:
        if model == CLAUDE_OPUS_MODEL:
            return "" if allowed_claude_build(model, tool_input.get("task")) else f"{BUILD_TIER} {OPUS_BUILD_EVIDENCE}"
        return "" if model in CLAUDE_ROUTINE_MODELS else BUILD_TIER
    if FALLBACK_MARKER not in str(tool_input.get("task") or "").lower():
        return CLAUDE_ROUTINE.format(role=role)
    return "" if model in CLAUDE_ROUTINE_MODELS else FALLBACK_TIER.format(role=role, model=model)


def check(payload: dict, thread: str, data_fn, read_first, now: datetime, today: date) -> tuple[str, str]:
    """(rule, deny text) for this tool call, or ('', '') when no rule applies."""
    tool = _tool(payload)
    if tool in DELEGATE_TOOLS:
        nested = is_nested(payload, thread, data_fn, read_first)
        if nested and today >= ENFORCE_FROM:
            return "nested_dispatch", NESTED_DISPATCH.format(tool=tool)
        tool_input = payload.get("tool_input") or {}
        if not nested and thread:
            if problem := _ea_dispatch_problem(data_fn, THREAD_PREFIX + thread, tool, tool_input, now):
                return EA_RULE, problem
        if tool == ROUTED_TOOL:
            target = tool_input.get("target") if isinstance(tool_input, dict) else None
            model = target.get("model") if isinstance(target, dict) else None
            chosen = house_rules.on()
            free = not (chosen and is_fable(model)) and is_unregistered(payload, thread, data_fn, read_first,
                                                                        house_rules=chosen)
            if free and (not chosen or isinstance(model, str) and model.strip()):
                return "", ""
            if not free:
                try:
                    active = worker_routing.active_mode()
                except worker_routing.Fail:
                    return RESERVE_RULE, worker_routing.UNAVAILABLE
                if problem := _owner_problem(tool_input, data_fn):
                    return RESERVE_RULE, problem
                registered = bool(thread and worker_routing.attempt_id(tool_input.get('task'))
                                  and _is_registered(data_fn(), THREAD_PREFIX + thread))
                if problem := route_verification.dispatch_problem(tool_input, data_fn, active, registered=registered):
                    return RESERVE_RULE, problem
            missing = (not free and thread and tool_input and
                       not worker_routing.attempt_id(tool_input.get('task')))
            mode = mode_problem()
            if mode is not None:
                problem = MODEL_UNNAMED if free else mode or t3_problem(tool_input, data_fn, nested=bool(nested))
                if problem:
                    return RESERVE_RULE, problem
            else:
                if not _named(tool_input):
                    target = tool_input.get("target") or {}
                    if problem := design_model_problem(tool_input.get("role"), target.get("model")):
                        return DESIGN_RULE, problem
                    if not nested and (problem := _routing_problem(tool_input)):
                        return RULE_ROUTING, problem
                if problem := t3_fable_problem(tool_input, nested=bool(nested)):
                    return RESERVE_RULE, problem
            if missing and _is_registered(data_fn(), THREAD_PREFIX + thread):
                return RESERVE_RULE, str(route_verification.refusal(
                    'receipt-unavailable', 'registered workers need a Worker attempt and check-in'))
            if mode is not None and not nested and not _named(tool_input) and (note := t3_plan_advice(tool_input)):
                return ADVICE_RULE, note
        if nested:
            return "nested_dispatch", NESTED_DISPATCH.format(tool=tool)
        return "", ""
    if tool == SEND_TOOL:
        target = (payload.get("tool_input") or {}).get("threadId")
        return "inactive_thread_send", (_send_problem(data_fn(), target, now) if target else "")
    return "", ""


def decide(payload: dict, thread: str, data_fn, read_first, today: date | None = None,
           now: datetime | None = None) -> tuple[str, str]:
    """(kind, text), kind allow/warn/deny. data_fn loads the ledger; read_first reads the first user
    message. Errors deny worker dispatch."""
    today = today or date.today()
    now = now or datetime.now(timezone.utc)
    try:
        thread = thread.strip()
        rule, text = check(payload, thread, cache(data_fn), read_first, now, today)
    except Exception:
        tool_input = payload.get("tool_input")
        target = tool_input.get("target") if isinstance(tool_input, dict) else None
        if _tool(payload) == ROUTED_TOOL:
            if isinstance(target, dict) and is_fable(target.get("model")):
                return "deny", "The Fable grant could not be verified. Queue the stage."
            return "deny", "routing: verification-unavailable — could not validate the dispatch request"
        return "allow", ""
    if not text:
        return "allow", ""
    tool = _tool(payload)
    tool_input = payload.get("tool_input") or {}
    if rule == "inactive_thread_send":
        target = str(tool_input["threadId"])
    elif rule in (RULE_ROUTING, RESERVE_RULE, DESIGN_RULE):
        target = str(tool_input.get("role")) if isinstance(tool_input, dict) else ""
    else:
        target = tool
    if rule == ADVICE_RULE:
        append_event("t3_tool_gate", "warn", rule, thread or payload.get("session_id"), str(tool_input.get("role")))
        return "warn", text
    blocked = today >= ENFORCE_FROM or rule in (RULE_ROUTING, RESERVE_RULE, DESIGN_RULE, EA_RULE)
    append_event("t3_tool_gate", "block" if blocked else "warn", rule,
                 thread or payload.get("session_id"), target)
    if blocked:
        return "deny", text
    return "warn", WARNING.format(date=ENFORCE_FROM.isoformat(), msg=text)
