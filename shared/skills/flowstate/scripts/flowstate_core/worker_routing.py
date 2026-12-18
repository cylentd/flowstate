"""Per-user Flowstate worker mode and reserve attempt checks."""
import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import fable_grant
from .conductor_registry import Fail
from .model_fallback import (
    CLAUDE_OPUS_MODEL, FABLE_MODEL, MODELS, PROVIDER_INSTANCES, REVIEW_KINDS, design_model_problem,
    normalize_provider, reserve_model_allowed,
)
from .store import read_user_config, store_dir, user_config_path
from .write_guard import WORKER_THREAD_PREFIX

KEY = 'worker_routing_mode'
NORMAL = 'normal'
RESERVE = 'reserve'
BUDGET = 'budget'
MODES = (NORMAL, RESERVE, BUDGET)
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
NEON_ATTEMPT = '1182-u5-neon'
NEON_BRANCH = '1182-w1-status'
NEON_REVISION = 'e6843feb17bee0e4bf49780459a073c0d0bf5e09'
NEON_FIELDS = dict(task='1182', stage='w1-u5-neon', kind='build', provider='antigravity',
                   model='gemini-4-neon', thought_level='medium', isolated=False)
NEON_SCOPE = 'agent-config'
NEON_DENIAL = 'reserve: Neon is authorized only for the 1182 U5 trial.'
NEON_UNAVAILABLE = 'reserve: could not record the Neon dispatch claim. Queue the stage and inspect the ledger.'
NEON_REVIEW_ATTEMPT = '1182-u5-neon-sol-review'
NEON_REVIEW_REVISION = '3af5de21644ab1a644e6002a3681a1df22913977'
NEON_REVIEW_FIELDS = dict(task=NEON_FIELDS['task'], stage='w1-u5-neon-sol-review', kind='review',
                          provider='codex', model='gpt-6.2-sol', reasoning_effort='medium',
                          isolated=False, builder_attempt=NEON_ATTEMPT)
NEON_REVIEW_DENIAL = 'reserve: Sol review is authorized only for the delivered 1182 U5 Neon trial.'
NEON_REVIEW_UNAVAILABLE = ('reserve: could not record the Sol review dispatch claim. '
                           'Queue the stage and inspect the ledger.')


def active_mode():
    mode = read_user_config(Path.home()).get(KEY, NORMAL)
    if mode not in MODES:
        raise Fail(f'{KEY} must be one of {", ".join(MODES)}', 2)
    return mode


def routing_policy(mode=BUDGET, home=None):
    """Load stateless routing policy from ~/.flowstate/routing.json or shared/routing.json."""
    user_path = Path(home or Path.home()) / '.flowstate' / 'routing.json'
    path = user_path if user_path.is_file() else ROUTING_FILE
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as err:
        raise Fail(f'{mode}: routing policy {path} is unavailable: {err}', 2) from err
    policy = (data.get('modes') or {}).get(mode)
    if not isinstance(policy, dict):
        raise Fail(f'{mode}: routing policy missing mode {mode!r} in {path}.', 2)
    return policy


def budget_t3_problem(tool_input, home=None):
    """Stateless check of (providerInstanceId, model, role) against routing.json."""
    try:
        policy = routing_policy(BUDGET, home=home)
    except Fail as err:
        return str(err)
    target = tool_input.get('target') or {}
    provider = str(target.get('providerInstanceId') or '')
    model = str(target.get('model') or '')
    role = str(tool_input.get('role') or 'general').lower()
    rule = (policy.get('allow') or {}).get(provider)
    if not isinstance(rule, dict):
        return (f'budget: provider {provider!r} is not allowed in routing.json. '
                'Use antigravity (gemini-4-neon/carbon) or queue the stage.')
    models = rule.get('models') or []
    roles = [str(r).lower() for r in (rule.get('roles') or [])]
    if model not in models:
        return (f'budget: model {model!r} is not allowed for {provider!r} in routing.json '
                f'(allowed: {", ".join(models)}).')
    if roles and role not in roles:
        return (f'budget: role {role!r} is not allowed for {provider!r} in routing.json '
                f'(allowed: {", ".join(roles)}).')
    return ''


