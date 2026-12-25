"""Pure routing decisions and closed worker counts for ledger attempt receipts."""
import re
from datetime import datetime

from .codex_catalog import catalog_path, newest_astra

GPT_KINDS = ('qa', 'lookup', 'summary')
REVIEW_KINDS = ('review', 'validate')
KINDS = ('build', *GPT_KINDS, 'design', *REVIEW_KINDS, 'other')
TIER_ALIASES = {
    'small': ('haiku', 'luna'),
    'mid': ('sonnet', 'sol', 'terra'),
    'judgment': ('opus', 'fable', 'astra'),
}
CREDITS_INSTANCE, CREDITS_PLAN = 'claudeCredits', 'claude-credits'
# Further T3 instances of one vendor: their own quota, but the same builder for review independence (#2237).
EXTRA_INSTANCES = {'claudelead': 'claude', CREDITS_INSTANCE.lower(): 'claude'}
PROVIDER_ALIASES = {'claudeagent': 'claude', 'anthropic': 'claude', 'openai': 'codex', CREDITS_PLAN: 'claude',
                    **EXTRA_INSTANCES}

# verified against T3 orchestrator_capabilities 2026-11-25; Astra follows the newest catalog entry
PROVIDER_INSTANCES = {'codex': 'codex', 'claude': 'claudeAgent'}
MODELS = {
    'codex': {'small': 'gpt-6-luna', 'mid': 'gpt-6.2-sol', 'judgment': newest_astra(catalog_path())},
    'claude': {'small': 'claude-haiku-5-5', 'mid': 'claude-sonnet-5-5', 'judgment': 'claude-opus-5-5'},
}
CLAUDE_ROUTINE_MODELS = {MODELS['claude']['small'], MODELS['claude']['mid']}  # #1176
CLAUDE_BUILD_MODELS = {'haiku', 'sonnet', *CLAUDE_ROUTINE_MODELS}
CLAUDE_OPUS_MODEL = MODELS['claude']['judgment']
CLAUDE_OPUS_MODELS = {'opus', CLAUDE_OPUS_MODEL}
HARD_SLICE = re.compile(r'^Hard slice: (?:repeated-failure|cross-boundary):[ \t]*\S[^\r\n]*', re.MULTILINE)
INDEPENDENT_REVIEW = re.compile(r'^Independent review:[ \t]*\S[^\r\n]*', re.MULTILINE)
OPUS_BUILD_EVIDENCE = ("For an Opus implementation, add two lines to the brief. Start the rationale with "
                       "'Hard slice: repeated-failure:' or 'Hard slice: cross-boundary:'. "
                       "Name the review plan on an 'Independent review:' line.")
FABLE_MODEL = 'claude-fable-5-2'
RESERVE_JUDGMENT_KINDS = ('design', *REVIEW_KINDS)
SOL_DESIGN_DENIAL = 'Sol is unavailable for visual work. Select a design model in shared/model-routing.md.'
# #2237: a provider without CLAUDE_CODE_ENTRYPOINT or CLAUDE_AGENT_SDK_CLIENT_APP returns the same text.
CREDIT_ERROR = re.compile(r'credit balance is too low', re.IGNORECASE)
CREDIT_NOTE = ('Credit balance is too low. First check that the claudeCredits provider sets '
               'CLAUDE_CODE_ENTRYPOINT=sdk-ts and CLAUDE_AGENT_SDK_CLIENT_APP=t3-code. The plan is tried again '
               'after one day. To reopen it sooner, run `flowstate.py plan-set claude-credits ok`.')
LIMIT_ERROR = re.compile(
    r'usage[ _-]?limit|rate[ _-]?limit|quota|too many requests|hit your limit|limit reached'
    # #1036: "429 tokens" is a count, at any spacing; JSON '"status": 429' is a status (#1038).
    r'|\b(?:http|status|error|code)["\']?[ :=]*429\b(?! +tokens?\b)', re.IGNORECASE,
)
# #1012: bad request / unsupported model or param from Codex. Spellings: "HTTP 400", "Error code: 400",
# JSON '"status":400', "status_code=400", "400 Bad Request". "400 tokens" is a count, not a status.
# Only Codex switches on it (see switch_cause).
BAD_REQUEST_ERROR = re.compile(
    r'(?:\b|_)(?:http|status|error|code)["\']?[ :=]*400\b(?! tokens?\b)|\b400 bad request\b', re.IGNORECASE,
)
DEFAULT_HOURS = 24  # #744: one day of worker history by default
SECONDS_PER_HOUR = 3600  # 60 minutes of 60 seconds


def tier_of(model):
    model = (model or '').lower()
    return next((tier for tier, aliases in TIER_ALIASES.items() if any(alias in model for alias in aliases)), None)


def is_credit_error(provider, text, credit_plan):
    """The low-credit text means this only for the configured claude-credits plan: its settings, or None."""
    listed = credit_plan and instance_of(provider) in credit_plan['instances']
    return bool(listed and CREDIT_ERROR.search(text or ''))


