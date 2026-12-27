"""Verify a T3 delegate request against the start receipt and standing worker policy."""
import json
import re
from pathlib import Path

from . import check_in, fable_grant, owner_named, worker_routing
from .conductor_registry import Fail
from .model_fallback import instance_of

FIELD = 'routing_verification'
FALLBACK = re.compile(r'^Fallback:[ \t]+(\S+)[ \t]*\r?$', re.IGNORECASE | re.MULTILINE)
FALLBACK_LINE = re.compile(r'^[ \t]*Fallback:', re.IGNORECASE | re.MULTILINE)
EFFORT_KEYS = ('reasoningEffort', 'effort', 'thoughtLevel', 'thought_level')
EFFORT_LEVELS = ('minimal', 'low', 'medium', 'high', 'xhigh', 'max')
ROUTE_FIELDS = ('provider', 'model', 'reasoning_effort', 'host', 'role', 'fallback_from', owner_named.FIELD)
RECEIPT_FIELDS = ('provider', 'model', 'reasoning_effort', 'host')


def refusal(code, detail):
    return Fail(f'routing: {code} — {detail}', 2)


def token(value):
    return isinstance(value, str) and bool(value) and not any(char.isspace() for char in value)


def request_options(options):
    if isinstance(options, list):
        mapping = {}
        for option in options:
            if (not isinstance(option, dict) or not token(option.get('id'))
                    or 'value' not in option or option['id'] in mapping):
                raise refusal('malformed-request', 'expected unique target option IDs and values')
            mapping[option['id']] = option['value']
        return mapping
    if not isinstance(options, dict):
        raise refusal('malformed-request', 'target options must be an object or a list')
    return options


def effort_route(request):
    target = request.get('target', {})
    options = request_options(target.get('options', {}))
    if problem := worker_routing.gemini_effort_problem(target.get('providerInstanceId'), options):
        raise refusal('unsupported.thought_level', problem)
    efforts = [options[key] for key in EFFORT_KEYS if key in options]
    effort = efforts[0] if efforts else None
    if efforts and (not token(effort) or any(value != effort for value in efforts)):
        raise refusal('malformed-request', 'expected consistent named target effort options')
    return dict(provider=target.get('providerInstanceId'), role=request.get('role', 'general'),
                reasoning_effort=effort, explicit_reasoning_effort='reasoningEffort' in options)


def request_route(request):
    if not isinstance(request, dict) or not isinstance(request.get('target'), dict):
        raise refusal('malformed-request', 'expected a T3 delegate request with a target object')
    target = request['target']
    route = effort_route(request)
    route.update(model=target.get('model'), host=target.get('environmentId'))
    for field in (*RECEIPT_FIELDS, 'role'):
        if not token(route[field]):
            raise refusal('malformed-request', f'explicit {field} is required')
    task = request.get('task')
    if not isinstance(task, str):
        raise refusal('malformed-request', 'expected a task string')
    fallbacks = FALLBACK.findall(task)
    if len(fallbacks) > 1 or len(fallbacks) != len(FALLBACK_LINE.findall(task)):
        raise refusal('malformed-request', 'expected at most one well-formed Fallback line')
    if fallbacks:
        route['fallback_from'] = fallbacks[0]
    if named := owner_named.for_target(task, target):
        route[owner_named.FIELD] = named
    return route


def compare(requested, recorded, fields):
    for field in fields:
        if requested.get(field) != recorded.get(field):
            raise refusal(f'receipt-mismatch.{field}',
                          f'requested {requested.get(field)!r}, receipt has {recorded.get(field)!r}')


def policy_check(route, mode, policy=None):
    if policy is None:
        try:
            policy = worker_routing.routing_policy(mode)
        except Fail as err:
            raise refusal('invalid-policy', str(err)) from err
    # plans ranks its routes in plan_routing and has no allow table; only the effort is checked here.
    allow = '*' if mode == worker_routing.PLANS else policy.get('allow')
    if allow == '*':
        return check_effort(route, {})
    if not isinstance(allow, dict):
        raise refusal('invalid-policy', 'allow must be an object or wildcard')
    provider = route['provider']
    rule = allow.get(provider)
    named = owner_named.FIELD in route  # lifts the model and role limits; host and effort stay
    if named and not isinstance(rule, dict):
        rule = {}
    if not isinstance(rule, dict):
        raise refusal('unsupported.provider', f'{provider!r} is unavailable in {mode} routing')
    for field, key in (('model', 'models'), ('role', 'roles'), ('host', 'hosts')):
        allowed = '*' if named and field != 'host' else rule.get(key, '*' if field == 'host' else [])
        if allowed != '*':
            if not isinstance(allowed, list) or not all(token(value) for value in allowed):
                raise refusal('invalid-policy', f'{key} must contain names or be a wildcard')
            if route[field] not in allowed:
                raise refusal(f'unsupported.{field}', f'{route[field]!r} is unavailable for {provider!r}')
    check_effort(route, rule)