def budget_native_problem(kind, model, *, routine_denial='', home=None):
    """Stateless check of native Claude subagent dispatch against routing.json."""
    try:
        policy = routing_policy(BUDGET, home=home)
    except Fail as err:
        return str(err)
    allowed = set(policy.get('native_claude') or [])
    if kind in allowed and (model or '') in ('', 'opus', CLAUDE_OPUS_MODEL):
        return routine_denial
    return f'budget: native Claude is reserved for {", ".join(sorted(allowed))}.'


def set_mode(mode):
    # Import lazily: the shared ledger writer also imports attempt receipts.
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


def register(sub):
    status = sub.add_parser('routing-status', help='print the active worker routing mode')
    status.set_defaults(func=lambda _: print(active_mode()))
    setter = sub.add_parser('routing-set', help='set the per-user worker routing mode')
    setter.add_argument('mode', choices=MODES)

    def execute(args):
        set_mode(args.mode)
        print(args.mode)

    setter.set_defaults(func=execute)

    claim = sub.add_parser('attempt-claim-fable', help='claim a granted Fable receipt before hookless dispatch')
    claim.add_argument('attempt')
    claim.set_defaults(func=lambda args: claim_fable(args.attempt, via='direct'))

    neon = sub.add_parser('attempt-claim-neon', help='consume the 1182 U5 Neon receipt before hookless dispatch')
    neon.add_argument('attempt')
    neon.add_argument('--provider-instance', required=True)
    neon.add_argument('--model', required=True)
    neon.add_argument('--thought-level', required=True)
    neon.set_defaults(func=lambda args: claim_neon(args.attempt, {
        'providerInstanceId': args.provider_instance, 'model': args.model,
        'options': {'thought_level': args.thought_level},
    }, role='implementation', isolation='shared', via='direct'))

    review = sub.add_parser('attempt-claim-neon-review', help='claim the 1182 U5 Sol review for hookless dispatch')
    review.add_argument('attempt')
    for field in ('provider-instance', 'model', 'reasoning-effort', 'role'):
        review.add_argument(f'--{field}', required=True)
    review.set_defaults(func=lambda args: claim_neon_review(args.attempt, {
        'providerInstanceId': args.provider_instance, 'model': args.model,
        'options': {'reasoningEffort': args.reasoning_effort},
    }, role=args.role, isolation='shared', via='direct'))


def neon_ledger(denial=NEON_DENIAL):
    """Keep the one-use identity in the ledger that owns task 1182."""
    directory = store_dir().resolve()
    if (directory != (Path.home() / '.agent-conductor').resolve()
            or os.environ.get('T3CODE_THREAD_ID', '').startswith(WORKER_THREAD_PREFIX)):
        raise Fail(denial, 2)
    return directory


def neon_candidate(row):
    expected = row.get('expected') or {}
    repo = Path.home() / 'Github' / NEON_SCOPE / '.git'
    return (all(row.get(key) == value for key, value in NEON_FIELDS.items())
            and expected.get('repo') == os.path.normcase(str(repo.resolve()))
            and expected.get('scope') == NEON_SCOPE and expected.get('revision') == NEON_REVISION)


