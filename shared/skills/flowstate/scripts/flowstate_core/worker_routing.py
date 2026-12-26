"""Per-user Flowstate worker mode, stateless routing.json policy, and reserve attempt checks."""
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import fable_grant, owner_named, plan_routing
from .authority import EA, LEAD, LOCAL, ORCHESTRATOR, UNREGISTERED, bind_message, identify, owner_words, require_role
from .conductor_registry import Fail, never_registered
from .model_fallback import (
    CLAUDE_OPUS_MODEL, FABLE_MODEL, MODELS, PROVIDER_INSTANCES, REVIEW_KINDS, design_model_problem,
    normalize_provider, reserve_model_allowed,
)
from .store import read_user_config, store_dir, user_config_path
from .write_guard import STORE_OVERRIDES

KEY = 'worker_routing_mode'
NORMAL = 'normal'
RESERVE = 'reserve'
BUDGET = 'budget'
PLANS = 'plans'
MODES = (NORMAL, RESERVE, BUDGET, PLANS)
ROUTING_FILE = Path(__file__).resolve().parents[4] / 'routing.json'
UNAVAILABLE = 'Worker routing config is unavailable. Run flowstate.py routing-status and fix the config before dispatch.'
ATTEMPT_LINE = re.compile(r'^Worker attempt:[ \t]+(\S+)[ \t]*\r?$', re.MULTILINE)
SMALL_BUILD = re.compile(r'^Small build: (?:docs-only|trivial):[ \t]*\S[^\r\n]*', re.MULTILINE)
SMALL_BUILD_REQUIRED = ('reserve: a Luna build requires a brief line starting with '
                        '"Small build: docs-only:" or "Small build: trivial:" and an observable done condition.')
MODEL_DENIAL = 'reserve: select a supported Codex model for this stage or queue it.'
CLAUDE_RESERVE = ('reserve: Claude is available only for an authorized Fable design, '
                  'Opus art direction or the taste-reviewer.')
ART_DIRECTION = re.compile(r'^Art direction: (?:spec|keyframes|iterate):[ \t]*\S[^\r\n]*', re.MULTILINE)
ART_DIRECTION_REQUIRED = ('reserve: an Opus design is art direction only. Add a brief line starting with '
                          '"Art direction: spec:", "Art direction: keyframes:" or '
                          '"Art direction: iterate:". Builds go to the newest Astra.')
OPEN_ATTEMPT_REQUIRED = 'reserve: run attempt-start and put Worker attempt: ID on its own line in the task.'
CLAIM_UNAVAILABLE = 'Could not record the Fable dispatch claim. Queue the stage and inspect the ledger.'


def active_mode():
    mode = read_user_config(Path.home()).get(KEY, NORMAL)
    if mode not in MODES:
        raise Fail(f'{KEY} must be one of {", ".join(MODES)}', 2)
    return mode


def routing_path(home=None):
    user_path = Path(home or Path.home()) / '.flowstate' / 'routing.json'
    try:
        user_path.lstat()
    except FileNotFoundError:
        return ROUTING_FILE
    return user_path


def has_stateless_policy(mode, home=None):
    """Treat an unreadable local override as active so policy validation refuses it."""
    try:
        path = routing_path(home)
    except OSError:
        return True
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return path != ROUTING_FILE
    modes = data.get('modes') if isinstance(data, dict) else None
    return mode in modes if isinstance(modes, dict) else path != ROUTING_FILE


def routing_policy(mode=BUDGET, home=None):
    """Load stateless routing policy from ~/.flowstate/routing.json or shared/routing.json."""
    try:
        path = routing_path(home)
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as err:
        raise Fail(f'{mode}: routing policy is unavailable: {err}', 2) from err
    modes = data.get('modes') if isinstance(data, dict) else None
    policy = modes.get(mode) if isinstance(modes, dict) else None
    if not isinstance(policy, dict):
        raise Fail(f'{mode}: routing policy missing mode {mode!r} in {path}.', 2)
    return policy


def route_values(value):
    return [entry for entry in value if isinstance(entry, str)] if isinstance(value, list) else []


def plans_policy(home=None):
    return plan_routing.check_policy(routing_policy(PLANS, home=home))


def plan_note(check, role, provider, model, home=None, *, request=None, **options):
    """plan_routing.block or plan_routing.advice for one dispatch, against the current state of each plan."""
    policy = plans_policy(home)
    plans = plan_routing.statuses(policy, Path(home or Path.home()))
    job = plan_routing.dispatch_job(policy, request) if request else plan_routing.job_for(role)
    return check(policy, plans, job, provider, model, **options)


