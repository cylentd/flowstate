"""Map the installed dispatch hooks to the per-user Flowstate worker policy."""
import os
import sys
from pathlib import Path

SKILLS = str(Path(__file__).resolve().parents[1] / 'skills')
if SKILLS not in sys.path:
    sys.path.insert(0, SKILLS)

from flowstate.scripts.flowstate_core import (  # noqa: E402
    fable_grant, ledger_io, owner_named, plan_routing, worker_routing,
)
from flowstate.scripts.flowstate_core.authority import UNREGISTERED, identify  # noqa: E402
from flowstate.scripts.flowstate_core.conductor_registry import never_registered  # noqa: E402
from flowstate.scripts.flowstate_core.constants import TASTE_REVIEWER  # noqa: E402
from flowstate.scripts.flowstate_core.model_fallback import (  # noqa: E402
    CLAUDE_OPUS_MODEL, CLAUDE_OPUS_MODELS, PROVIDER_INSTANCES,
)
from flowstate.scripts.flowstate_core.store import store_dir  # noqa: E402
from worker_role import may_not_delegate  # noqa: E402

RESERVE_RULE = 'worker_routing_mode'
RESERVE_CLAUDE = ('reserve: native Claude workers are available only for an authorized Fable design, '
                  'the art-director with a recorded attempt or the taste-reviewer.')
ART_DIRECTOR = 'art-director'
JUDGE_AGENTS = {'reviewer', 'test-validator', ART_DIRECTOR, TASTE_REVIEWER}
OPUS_AGENT_MODELS = {'', *CLAUDE_OPUS_MODELS}  # empty: the agent's frontmatter says opus
LEDGER_UNAVAILABLE = 'reserve: the worker attempt ledger is unavailable. Queue the stage.'


def is_unregistered(payload, thread, load, read_first, *, house_rules=True):
    """True only when the ledger proves this T3 thread never registered with Flowstate, so the worker routing
    policy does not apply (Owner, 2026-12-22). Workers, stale or retired registrations, Leads marked by
    CLAUDE_CONDUCTOR, a session with no thread id to look up and an unreadable ledger are all False.
    Without the house rules, a session with no thread id and a machine with no ledger yet are True."""
    try:
        if os.environ.get('CLAUDE_CONDUCTOR', '').strip() or may_not_delegate(payload, read_first):
            return False
        if not thread:
            return not house_rules
        data = load()
        caller = identify(data, {'T3CODE_THREAD_ID': thread})
        return caller.role == UNREGISTERED and never_registered(data, caller.token)
    except FileNotFoundError:
        return not house_rules
    except Exception:
        return False


def owner_problem(text, provider, model, load, *, review):
    """Why this dispatch's `Owner named model:` line cannot be honored, or ''. No marker reads no ledger."""
    match = owner_named.parse(text, provider, model)
    if not match:
        return ''
    try:
        rows = load().get('attempts') or {}
    except FileNotFoundError:
        rows = {}  # A new store has no receipts.
    except Exception:
        return LEDGER_UNAVAILABLE
    attempt = worker_routing.attempt_id(text)
    row = rows.get(attempt)
    if attempt and not row and not review:  # no task number to check; a review is refused below
        return f'routing: {owner_named.FIELD} — no attempt {attempt} in the ledger. Fix or remove that line.'
    builder = (row or {}).get('builder_attempt')
    problem = owner_named.refusal_for(match, rows, row, builder, provider, review=review)
    return f'routing: {owner_named.FIELD} — {problem}' if problem else ''


def load_ledger():
    return ledger_io.load(ledger_io.ledger_path(store_dir()))


def mode_problem():
    """None means normal without a stateless routing.json override. Empty string means active policy."""
    try:
        mode = worker_routing.active_mode()
        if mode == worker_routing.NORMAL and not worker_routing.has_stateless_policy(worker_routing.NORMAL):
            return None
    except worker_routing.Fail:
        return worker_routing.UNAVAILABLE
    return ''


