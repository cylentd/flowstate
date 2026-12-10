"""Pure routing decisions and closed worker counts for ledger attempt receipts."""
import re
from datetime import datetime

GPT_KINDS = ('build', 'qa', 'lookup', 'summary')
REVIEW_KINDS = ('review', 'validate')
KINDS = (*GPT_KINDS, 'design', *REVIEW_KINDS, 'other')
TIER_ALIASES = {
    'small': ('haiku', 'luna'),
    'mid': ('sonnet', 'sol', 'terra'),
    'judgment': ('opus', 'fable', 'astra'),
}
PROVIDER_ALIASES = {'claudeagent': 'claude', 'anthropic': 'claude', 'openai': 'codex'}

# Provider instance ids and model ids as one host listed them; edit to match yours.
PROVIDER_INSTANCES = {'codex': 'codex', 'claude': 'claudeAgent'}
MODELS = {
    'codex': {'small': 'gpt-6-luna', 'mid': 'gpt-6.2-sol', 'judgment': 'gpt-6.2-astra'},
    'claude': {'small': 'claude-haiku-5-5', 'mid': 'claude-sonnet-5-5', 'judgment': 'claude-opus-5-5'},
}
LIMIT_ERROR = re.compile(
    r'usage[ _-]?limit|rate[ _-]?limit|quota|too many requests|hit your limit|limit reached'
    r'|\b(?:http|status|error|code)[ :=]*429\b', re.IGNORECASE,
)
DEFAULT_HOURS = 24  # One day of worker history by default.
SECONDS_PER_HOUR = 3600  # 60 minutes of 60 seconds


def tier_of(model):
    model = (model or '').lower()
    return next((tier for tier, aliases in TIER_ALIASES.items() if any(alias in model for alias in aliases)), None)


def is_limit_error(text):
    return bool(LIMIT_ERROR.search(text or ''))


def normalize_provider(provider):
    provider = (provider or '').lower()
    return PROVIDER_ALIASES.get(provider, provider)


def fallback_target(provider, model):
    provider = normalize_provider(provider)
    tier = tier_of(model)
    if provider not in MODELS or tier is None:
        return None
    target = 'codex' if provider == 'claude' else 'claude'
    return dict(provider=target, providerInstanceId=PROVIDER_INSTANCES[target], model=MODELS[target][tier])


def logical_stage(row):
    return row['task'], row['stage'], row['expected']['repo'], row['expected']['scope']


def provider_fallback_enabled(config):
    """The opt-in flag from the user config: absent means off, anything but a boolean is an error."""
    value = config.get('provider_fallback', False)
    if not isinstance(value, bool):
        raise ValueError('provider_fallback in ~/.flowstate/config.json must be true or false')
    return value


def decide(rows, attempt_id, error, builder_provider=None, enabled=False):
    if attempt_id not in rows:
        return dict(action='unknown')
    if not is_limit_error(error):
        return dict(action='not-limit')
    if not enabled:
        return dict(action='off', message='provider fallback is off; set provider_fallback to true in '
                                          '~/.flowstate/config.json to switch providers on a limit')
    row = rows[attempt_id]
    slot = logical_stage(row)
    if any('switched_to' in prior and logical_stage(prior) == slot for prior in rows.values()):
        return dict(action='already-switched')
    target = fallback_target(row['provider'], row['model'])
    if target is None:
        return dict(action='no-target')
    review = row['stage'] in REVIEW_KINDS or row.get('kind') in REVIEW_KINDS
    return dict(action='switch', **target, from_provider=row['provider'], from_model=row['model'],
                same_family_review=review and target['provider'] == normalize_provider(builder_provider))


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
        if provider == 'claude' and kind in GPT_KINDS and tier_of(model) == 'judgment':
            totals['flagged'].append(dict(attempt=attempt, stage=row['stage'], kind=kind, model=model))
    return counts