def plan_problem(role, provider, model, home=None, *, request=None, named=False):
    try:
        options = dict(owner_named=True) if named else {}
        return plan_note(plan_routing.block, role, provider, model, home, request=request, **options)
    except Fail as err:
        return str(err)
    except Exception as err:  # the native gate allows a call when a check raises
        return f'plans: could not check the plans ({err!r}). To dispatch now, the user can run `routing-set budget`.'


def gemini_effort_problem(provider, options):
    if provider not in ('antigravity', 'gemini'):
        return ''
    if isinstance(options, list):
        options = {opt.get('id'): opt.get('value') for opt in options if isinstance(opt, dict)}
    level = options.get('thought_level') if isinstance(options, dict) else None
    if isinstance(level, str) and level.strip():
        return ''
    return 'Gemini requires target.options.thought_level. Set thought_level to medium (--thought-level medium).'


def stateless_t3_problem(tool_input, mode=BUDGET, home=None):
    """Stateless check of (providerInstanceId, model, role) against routing.json for `mode`."""
    named = bool(owner_named.for_target(tool_input.get('task'), tool_input.get('target')))
    target = tool_input.get('target') or {}
    if isinstance(target, dict):
        if problem := gemini_effort_problem(target.get('providerInstanceId'), target.get('options')):
            return problem
    if mode == PLANS:
        return plan_problem(tool_input.get('role'), target.get('providerInstanceId'), target.get('model'), home,
                            request=tool_input, named=named)
    try:
        policy = routing_policy(mode, home=home)
    except Fail as err:
        return str(err)
    target = tool_input.get('target') or {}
    if not isinstance(target, dict):
        return f'{mode}: routing: malformed-request — expected a target object'
    provider = str(target.get('providerInstanceId') or '')
    model = str(target.get('model') or '')
    role = str(tool_input.get('role') or 'general').lower()
    allow = policy.get('allow') or {}
    if allow == '*' or named:
        return ''
    rule = allow.get(provider) if isinstance(allow, dict) else None
    if not provider or not model or not isinstance(rule, dict):
        allowed = ', '.join(sorted(allow)) if isinstance(allow, dict) and allow else 'none'
        return (f'{mode}: provider {provider!r} is not allowed in routing.json. '
                f'Allowed providers: {allowed}.')
    models = rule.get('models', [])
    roles = rule.get('roles', [])
    if models != '*' and model not in route_values(models):
        return (f'{mode}: model {model!r} is not allowed for {provider!r} in routing.json '
                f'(allowed: {", ".join(route_values(models)) or "none"}).')
    role_values = [name.lower() for name in route_values(roles)]
    if roles != '*' and role not in role_values:
        return (f'{mode}: role {role!r} is not allowed for {provider!r} in routing.json '
                f'(allowed: {", ".join(role_values) or "none"}).')
    return ''


def budget_t3_problem(tool_input, home=None):
    """Stateless check of (providerInstanceId, model, role) against budget mode in routing.json."""
    return stateless_t3_problem(tool_input, mode=BUDGET, home=home)


def stateless_native_problem(kind, model, *, mode=BUDGET, routine_denial='', home=None):
    """Stateless check of native Claude subagent dispatch against routing.json for `mode`."""
    try:
        policy = routing_policy(mode, home=home)
    except Fail as err:
        return str(err)
    allowed = policy.get('native_claude')
    if allowed == '*':
        return routine_denial
    allowed_set = set(allowed or [])
    if kind in allowed_set and (model or '') in ('', 'opus', CLAUDE_OPUS_MODEL):
        return routine_denial
    return f'{mode}: native Claude is reserved for {", ".join(sorted(allowed_set))}.'


def budget_native_problem(kind, model, *, routine_denial='', home=None):
    return stateless_native_problem(kind, model, mode=BUDGET, routine_denial=routine_denial, home=home)


def set_mode(mode):
    from .ledger_io import locked, retry_busy

    home = Path.home()
    path = user_config_path(home)
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with locked(path.parent, filename='config.json.lock'):
            config = read_user_config(home)
            config[KEY] = mode
            with NamedTemporaryFile(dir=path.parent, suffix='.tmp', delete=False,
                                    mode='w', encoding='utf-8') as stream:
                temporary = Path(stream.name)
                stream.write(json.dumps(config, ensure_ascii=False, indent=2) + '\n')
            retry_busy(lambda: os.replace(temporary, path), 'write the Flowstate config')
    except OSError as err:
        raise Fail(f'cannot write Flowstate config {path}: {err}', 1) from err
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def authorize_mode(data, mode, args):
    """The mode is the user's limit on models and spending. An agent thread passes on their words."""
    caller = identify(data)
    require_role(caller, (LOCAL, EA, ORCHESTRATOR, UNREGISTERED), "change the worker routing mode")
    words = owner_words(caller, args.owner_quote, args.message, "change the worker routing mode")
    bind_message(data, words.get("message"), f"routing mode {mode}", True, quote=words.get("quote"))
    return bool(words)