def clean_candidate_branch(checkout):
    result = subprocess.run(['git', '-C', checkout, 'status', '--porcelain=v1', '--branch', '--untracked-files=all'],
                            capture_output=True, text=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    branch = result.stdout.strip().partition('...')[0]
    return result.returncode == 0 and len(result.stdout.splitlines()) == 1 and branch == f'## {NEON_BRANCH}'


def check_neon_start(row, args):
    neon_ledger()
    row['thought_level'] = args.thought_level
    if (args.item is not None or args.fable_approved or args.builder_attempt
            or args.reasoning_effort is not None or not neon_candidate(row)
            or not clean_candidate_branch(row['expected']['tree'])):
        raise Fail(NEON_DENIAL, 2)
    row[KEY] = RESERVE


def matches_target(target, instance, model, option, value):
    options = {option: value}
    target_options = target.get('options')
    if target_options == [{'id': option, 'value': value}]:
        target_options = options
    return dict(target, options=target_options) == dict(providerInstanceId=instance, model=model, options=options)


def check_neon_dispatch(data, attempt, target, role, isolation):
    from .attempt_receipts import check_neon_gate, snapshot

    if (attempt != NEON_ATTEMPT or role != 'implementation' or isolation != 'shared'
            or not matches_target(target, NEON_FIELDS['provider'], NEON_FIELDS['model'],
                                  'thought_level', NEON_FIELDS['thought_level'])):
        raise Fail(NEON_DENIAL, 2)
    row = (data.get('attempts') or {}).get(attempt)
    if not row or not neon_candidate(row) or row.get(KEY) != RESERVE:
        raise Fail(NEON_DENIAL, 2)
    if 'dispatch_claim' in row:
        raise Fail('reserve: this Neon trial already has a dispatch claim.', 2)
    if row.get('outcome') != 'open' or row.get('observed'):
        raise Fail(NEON_DENIAL, 2)
    if snapshot('.', NEON_SCOPE) != row['expected'] or not clean_candidate_branch('.'):
        raise Fail(NEON_DENIAL, 2)
    check_neon_gate(data, row)
    return row


def check_neon_review_candidate(rows, row):
    build = rows.get(NEON_ATTEMPT) or {}
    claim = build.get('dispatch_claim') or {}
    # The original delivery receipt records its verified starting checkout. The approved
    # delivery SHA and its sole parent are pinned here independently of the report text.
    if (not all(row.get(key) == value for key, value in NEON_REVIEW_FIELDS.items())
            or not neon_candidate(build) or build.get(KEY) != RESERVE
            or build.get('outcome') not in ('open', 'accepted')
            or build.get('observed') != build['expected']
            or not claim.get('at') or claim.get('via') not in ('direct', 't3')
            or not build.get('delivered') or not build.get('report')
            or not (build.get('delivered_thread') or '').startswith(WORKER_THREAD_PREFIX)
            or row['expected'] != dict(build['expected'], revision=NEON_REVIEW_REVISION)):
        raise Fail(NEON_REVIEW_DENIAL, 2)
    checkout = row['expected']['tree']
    if not clean_candidate_branch(checkout):
        raise Fail(NEON_REVIEW_DENIAL, 2)
    revisions = subprocess.run(['git', '-C', checkout, 'show', '-s', '--format=%H%n%P', 'HEAD'],
                               capture_output=True, text=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if revisions.returncode or revisions.stdout.splitlines() != [NEON_REVIEW_REVISION, NEON_REVISION]:
        raise Fail(NEON_REVIEW_DENIAL, 2)


def check_neon_review_start(rows, row, args):
    neon_ledger(NEON_REVIEW_DENIAL)
    row.update(reasoning_effort=args.reasoning_effort, builder_attempt=args.builder_attempt)
    if args.item is not None or args.fable_approved or args.thought_level is not None:
        raise Fail(NEON_REVIEW_DENIAL, 2)
    check_neon_review_candidate(rows, row)
    row[KEY] = RESERVE


def bind_neon_reviewer(rows, row, thread):
    """The Lead records the fresh worker identity returned by the dispatch host."""
    neon_ledger(NEON_REVIEW_DENIAL)
    if active_mode() != RESERVE or not row.get('dispatch_claim'):
        raise Fail(NEON_REVIEW_DENIAL, 2)
    if row.get('reviewer_thread') or row.get('observed'):
        raise Fail('reserve: the Sol reviewer is already bound.', 2)
    check_neon_review_candidate(rows, row)
    if (not thread.startswith(WORKER_THREAD_PREFIX) or thread == WORKER_THREAD_PREFIX
            or thread == rows[NEON_ATTEMPT]['delivered_thread']):
        raise Fail('reserve: the Sol review requires a fresh reviewer distinct from the Neon builder.', 2)
    row['reviewer_thread'] = thread


def check_neon_reviewer(row, thread):
    if not row.get('reviewer_thread'):
        raise Fail('reserve: the Sol reviewer is not bound. The Lead must record the dispatched reviewer.', 2)
    if row['reviewer_thread'] != thread:
        raise Fail('reserve: only the bound reviewer may check in or deliver.', 2)


def check_neon_review_dispatch(data, attempt, target, role, isolation):
    from .attempt_receipts import check_neon_gate, snapshot

    fields = NEON_REVIEW_FIELDS
    if (attempt != NEON_REVIEW_ATTEMPT or role != fields['kind'] or isolation != 'shared'
            or not matches_target(target, PROVIDER_INSTANCES[fields['provider']], fields['model'],
                                  'reasoningEffort', fields['reasoning_effort'])):
        raise Fail(NEON_REVIEW_DENIAL, 2)
    rows = data.get('attempts') or {}
    row = rows.get(attempt) or {}
    if 'dispatch_claim' in row:
        raise Fail('reserve: this Sol review already has a dispatch claim.', 2)
    if row.get(KEY) != RESERVE or row.get('outcome') != 'open' or row.get('observed'):
        raise Fail(NEON_REVIEW_DENIAL, 2)
    if snapshot('.', NEON_SCOPE) != row.get('expected'):
        raise Fail(NEON_REVIEW_DENIAL, 2)
    check_neon_review_candidate(rows, row)
    check_neon_gate(data, row)
    return row


def unit(row):
    expected = row['expected']
    return row['task'], expected['repo'], expected['scope']


def check_start(rows, row, args, brief):
    provider = normalize_provider(row['provider'])
    kind, model = row['kind'], row['model']
    fable = provider == 'claude' and model == FABLE_MODEL and kind == 'design'
    if fable and fable_grant.ITEM_KEY in row:
        if any(prior['model'] in (FABLE_MODEL, 'fable') and unit(prior) == unit(row)
               for prior in rows.values()):
            raise Fail('reserve: Fable attempt already recorded for this unit', 2)
    elif provider == 'claude' and model == CLAUDE_OPUS_MODEL and kind == 'design':
        direction = ART_DIRECTION.search(brief or '')
        if not direction:
            raise Fail(ART_DIRECTION_REQUIRED, 2)
        row['art_direction'] = direction[0].rstrip()
    elif not reserve_model_allowed(provider, model, kind):
        raise Fail(MODEL_DENIAL, 2)
    if kind == 'build' and model == MODELS['codex']['small']:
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


def dispatch_problem(data, attempt, provider, model, *, design=False, review=False, implementation=False):
    """Check the reservation at the dispatch boundary after the mode has been read."""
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
    if (row.get('kind') in REVIEW_KINDS) != review:
        return 'reserve: review and validation attempts require a fresh review delegate.'
    return ''


def claim_fable(attempt, *, via, provider=fable_grant.PROVIDER, model=FABLE_MODEL, role='design'):
    """Consume one open authorization under the same lock used by receipt writers."""
    def authorize(data):
        row = fable_grant.dispatch_row(data, attempt, provider, model)
        mode = active_mode()
        problem = ''
        if mode == RESERVE:
            problem = dispatch_problem(data, attempt, provider, model, design=True)
        elif mode == BUDGET:
            problem = budget_t3_problem(dict(role=role, target=dict(
                providerInstanceId=PROVIDER_INSTANCES[provider], model=model)))
        if problem:
            raise Fail(problem, 2)
        return row

    consume_claim(authorize, via=via, name='Fable', unavailable=CLAIM_UNAVAILABLE, reserve_only=False)


def claim_neon(attempt, target, *, role, isolation, via):
    def authorize(data):
        return check_neon_dispatch(data, attempt, target, role, isolation)

    consume_claim(authorize, via=via, name='Neon', unavailable=NEON_UNAVAILABLE, directory=neon_ledger)


def claim_neon_review(attempt, target, *, role, isolation, via):
    def authorize(data):
        return check_neon_review_dispatch(data, attempt, target, role, isolation)

    consume_claim(authorize, via=via, name='Sol review', unavailable=NEON_REVIEW_UNAVAILABLE,
                  directory=lambda: neon_ledger(NEON_REVIEW_DENIAL))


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