def check_effort(route, rule):
    effort = route['reasoning_effort']
    if 'reasoningEffort' in rule:
        required = rule['reasoningEffort']
        if not token(required):
            raise refusal('invalid-policy', 'reasoningEffort must name one effort')
        if not route['explicit_reasoning_effort']:
            raise refusal('unsupported.reasoning_effort', 'target.options.reasoningEffort is required')
        allowed = {required}
    elif 'effort' in rule:
        levels = rule['effort']
        if not isinstance(levels, dict) or not token(levels.get('default')):
            raise refusal('invalid-policy', 'effort must define a default')
        default = levels.get(route['role'], levels['default'])
        if not token(default):
            raise refusal('invalid-policy', 'role effort must name one effort')
        allowed = {default, *(key for key in levels if key in EFFORT_LEVELS)}
    else:
        allowed = EFFORT_LEVELS
    if effort not in allowed:
        raise refusal('unsupported.reasoning_effort', f'{effort!r} is unavailable for {route["provider"]!r}')


def fallback_check(rows, route, receipt, *, current_attempt=None):
    source = route.get('fallback_from')
    if not source:
        return
    prior = rows.get(source)
    if not isinstance(prior, dict):
        raise refusal('unauthorized-fallback', f'{source!r} has no recorded switch')
    switched = prior.get('switched_to') or {}
    if (not isinstance(switched, dict)
            or prior.get('outcome') not in ('limit', 'failed')
            or not isinstance(prior.get('expected'), dict)
            or any(prior.get(field) != receipt[field] for field in ('task', 'stage'))
            or any(prior['expected'].get(field) != receipt['expected'][field] for field in ('repo', 'scope'))
            or switched.get('providerInstanceId') != route['provider']
            or switched.get('model') != route['model']
            or any(key != current_attempt and isinstance(row.get(FIELD), dict)
                   and row[FIELD].get('fallback_from') == source for key, row in rows.items())):
        raise refusal('unauthorized-fallback', f'{source!r} has no unused switch for this stage and target')


def receipt_route(provider, model, effort, host):
    return dict(provider=instance_of(provider), model=model,
                reasoning_effort=effort, host=host)


def verify_start(args, rows, mode, checkout_identity):
    if getattr(args, 'dispatch_request', None) is None:
        if mode == worker_routing.PLANS:
            options = {'thought_level': getattr(args, 'thought_level', None)}
            if problem := worker_routing.gemini_effort_problem(args.provider, options):
                raise refusal('unsupported.thought_level', problem)
        if getattr(args, 'worker_host', None) is not None:
            raise refusal('malformed-request', '--worker-host requires --dispatch-request')
        if requires_receipt(mode):
            raise refusal('receipt-unavailable', 'attempt-start requires --dispatch-request')
        return None
    try:
        request = json.loads(Path(args.dispatch_request).read_text(encoding='utf-8'))
    except (OSError, ValueError) as err:
        raise refusal('malformed-request', 'could not read the dispatch request JSON') from err
    route = request_route(request)
    if worker_routing.ATTEMPT_LINE.findall(request['task']) != [args.attempt]:
        raise refusal('receipt-mismatch.attempt', 'request must name this Worker attempt once')
    host = args.remote_environment or args.worker_host
    if args.worker_host and args.worker_host != host:
        raise refusal('receipt-mismatch.host', '--worker-host conflicts with --remote-environment')
    if args.reasoning_effort and args.thought_level and args.reasoning_effort != args.thought_level:
        raise refusal('receipt-mismatch.reasoning_effort', 'the receipt specifies conflicting effort values')
    compare(route, receipt_route(args.provider, args.model, args.reasoning_effort or args.thought_level, host),
            RECEIPT_FIELDS)
    policy_check(route, mode)
    fallback_check(rows, route, dict(task=args.task, stage=args.stage, expected=checkout_identity))
    del route['explicit_reasoning_effort']
    return route


