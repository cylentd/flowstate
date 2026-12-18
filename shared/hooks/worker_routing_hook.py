"""Map the installed dispatch hooks to the per-user Flowstate worker policy."""
import sys
from pathlib import Path

SKILLS = str(Path(__file__).resolve().parents[1] / 'skills')
if SKILLS not in sys.path:
    sys.path.insert(0, SKILLS)

from flowstate.scripts.flowstate_core import fable_grant, ledger_io, worker_routing  # noqa: E402
from flowstate.scripts.flowstate_core.constants import TASTE_REVIEWER  # noqa: E402
from flowstate.scripts.flowstate_core.model_fallback import (  # noqa: E402
    CLAUDE_OPUS_MODEL, CLAUDE_OPUS_MODELS, PROVIDER_INSTANCES,
)
from flowstate.scripts.flowstate_core.store import store_dir  # noqa: E402

RESERVE_RULE = 'worker_routing_mode'
RESERVE_CLAUDE = ('reserve: native Claude workers are available only for an authorized Fable design, '
                  'the art-director with a recorded attempt or the taste-reviewer.')
ART_DIRECTOR = 'art-director'
OPUS_AGENT_MODELS = {'', *CLAUDE_OPUS_MODELS}  # empty: the agent's frontmatter says opus
LEDGER_UNAVAILABLE = 'reserve: the worker attempt ledger is unavailable. Queue the stage.'


def mode_problem():
    """None means normal. Empty string means reserve. Other text is a denial."""
    try:
        if worker_routing.active_mode() == worker_routing.NORMAL:
            return None
    except worker_routing.Fail:
        return worker_routing.UNAVAILABLE
    return ''


def uses_single_use_receipt(tool_input):
    return worker_routing.attempt_id(tool_input.get('task')) in (
        worker_routing.NEON_ATTEMPT, worker_routing.NEON_REVIEW_ATTEMPT)


def single_use_problem(claim, attempt, tool_input, nested, denial, unavailable):
    if nested:
        return denial
    try:
        claim(attempt, tool_input.get('target') or {}, role=tool_input.get('role'),
              isolation=tool_input.get('isolation', 'shared'), via='t3')
    except worker_routing.Fail as err:
        return str(err)
    except Exception:
        return unavailable
    return ''


def t3_problem(tool_input, load, *, nested=False):
    target = tool_input.get('target') or {}
    model = target.get('model')
    role = tool_input.get('role')
    if worker_routing.active_mode() == worker_routing.BUDGET:
        problem = worker_routing.budget_t3_problem(tool_input)
        return problem or t3_fable_problem(tool_input, nested=nested)
    if fable_grant.is_fable(model):
        if role != 'design':
            return worker_routing.CLAUDE_RESERVE
        return t3_fable_problem(tool_input, nested=nested)
    attempt = worker_routing.attempt_id(tool_input.get('task'))
    if attempt == worker_routing.NEON_REVIEW_ATTEMPT:
        return single_use_problem(worker_routing.claim_neon_review, attempt, tool_input, nested,
                                  worker_routing.NEON_REVIEW_DENIAL, worker_routing.NEON_REVIEW_UNAVAILABLE)
    instance = target.get('providerInstanceId')
    neon = worker_routing.NEON_FIELDS
    if attempt == worker_routing.NEON_ATTEMPT or instance == neon['provider'] or model == neon['model']:
        return single_use_problem(worker_routing.claim_neon, attempt, tool_input, nested,
                                  worker_routing.NEON_DENIAL, worker_routing.NEON_UNAVAILABLE)
    provider = next((provider for provider, name in PROVIDER_INSTANCES.items() if name == instance), '')
    if not provider or not model:
        return 'reserve: specify the configured Codex provider and model, or queue the stage.'
    if provider == 'claude' and (role != 'design' or model != CLAUDE_OPUS_MODEL):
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
                                           implementation=role == 'implementation')


def art_direction_problem(attempt):
    try:
        data = ledger_io.load(ledger_io.ledger_path(store_dir()))
    except Exception:
        # The outer hooks normally fail open. An unreadable receipt must deny dispatch.
        return LEDGER_UNAVAILABLE
    return worker_routing.dispatch_problem(data, attempt, 'claude', CLAUDE_OPUS_MODEL, design=True)


def native_problem(kind, model, prompt, *, routine_denial, raw_model):
    if worker_routing.active_mode() == worker_routing.BUDGET:
        return worker_routing.budget_native_problem(kind, model, routine_denial=routine_denial)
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
        worker_routing.claim_fable(worker_routing.attempt_id(prompt), via=via, provider=provider, model=model, role=role)
    except worker_routing.Fail as err:
        return str(err)
    except Exception:
        # The outer hooks normally fail open. An unconfirmed claim must deny dispatch.
        return worker_routing.CLAIM_UNAVAILABLE
    return ''
