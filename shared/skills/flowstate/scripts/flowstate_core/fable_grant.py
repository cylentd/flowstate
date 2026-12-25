"""Explicit Orchestrator grants and their one-use binding to worker attempts."""
from datetime import datetime

from . import conductor_registry, coordinator_reports
from .conductor_registry import Fail
from .model_fallback import FABLE_MODEL, PROVIDER_INSTANCES

PROVIDER = 'claude'
NATIVE_TARGETS = {'fable': (PROVIDER, FABLE_MODEL), FABLE_MODEL: (PROVIDER, FABLE_MODEL)}
GRANT_REQUIRED = 'A matching Fable grant is required. Ask the live Orchestrator to run fable-grant.'
TARGET_REQUIRED = 'A Fable grant requires the exact Claude provider and model for this dispatch route.'
WRITER_REQUIRED = 'Only a registered, live, unsettled Orchestrator can write a Fable grant.'
ITEM_KEY = 'fable_grant_item'
CLAIM_USED = 'This Fable attempt already has a dispatch claim.'


def is_fable(model):
    """Any spelling naming Fable needs a grant; only the exact targets can use one."""
    return isinstance(model, str) and 'fable' in model.casefold()


def t3_target(target):
    if target.get('providerInstanceId') == PROVIDER_INSTANCES[PROVIDER] and target.get('model') == FABLE_MODEL:
        return PROVIDER, FABLE_MODEL
    return None


def require_writer(data, stamp):
    try:
        token = coordinator_reports.caller()
    except Fail as err:
        raise Fail(WRITER_REQUIRED, 2) from err
    row = (data.get('coordinators') or {}).get(token) or {}
    if (not conductor_registry.is_coordinator(data, token)
            or token in (data.get('settled') or {})
            or conductor_registry.live_scope(data, token) is not None
            or conductor_registry.is_stale(row.get('seen'), datetime.fromisoformat(stamp))):
        raise Fail(WRITER_REQUIRED, 2)
    return token


def record(data, item, attempt, provider, model, stamp):
    token = require_writer(data, stamp)
    if not attempt or any(char.isspace() for char in attempt):
        raise Fail('A Fable grant needs an attempt ID without whitespace.', 2)
    if (provider, model) != (PROVIDER, FABLE_MODEL):
        raise Fail(TARGET_REQUIRED, 2)
    grants = data.setdefault('fable_grants', {}).setdefault(str(item), {})
    if attempt in grants or attempt in (data.get('attempts') or {}):
        raise Fail('This item and attempt cannot receive another Fable grant.', 2)
    grants[attempt] = dict(provider=provider, model=model, by=token, granted=stamp)


def lookup(data, item, attempt):
    return ((data.get('fable_grants') or {}).get(str(item)) or {}).get(attempt) or {}


def matches(grant, provider, model):
    return (provider, model) == (PROVIDER, FABLE_MODEL) == (grant.get('provider'), grant.get('model'))


def bind_start(data, row, attempt, item):
    fable = is_fable(row['model'])
    if item is None:
        try:
            item = int(row['task'])
        except ValueError as err:
            if fable:
                raise Fail('A Fable grant requires --item or a numeric task ID.', 2) from err
            return
    grant = lookup(data, item, attempt)
    if not grant and row.get('owner_named') and (row['provider'], row['model']) == (PROVIDER, FABLE_MODEL):
        # The Owner named Fable, so the grant is recorded without asking; `by` is where they said it.
        grant = dict(provider=PROVIDER, model=FABLE_MODEL, by=row['owner_named'], granted=row['started'])
        data.setdefault('fable_grants', {}).setdefault(str(item), {})[attempt] = grant
    if not grant and not fable:
        return
    if not matches(grant, row['provider'], row['model']) or 'started' in grant:
        raise Fail(GRANT_REQUIRED, 2)
    grant['started'] = row['started']
    row[ITEM_KEY] = item


def dispatch_row(data, attempt, provider, model):
    row = (data.get('attempts') or {}).get(attempt) or {}
    grant = lookup(data, row.get(ITEM_KEY), attempt)
    if (not matches(grant, provider, model)
            or (row.get('provider'), row.get('model')) != (provider, model)
            or not grant.get('started') or grant['started'] != row.get('started')
            or row.get('outcome') != 'open' or row.get('observed')):
        raise Fail(GRANT_REQUIRED, 2)
    if 'dispatch_claim' in row:
        raise Fail(CLAIM_USED, 2)
    return row


def register(sub, locked, load, save, now, find_item):
    parser = sub.add_parser('fable-grant', help='record one Orchestrator grant for a Fable attempt')
    parser.add_argument('item', type=int)
    parser.add_argument('attempt')
    parser.add_argument('--provider', required=True)
    parser.add_argument('--model', required=True)

    def execute(args):
        with locked():
            data = load()
            item = find_item(data, args.item)
            record(data, item['id'], args.attempt, args.provider, args.model, now())
            save(data)

    parser.set_defaults(func=execute)