def saved_ledger():
    """The user's own ledger exactly as saved, or None when it is private, missing or unreadable.
    ledger_io.load adds missing tables, which would hide the damage."""
    if any(os.environ.get(name) for name in STORE_OVERRIDES):
        return None
    try:
        return json.loads((store_dir() / 'ledger.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def require_plan_caller(data, state):
    """A Lead may report a plan low or out. Only the user's sessions and managers may reopen one, and a thread's
    role counts only when the user's own ledger shows it. A private or missing ledger makes a Lead look unregistered."""
    roles, caller = (LOCAL, EA, ORCHESTRATOR, UNREGISTERED), identify(data)
    if state != plan_routing.OK:
        return require_role(caller, (*roles, LEAD), f'mark a plan {state}')
    require_role(caller, roles, 'reopen a plan')
    if caller.role == LOCAL:
        return
    saved = saved_ledger()
    if not saved or caller.role == UNREGISTERED and not never_registered(saved, caller.token):
        raise Fail(f"{caller.token} may not reopen a plan: the user's own ledger must show its role", 2)


def register(sub, locked, load, save):
    plan_routing.register(sub, load, plans_policy, require_plan_caller)
    status = sub.add_parser('routing-status', help='print the active worker routing mode')
    status.set_defaults(func=lambda _: print(active_mode()))
    setter = sub.add_parser('routing-set', help='set the per-user worker routing mode')
    setter.add_argument('mode', choices=MODES)

    setter.add_argument('--owner-quote', help="the user's exact words, from an agent thread")
    setter.add_argument('--message', help='host id of the message that holds those words')

    def execute(args):
        with locked():
            data = load()
            current = read_user_config(Path.home()).get(KEY, NORMAL)  # Unchecked: this command repairs a bad one.
            if current != args.mode and authorize_mode(data, args.mode, args):
                save(data)
        set_mode(args.mode)
        print(args.mode)

    setter.set_defaults(func=execute)
    claim = sub.add_parser('attempt-claim-fable', help='claim a granted Fable receipt before hookless dispatch')
    claim.add_argument('attempt')
    claim.set_defaults(func=lambda args: claim_fable(args.attempt, via='direct', named=(
        load().get('attempts') or {}).get(args.attempt, {}).get(owner_named.FIELD)))


def unit(row):
    expected = row['expected']
    return row['task'], expected['repo'], expected['scope']


def check_start(rows, row, args, brief):
    provider = normalize_provider(row['provider'])
    kind, model = row['kind'], row['model']
    named = owner_named.FIELD in row
    fable = provider == 'claude' and model == FABLE_MODEL and kind == 'design'
    if fable and fable_grant.ITEM_KEY in row:
        if any(prior['model'] in (FABLE_MODEL, 'fable') and unit(prior) == unit(row)
               for prior in rows.values()):
            raise Fail('reserve: Fable attempt already recorded for this unit', 2)
    elif named:
        pass
    elif provider == 'claude' and model == CLAUDE_OPUS_MODEL and kind == 'design':
        direction = ART_DIRECTION.search(brief or '')
        if not direction:
            raise Fail(ART_DIRECTION_REQUIRED, 2)
        row['art_direction'] = direction[0].rstrip()
    elif not reserve_model_allowed(provider, model, kind):
        raise Fail(MODEL_DENIAL, 2)
    if kind == 'build' and model == MODELS['codex']['small'] and not named:
        criterion = SMALL_BUILD.search(brief or '')
        if not criterion:
            raise Fail(SMALL_BUILD_REQUIRED, 2)
        row['small_build'] = criterion[0].rstrip()
    if kind in REVIEW_KINDS:
        author = rows.get(args.builder_attempt)
        if (not author or author.get('kind') not in ('build', 'design')
                or not author.get('observed') or unit(author) != unit(row)):
            raise Fail('reserve: independent review or validation requires a verified builder attempt '
                       'for the same unit (--builder-attempt)', 2)
        row['builder_attempt'] = args.builder_attempt
    row[KEY] = RESERVE


def attempt_id(task):
    match = ATTEMPT_LINE.search(task) if isinstance(task, str) else None
    return match[1] if match else None


def art_direction_receipt_problem(attempt, row):
    from .attempt_receipts import expire_open, started_at

    pending = row.copy()
    expire_open({attempt: pending})
    if pending['outcome'] != 'open' or started_at(row) is None:
        return OPEN_ATTEMPT_REQUIRED
    direction = row.get('art_direction')
    if not isinstance(direction, str) or not ART_DIRECTION.fullmatch(direction):
        return CLAUDE_RESERVE
    return ''


def dispatch_problem(data, attempt, provider, model, *, design=False, review=False, implementation=False,
                     named=False):
    """Check the reservation at the dispatch boundary after the mode has been read. An Owner-named model skips
    the model rules; the receipt must still match."""
    rows = data.get('attempts') if isinstance(data, dict) else None
    row = rows.get(attempt) if attempt and isinstance(rows, dict) else None
    if not isinstance(row, dict) or row.get(KEY) != RESERVE or row.get('outcome') != 'open' or row.get('observed'):
        return OPEN_ATTEMPT_REQUIRED
    recorded_provider = row.get('provider')
    if (not isinstance(recorded_provider, str) or normalize_provider(recorded_provider) != provider
            or row.get('model') != model):
        return 'reserve: the dispatch target must match the worker attempt.'
    if (row.get('kind') == 'design') != design:
        return 'reserve: design dispatch requires a matching design attempt.'
    if implementation and row.get('kind') != 'build':
        return 'reserve: implementation dispatch requires a build attempt.'
    if (row.get('kind') in REVIEW_KINDS) != review:
        return 'reserve: review and validation attempts require a fresh review delegate.'
    return '' if named else model_problem(attempt, row, provider, model, design)


def model_problem(attempt, row, provider, model, design):
    """The reserve-mode rules on which model may take this receipt."""
    if problem := design_model_problem(row.get('kind'), model):
        return f'reserve: {problem}'
    fable = model == FABLE_MODEL and fable_grant.ITEM_KEY in row
    if provider == 'claude':
        if design and model == CLAUDE_OPUS_MODEL:
            return art_direction_receipt_problem(attempt, row)
        if not (design and fable):
            return CLAUDE_RESERVE
    if provider == 'codex' and not reserve_model_allowed(provider, model, row.get('kind')):
        return MODEL_DENIAL
    if row.get('kind') == 'build' and model == MODELS['codex']['small'] and not row.get('small_build'):
        return SMALL_BUILD_REQUIRED
    return ''


def claim_fable(attempt, *, via, provider=fable_grant.PROVIDER, model=FABLE_MODEL, role='design', named=None):
    """Consume one open authorization under the same lock used by receipt writers."""
    def authorize(data):
        row = fable_grant.dispatch_row(data, attempt, provider, model)
        mode = active_mode()
        problem = ''
        if mode == RESERVE:
            kind = row.get('kind') if named else 'design'
            problem = dispatch_problem(data, attempt, provider, model, design=kind == 'design',
                                       review=kind in REVIEW_KINDS, named=bool(named))
        elif has_stateless_policy(mode):
            problem = stateless_t3_problem(dict(role=role, task=named, target=dict(
                providerInstanceId=PROVIDER_INSTANCES[provider], model=model)), mode=mode)
        if problem:
            raise Fail(problem, 2)
        return row

    consume_claim(authorize, via=via, name='Fable', unavailable=CLAIM_UNAVAILABLE, reserve_only=False)


def consume_claim(authorize, *, via, name, unavailable, directory=store_dir, reserve_only=True):
    from . import ledger_io
    from .attempt_receipts import expire_open, now

    try:
        folder = directory()
        path = ledger_io.ledger_path(folder)
        with ledger_io.locked(folder):
            if reserve_only and active_mode() != RESERVE:
                raise Fail(f'reserve: {name} claims require reserve mode.', 2)
            data = ledger_io.load(path)
            stamp = now()
            expire_open(data.get('attempts') or {}, stamp)
            row = authorize(data)
            row['dispatch_claim'] = {'at': stamp, 'via': via}
            ledger_io.save(data, path)
    except Fail as err:
        if err.code == 2 and (not reserve_only or str(err).startswith('reserve:')):
            raise
        raise Fail(unavailable, 1) from err
    except (OSError, ValueError, AttributeError, TypeError) as err:
        raise Fail(unavailable, 1) from err