def is_limit_error(text, provider=None, credit_plan=None):
    return bool(LIMIT_ERROR.search(text or '')) or is_credit_error(provider, text, credit_plan)


def normalize_provider(provider):
    provider = (provider or '').lower()
    return PROVIDER_ALIASES.get(provider, provider)


def instance_of(provider):
    """The T3 instance a receipt's provider name dispatches to; an extra instance keeps its own name."""
    if (provider or '').lower() == CREDITS_PLAN:
        return CREDITS_INSTANCE
    if (provider or '').lower() in EXTRA_INSTANCES:
        return provider
    return PROVIDER_INSTANCES.get(normalize_provider(provider), provider)


def hard_slice_evidence(brief):
    """Extract the rationale and review plan for an Opus build."""
    if not isinstance(brief, str):
        return None
    reason = HARD_SLICE.search(brief)
    review = INDEPENDENT_REVIEW.search(brief)
    return f'{reason[0].rstrip()}\n{review[0].rstrip()}' if reason and review else None


def allowed_claude_build(model, evidence):
    model = (model or '').lower()
    if model in CLAUDE_OPUS_MODELS:
        return hard_slice_evidence(evidence) is not None
    return model in CLAUDE_BUILD_MODELS


def fallback_target(provider, model):
    provider = normalize_provider(provider)
    tier = tier_of(model)
    if provider not in MODELS or tier is None:
        return None
    target = 'codex' if provider == 'claude' else 'claude'
    return dict(provider=target, providerInstanceId=PROVIDER_INSTANCES[target], model=MODELS[target][tier])


def reserve_model_allowed(provider, model, kind):
    if provider != 'codex':
        return False
    if kind == 'build' and model in (MODELS['codex']['small'], MODELS['codex']['judgment']):
        return True  # Luna needs a small-build line; the newest Astra builds looks (#1561)
    if default := reserve_default_model(kind):
        return model == default
    return model in MODELS['codex'].values()


def reserve_default_model(kind):
    if kind in GPT_KINDS:
        return MODELS['codex']['small']
    if kind == 'build':
        return MODELS['codex']['mid']
    if kind in RESERVE_JUDGMENT_KINDS:
        return MODELS['codex']['judgment']
    return None


def design_model_problem(kind, model):
    if kind == 'design' and (model or '').lower() in ('sol', MODELS['codex']['mid']):
        return SOL_DESIGN_DENIAL
    return ''


def logical_stage(row):
    return row['task'], row['stage'], row['expected']['repo'], row['expected']['scope']


def switch_cause(provider, error, credit_plan=None):
    if is_limit_error(error, provider, credit_plan):
        return 'limit'
    if normalize_provider(provider) == 'codex' and BAD_REQUEST_ERROR.search(error or ''):
        return 'http-400'
    return None


def decide(rows, attempt_id, error, builder_provider=None, *, reserve=False):
    if attempt_id not in rows:
        return dict(action='unknown')
    row = rows[attempt_id]
    cause = switch_cause(row['provider'], error)
    if cause is None:
        return dict(action='not-limit')
    slot = logical_stage(row)
    if any('switched_to' in prior and logical_stage(prior) == slot for prior in rows.values()):
        return dict(action='already-switched')
    target = fallback_target(row['provider'], row['model'])
    if target is None:
        return dict(action='no-target')
    roles = (row['stage'], row.get('kind'))
    builder = normalize_provider(builder_provider)
    same_family = target['provider'] == builder
    if reserve and target['provider'] != 'codex':
        return dict(action='no-target')
    if reserve:
        target['model'] = reserve_default_model(row.get('kind') or row['stage']) or target['model']
    elif target['provider'] == 'codex' and 'design' in roles:
        target['model'] = MODELS['codex']['judgment']
    if not reserve and 'review' in roles and (builder not in MODELS or same_family):
        return dict(action='no-target')
    return dict(action='switch', cause=cause, **target, from_provider=row['provider'], from_model=row['model'],
                same_family_review=same_family and any(role in REVIEW_KINDS for role in roles))


def split(rows, since_epoch):
    counts = {}
    for attempt, row in rows.items():
        closed = row.get('closed')
        if row['outcome'] == 'open' or not closed or datetime.fromisoformat(closed).timestamp() < since_epoch:
            continue
        scope = row['expected']['scope']
        totals = counts.setdefault(scope, dict(claude=0, codex=0, other=0, flagged=[]))
        provider = normalize_provider(row['provider'])
        totals[provider if provider in MODELS else 'other'] += 1
        kind, model = row.get('kind'), row['model']
        if provider != 'claude':
            continue
        if row.get('owner_named'):
            continue
        unexpected_build = kind == 'build' and not allowed_claude_build(model, row.get('hard_slice'))
        judgment_on_gpt_work = kind in GPT_KINDS and tier_of(model) == 'judgment'
        if unexpected_build or judgment_on_gpt_work:
            totals['flagged'].append(dict(attempt=attempt, stage=row['stage'], kind=kind, model=model))
    return counts