def t3_problem(tool_input, load, *, nested=False):
    target = tool_input.get('target') or {}
    model = target.get('model')
    role = tool_input.get('role')
    mode = worker_routing.active_mode()
    if mode in (worker_routing.BUDGET, worker_routing.PLANS):
        problem = worker_routing.stateless_t3_problem(tool_input, mode=mode)
        return problem or t3_fable_problem(tool_input, nested=nested)
    named = bool(owner_named.for_target(tool_input.get('task'), target))
    if mode == worker_routing.NORMAL and worker_routing.has_stateless_policy(worker_routing.NORMAL):
        if problem := worker_routing.stateless_t3_problem(tool_input, mode=worker_routing.NORMAL):
            return problem
        return t3_fable_problem(tool_input, nested=nested)
    if fable_grant.is_fable(model):
        if role != 'design' and not named:
            return worker_routing.CLAUDE_RESERVE
        return t3_fable_problem(tool_input, nested=nested)
    attempt = worker_routing.attempt_id(tool_input.get('task'))
    instance = target.get('providerInstanceId')
    provider = next((provider for provider, name in PROVIDER_INSTANCES.items() if name == instance), '')
    if named and not provider:
        provider = instance
    if not provider or not model:
        return 'reserve: specify the configured Codex provider and model, or queue the stage.'
    if not named and provider == 'claude' and (role != 'design' or model != CLAUDE_OPUS_MODEL):
        return worker_routing.CLAUDE_RESERVE
    if role == 'review':
        options = target.get('options') or {}
        if isinstance(options, list):
            options = {option['id']: option['value'] for option in options}
        if options.get('reasoningEffort') != 'medium':
            return 'reserve: independent review and validation require Medium effort.'
    try:
        data = load()
    except (worker_routing.Fail, OSError, ValueError):
        return LEDGER_UNAVAILABLE
    return worker_routing.dispatch_problem(data, attempt, provider, model,
                                           design=role == 'design', review=role == 'review',
                                           implementation=role == 'implementation', named=named)


def plans_active():
    try:
        return worker_routing.active_mode() == worker_routing.PLANS
    except worker_routing.Fail:
        return False  # mode_problem reports the broken config


def t3_plan_advice(tool_input):
    """The better route for this job today, or '' when the choice is already one of the best."""
    target = tool_input.get('target') or {}
    if not plans_active() or fable_grant.is_fable(target.get('model')):
        return ''
    return worker_routing.plan_note(plan_routing.advice, tool_input.get('role'), target.get('providerInstanceId'),
                                    target.get('model'), request=tool_input)


def native_plan_problem(kind, *, named=False):
    """Native agents spend the Claude plan. When it is low, only agents that judge finished work, or a model the
    Owner named, may run."""
    role = 'review' if kind in JUDGE_AGENTS else 'build'
    return worker_routing.plan_problem(role, PROVIDER_INSTANCES['claude'], kind or 'agent', named=named)


def art_direction_problem(attempt):
    try:
        data = ledger_io.load(ledger_io.ledger_path(store_dir()))
    except Exception:
        return LEDGER_UNAVAILABLE
    return worker_routing.dispatch_problem(data, attempt, 'claude', CLAUDE_OPUS_MODEL, design=True)


def native_problem(kind, model, prompt, *, routine_denial, raw_model):
    mode = worker_routing.active_mode()
    if mode == worker_routing.BUDGET:
        return worker_routing.budget_native_problem(kind, model, routine_denial=routine_denial)
    if mode == worker_routing.NORMAL and worker_routing.has_stateless_policy(worker_routing.NORMAL):
        return worker_routing.stateless_native_problem(kind, model, mode=worker_routing.NORMAL,
                                                       routine_denial=routine_denial)
    if model in OPUS_AGENT_MODELS:
        if kind == TASTE_REVIEWER:
            return routine_denial
        if kind == ART_DIRECTOR:
            return routine_denial or art_direction_problem(worker_routing.attempt_id(prompt))
    if kind != 'designer' or not fable_grant.is_fable(raw_model):
        return RESERVE_CLAUDE
    return routine_denial or native_fable_problem(raw_model, prompt)


def native_fable_problem(model, prompt):
    if not fable_grant.is_fable(model):
        return ''
    return fable_problem(prompt, fable_grant.NATIVE_TARGETS.get(model), via='native')


def t3_fable_problem(tool_input, *, nested):
    target = tool_input.get('target') or {}
    if not fable_grant.is_fable(target.get('model')):
        return ''
    if nested:
        return 'Fable worker dispatch requires a parent thread.'
    return fable_problem(tool_input.get('task'), fable_grant.t3_target(target), via='t3',
                         role=tool_input.get('role'))


def fable_problem(prompt, target, *, via, role='design'):
    if not target:
        return fable_grant.TARGET_REQUIRED
    provider, model = target
    try:
        worker_routing.claim_fable(worker_routing.attempt_id(prompt), via=via, provider=provider, model=model, role=role,
                                   named=owner_named.line_for(prompt, provider, model))
    except worker_routing.Fail as err:
        return str(err)
    except Exception:
        return worker_routing.CLAIM_UNAVAILABLE
    return ''