def requires_receipt(mode):
    if mode != worker_routing.BUDGET and not worker_routing.has_stateless_policy(mode):
        return False
    try:
        policy = worker_routing.routing_policy(mode)
    except Fail as err:
        raise refusal('invalid-policy', str(err)) from err
    required = policy.get('require_receipt', False)
    if not isinstance(required, bool):
        raise refusal('invalid-policy', 'require_receipt must be a boolean')
    rules = policy.get('allow')
    return required or (
        isinstance(rules, dict) and any(isinstance(rule, dict) and ('hosts' in rule or 'reasoningEffort' in rule)
                                       for rule in rules.values()))


def unverified_dispatch(request, attempt, row, mode):
    if requires_receipt(mode):
        raise refusal('receipt-unavailable', 'dispatch requires a verified start receipt')
    if mode == worker_routing.BUDGET:
        task = request.get('task')
        if isinstance(task, str) and FALLBACK_LINE.search(task):
            raise refusal('unauthorized-fallback', 'fallback dispatch requires a verified start receipt')
        if attempt and not row:
            model = request.get('target', {}).get('model')
            detail = (fable_grant.GRANT_REQUIRED if fable_grant.is_fable(model)
                      else 'the named worker attempt does not exist')
            raise refusal('receipt-unavailable', detail)
        route = effort_route(request)
        if route['reasoning_effort'] is not None:
            allow = worker_routing.routing_policy(mode).get('allow')
            rule = allow.get(route['provider'], {}) if isinstance(allow, dict) else {}
            check_effort(route, rule)


def verify_worker(request, data, attempt, row):
    from .attempt_receipts import verified_item
    if worker_routing.ATTEMPT_LINE.findall(request['task']) != [attempt]:
        raise refusal('malformed-request', 'expected one Worker attempt line')
    if row.get('outcome') != 'open' or row.get('observed'):
        raise refusal('receipt-unavailable', 'dispatch requires an open start receipt')
    if type(row.get('item')) is not int:
        raise refusal('receipt-mismatch.item', 'start a worker attempt bound to a numeric ledger item')
    verified_item(data, row, row['item'])
    isolation = 'worktree' if row['isolated'] else 'shared'
    actual = request.get('isolation', 'shared')
    # A linked host can require T3's worktree handoff before the worker checks in.
    commands = check_in.check_lines(request['task'])
    before_check = request['task'].partition(commands[0])[0] if commands else ''
    handoff = (row.get('remote') and actual == 'shared' and
               'First run t3_worktree_status then t3_worktree_handoff before check-in.' in before_check.splitlines())
    if actual != isolation and not handoff:
        raise refusal('receipt-mismatch.isolation', f'expected {isolation} isolation')
    check_in.require_task(request, attempt, row)


def dispatch_problem(request, load, mode, *, registered=False):
    """Recheck the actual hook input before a dispatch can claim anything."""
    try:
        if (not isinstance(request, dict) or
                ('target' in request and not isinstance(request['target'], dict))):
            raise refusal('malformed-request', 'expected a T3 delegate request with a target object')
        attempt = worker_routing.attempt_id(request.get('task'))
        try:
            data = load() if attempt else {}
        except FileNotFoundError:
            data = {}  # A new store has no receipts or fallback approvals.
        rows = data.get('attempts') or {}
        row = rows.get(attempt)
        if not row or FIELD not in row:
            unverified_dispatch(request, attempt, row, mode)
            if registered and attempt and not row:
                raise refusal('receipt-unavailable', 'registered workers need an open Worker attempt and check-in')
            if row and (registered or (row.get('expected', {}).get('revision') and (
                    data.get('items') or 'item' in row or row.get('remote')))):
                verify_worker(request, data, attempt, row)
            return ''
        route = request_route(request)
        stored = row[FIELD]
        if not isinstance(stored, dict):
            raise refusal('receipt-unavailable', 'the start receipt has invalid routing evidence')
        compare(route, stored, ROUTE_FIELDS)
        recorded = receipt_route(row.get('provider'), row.get('model'),
                                 row.get('reasoning_effort') or row.get('thought_level'), row.get('host'))
        compare(route, recorded, RECEIPT_FIELDS)
        policy_check(route, mode)
        fallback_check(rows, route, row, current_attempt=attempt)
        verify_worker(request, data, attempt, row)
    except Fail as err:
        return str(err)
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        return str(refusal('receipt-unavailable', 'could not read the start receipt'))
    return ''
