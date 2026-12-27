"""Per-attempt usage and starting checkout evidence in the conductor ledger."""
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import attempt_shortcuts, brief_lint, check_in, codex_attempt_usage, fable_grant, git_metadata, owner_named, plan_routing, play_gate
from . import route_verification, worker_routing
from .aliases import canon
from .conductor_registry import Fail
from .constants import ATTEMPT_EXPIRY_HOURS, ATTEMPT_REPORT_WIDTH
from .attempt_usage import record_usage
from .ledger_brief import clip
from .model_fallback import (
    CLAUDE_OPUS_MODELS, DEFAULT_HOURS, KINDS, OPUS_BUILD_EVIDENCE,
    decide, design_model_problem, hard_slice_evidence, logical_stage, normalize_provider,
)

SWITCH_REASON_LENGTH = 120  # #744: keep the stored error excerpt short
FALLBACK_EXIT = {'switch': 0, 'unknown': 2, 'not-limit': 2, 'already-switched': 3, 'no-target': 4}  # #744 CLI contract
TARGET_FIELDS = ('provider', 'providerInstanceId', 'model')
DISPATCH_STATES = ('queued', 'blocked', 'running')
DISPATCH_KINDS = ('build', 'design')
EXPIRED = 'expired'
BASELINE_FIELD = 'git_metadata'  # #1559: ledger-only, about 12k tokens of hashes when printed
ROW_ACTIONS = ('start', 'check', 'close', 'reviewed', 'usage', 'review-miss')
REPORT_FIELDS = ('attempt', 'outcome', 'provider', 'model', 'stage', 'started', 'delivered', 'reviewed',
                 'closed', 'tokens', 'reason')
FULL_REPORT_HINT = 'Rerun attempt-report with --full for full receipts and reports.'


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def started_at(row, field='started'):
    try:
        stamp = datetime.fromisoformat(row.get(field))
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def expiry_due(row, current):
    """A delivered report gets its own full review window, including after a long build."""
    cutoff = current - timedelta(hours=ATTEMPT_EXPIRY_HOURS)
    if row.get('delivered'):
        delivered = started_at(row, 'delivered')
        return delivered is not None and delivered <= cutoff
    started = started_at(row)
    return started is not None and started < cutoff


def expire_open(rows, stamp=None):
    stamp = stamp or now()
    current = datetime.fromisoformat(stamp)
    for row in rows.values():
        if row.get('outcome') == 'open' and expiry_due(row, current):
            row.update(outcome=EXPIRED, closed=stamp)


def expired_by_item(data):
    """Find items with an expired newest attempt and no open attempts."""
    groups = defaultdict(list)
    for attempt, row in (data.get('attempts') or {}).items():
        scope = canon(data, (row.get('expected') or {}).get('scope'))
        item = row.get('item', row.get('task'))
        groups[scope, str(item)].append((attempt, row))
    expired = {}
    for key, rows in groups.items():
        if any(row.get('outcome') == 'open' for _, row in rows):
            continue
        earliest = datetime.min.replace(tzinfo=timezone.utc)
        attempt, row = max(reversed(rows), key=lambda entry: started_at(entry[1]) or earliest)
        if row.get('outcome') == EXPIRED:
            expired[key] = attempt
    return expired


def snapshot(checkout, scope):
    def git(*args):
        result = subprocess.run(['git', '-C', checkout, 'rev-parse', *args], capture_output=True, text=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise Fail('cannot identify worker checkout; inspect the repository and assignment', 2)
        return result.stdout.strip()

    return dict(repo=git_metadata.canonical(git('--path-format=absolute', '--git-common-dir')),
                tree=git_metadata.canonical(git('--show-toplevel')), revision=git('HEAD'), scope=scope)


def refuse_stale_parent(checkout, revision, base_ref=None):
    """An isolated worker starts at its parent's commit, so a parent behind the dispatch base gets no receipt
    (t3-workers.md step 1). The base is the one preflight resolves, including a pinned --base-ref. A checkout with
    commits of its own stays with the dispatch preflight."""
    import preflight  # scripts/ is on the path in the CLI, which is the only caller of start()

    check, base, sha = preflight.resolve_dispatch_base(Path(checkout), base_ref=base_ref)
    if base_ref and sha is None:
        raise Fail(check.detail, 2)
    if sha is None or sha == revision:
        return
    behind = subprocess.run(['git', '-C', checkout, 'merge-base', '--is-ancestor', revision, sha],
                            capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if behind.returncode == 0:
        raise Fail(f'stale parent checkout: HEAD {revision[:12]} is behind {base} ({sha[:12]}), and the worker '
                   f'would start there. Run `git merge --ff-only {base}` in that checkout, dispatch from one '
                   f'already at {base}, or pass --base-ref to pin an older commit on purpose.', 2)


def public(row):
    """A receipt as commands print it. The stored row keeps the checkout baseline."""
    return {key: value for key, value in row.items() if key != BASELINE_FIELD}


def summary(attempts, task):
    rows = [dict(attempt=key, **public(row)) for key, row in attempts.items() if row['task'] == task]
    known = {}
    unknown = accepted = 0
    for row in rows:
        if row['tokens'] is None:
            unknown += 1
        else:
            provider = row['provider']
            known[provider] = known.get(provider, 0) + row['tokens']
        accepted += row['outcome'] == 'accepted'
    return dict(attempts=rows, known_by_provider=known, unknown_attempts=unknown, accepted=accepted,
                tokens_per_accepted=sum(known.values()) / accepted if accepted and not unknown else None)


def compact_receipt(row):
    preview = {key: row[key] for key in REPORT_FIELDS if key in row}
    if row.get('outcome') == EXPIRED:
        delivered = started_at(row, 'delivered')
        closed = started_at(row, 'closed')
        before_expiry = delivered and (not closed or delivered <= closed - timedelta(hours=ATTEMPT_EXPIRY_HOURS))
        preview['reason'] = 'delivery-unclosed' if before_expiry else 'no-delivery'
    return preview


def preview_summary(result):
    previews = []
    for row in result['attempts']:
        preview = compact_receipt(row)
        if row.get('report'):
            preview['report'] = clip(row['report'], ATTEMPT_REPORT_WIDTH)
            result['report_hint'] = FULL_REPORT_HINT
        previews.append(preview)
    return dict(result, attempts=previews)


def start(rows, args, pending_warnings=None, *, ledger=None, before_start=None):
    if args.attempt in rows:
        raise Fail('attempt ID already exists', 2)
    remote_env = getattr(args, 'remote_environment', None)
    is_remote = remote_env is not None
    kind = args.kind or (args.stage if args.stage in KINDS else 'other')
    row = dict(task=args.task, stage=args.stage, kind=kind, provider=args.provider, model=args.model,
               expected=snapshot(args.checkout, args.scope), isolated=bool(args.isolated or is_remote),
               observed=None, outcome='open', tokens=None, started=now())
    mode = worker_routing.active_mode()
    route = route_verification.verify_start(args, rows, mode, row['expected'])
    item_id = getattr(args, 'item', None)
    if route is not None or item_id is not None:
        row['item'] = verified_item(ledger, row, item_id)
    if route is not None:
        row[route_verification.FIELD] = route
        row['host'] = route['host']
    elif item_id is None and ledger is not None and (linked := dispatch_item(ledger, row, item_id)):
        row['item'] = linked['id']
    if before_start is not None:
        before_start()
    expire_open(rows, row['started'])
    slot = logical_stage(row)
    for attempt, prior in rows.items():
        if prior['outcome'] == 'open' and logical_stage(prior) == slot:
            raise Fail(f'logical attempt already open: {attempt}; verify and close before retry', 2)
    from . import worker_fleet  # worker_fleet imports this module
    worker_fleet.require_slot(rows, remote_env)
    if row['isolated']:
        refuse_stale_parent(args.checkout, row['expected']['revision'], args.base_ref)
    brief = brief_lint.require(args.brief, args.attempt, rows, kind, row['expected']['revision'],
                               date.fromisoformat(row['started'][:len('YYYY-MM-DD')]))
    named = owner_named.record(rows, row, args.builder_attempt, brief, route)
    if ledger is not None or fable_grant.is_fable(row['model']):
        try:
            fable_grant.bind_start(ledger if ledger is not None else {}, row, args.attempt, args.item)
        except Fail as err:
            if mode == worker_routing.RESERVE:
                raise Fail(f'reserve: {err}', err.code) from err
            raise
    if mode == worker_routing.PLANS and (
            problem := worker_routing.plan_problem(kind, row['provider'], row['model'], named=named)):
        raise Fail(problem, 2)
    if not named and (problem := design_model_problem(kind, row['model'])):
        raise Fail(f'reserve: {problem}' if mode == worker_routing.RESERVE else problem, 2)
    if args.thought_level is not None:
        row['thought_level'] = args.thought_level
    if args.reasoning_effort is not None:
        row['reasoning_effort'] = args.reasoning_effort
    if mode in (worker_routing.BUDGET, worker_routing.PLANS):
        row[worker_routing.KEY] = mode
    elif mode == worker_routing.RESERVE:
        worker_routing.check_start(rows, row, args, brief)
    elif (not named and kind == 'build' and normalize_provider(args.provider) == 'claude'
            and args.model.lower() in CLAUDE_OPUS_MODELS):
        evidence = hard_slice_evidence(brief)
        if not evidence:
            raise Fail(OPUS_BUILD_EVIDENCE, 2)
        row['hard_slice'] = evidence
    if not is_remote:
        identity = row['expected']
        # QA can outlast a sibling landing, whose branch cleanup updates common config.
        scoped = kind in ('build', 'design', 'qa')
        baseline = {'common': git_metadata.common_snapshot(identity['repo'], scoped=scoped)}
        if not row['isolated']:
            gitdir = git_metadata.local_dir(identity['tree'], identity['repo'])
            baseline['local'] = git_metadata.local_snapshot(gitdir, scoped=scoped)
        row[BASELINE_FIELD] = baseline
    rows[args.attempt] = row
    if is_remote:
        from . import remote_attempt_ledger
        remote_attempt_ledger.assign(rows, args.attempt, remote_env)
    if pending_warnings is not None and brief is not None:
        pending_warnings.extend(brief_lint.warnings(brief, kind))
    return row


def refuse_remote(row):
    if row.get('remote'):
        raise Fail('remote attempt: the worker uses attempt-remote-check and the PC uses attempt-remote-import', 2)


def locate(row, args, expected):
    """Bind the check-in to its assigned tree, before any Git command runs there."""
    if row['isolated']:
        if not args.assigned_checkout:
            raise Fail(check_in.NEEDS_ASSIGNED, 2)
        if not Path(args.assigned_checkout).is_absolute():
            raise Fail('--assigned-checkout must be the absolute path the host assigned', 2)
        assigned = git_metadata.canonical(args.assigned_checkout)
        if assigned == expected['tree']:
            raise Fail(check_in.BASE_AS_WORKTREE, 2)
        expected['tree'] = assigned
    if row['isolated'] or row.get(BASELINE_FIELD) is not None:
        return git_metadata.bound_tree(args.checkout, expected['tree'])
    return None


def check_checkout(row, args):
    refuse_remote(row)
    expected = row['expected'].copy()
    try:
        tree = locate(row, args, expected)
    except Fail as refusal:
        raise check_in.with_scope(refusal, expected['scope'], args.scope) from None
    baseline = row.get(BASELINE_FIELD)
    if baseline is not None:
        local = git_metadata.verify_baseline(baseline, tree, expected)
        if row['isolated'] and local['gitdir'] == expected['repo']:
            raise Fail('isolated worker checkout mismatch: expected a registered Git worktree', 2)
    if row['isolated']:
        if baseline is None and git_metadata.local_dir(tree, expected['repo']) == Path(expected['repo']):
            raise Fail('isolated worker checkout mismatch: expected a registered Git worktree', 2)
        check_in.worker_tree(expected['tree'])
    observed = snapshot(args.checkout, args.scope)
    if expected != observed:
        raise Fail(check_in.mismatch(expected, observed), 2)
    if row['observed'] and row['observed'] != observed:
        raise Fail('attempt already bound to another checkout', 2)
    if baseline is not None:
        baseline.setdefault('local', local)
    return observed


def landed_without_checkout(row):
    """True when the attempt's worktree was removed after its starting commit reached origin/main (#1528).
    Never for a remote attempt: only an imported receipt verifies one."""
    expected = row['expected']
    if row.get('remote') or row.get('stage') != 'land' or os.path.exists(expected['tree']) or not expected.get('revision'):
        return False
    done = subprocess.run(['git', '--git-dir', expected['repo'], 'merge-base', '--is-ancestor',
                           expected['revision'], 'refs/remotes/origin/main'], capture_output=True,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return done.returncode == 0


def apply(rows, args, pending_warnings=None, *, ledger=None, before_start=None):
    if args.action == 'start':
        return start(rows, args, pending_warnings, ledger=ledger, before_start=before_start)
    key = args.attempt
    row = rows.get(key)
    if args.action == 'usage':
        if not row or not row.get('closed') or row['outcome'] in ('open', EXPIRED):
            raise Fail('usage recovery requires a final outcome', 2)
        record_usage(rows, row, args)
        return row
    valid_outcomes = ('open', EXPIRED) if args.action == 'close' else ('open',)
    if not row or row['outcome'] not in valid_outcomes:
        raise Fail('attempt missing or closed', 2)
    if args.action == 'reviewed':
        attempt_shortcuts.stamp_reviewed(row, now())
        return row
    if args.action == 'check':
        observed = check_checkout(row, args)
        if row['provider'] == 'codex' and not row['observed']:
            worker = codex_attempt_usage.current_worker()
            if worker:
                row['codex_worker'] = worker
        row['observed'] = observed
    else:
        if args.outcome == 'accepted' and not row['observed'] and not landed_without_checkout(row):
            raise Fail('starting checkout not verified', 2)
        stamp = now()
        if getattr(args, 'reviewed', False):
            attempt_shortcuts.stamp_reviewed(row, stamp)
        record_usage(rows, row, args)
        if args.reason:
            row['reason'] = clip(' '.join(args.reason.split()), ATTEMPT_REPORT_WIDTH)
        if row['outcome'] == EXPIRED:
            row['expired_at'] = row['closed']
        row.update(outcome=args.outcome, closed=stamp)
    return row


def dispatch_item(data, row, item_id):
    try:
        item_id = item_id if item_id is not None else int(row['task'])
    except (TypeError, ValueError):
        return None
    scope = canon(data, row['expected']['scope'])
    return next((item for item in data.get('items', ())
                 if item['id'] == item_id and item['repo'] == scope), None)


def verified_item(data, row, item_id):
    if not isinstance(data, dict):
        raise route_verification.refusal('receipt-mismatch.item', 'missing ledger for worker item')
    try:
        numeric = int(row['task'])
    except ValueError:
        numeric = None
    if numeric is not None and item_id is not None and numeric != item_id:
        raise route_verification.refusal('receipt-mismatch.item', 'numeric task and item must agree')
    item = dispatch_item(data, row, item_id)
    if item is None or type(item['id']) is not int or (item_id is not None and type(item_id) is not int):
        raise route_verification.refusal('receipt-mismatch.item', 'pass a numeric --item in the receipt scope')
    if item.get('state') == 'needs-david':
        raise route_verification.refusal('item-held', f"item #{item['id']} is needs-david")
    return item['id']


def mark_running(data, row, explicit_item):
    if row.get('kind') not in DISPATCH_KINDS:
        return
    item = dispatch_item(data, row, explicit_item)
    if item is None:
        return
    item_id = item['id']
    state = item.get('state')
    if state not in DISPATCH_STATES:
        if state:
            print(f"flowstate: item #{item_id} is {state}. Item unchanged.", file=sys.stderr)
        return
    play_gate.check_start(data, item, {}, 'running')
    item.update(state='running', updated=row['started'], acted_at=row['started'])
    row['item'] = item_id


def claim_running(data, row):
    thread = os.environ.get('T3CODE_THREAD_ID')
    if row.get('kind') not in DISPATCH_KINDS or not thread or 'item' not in row:
        return
    item = dispatch_item(data, row, row['item'])
    if item is not None and item.get('state') == 'running' and item.get('owner') != f'task:{thread}':
        item.update(owner=f'task:{thread}', updated=now())


def record_switch(data, row, args, decision):
    stamp = now()
    cause = decision['cause']
    if row['outcome'] == 'open':
        row.update(outcome='limit' if cause == 'limit' else 'failed', closed=stamp)
    row['switch_cause'] = cause
    row['switched_to'] = {field: decision[field] for field in TARGET_FIELDS}
    row['switch_reason'] = re.sub(r'\r\n?|\n', ' ', args.error[:SWITCH_REASON_LENGTH])
    if args.item is not None:
        item = next((item for item in data['items'] if str(item['id']) == args.item), None)
        if item is not None:
            item.update(note=f"fallback: {row['stage']} {row['model']} -> {decision['model']} ({cause}), once",
                        updated=stamp)


def add_routing_commands(sub, execute):
    fallback = sub.add_parser('attempt-fallback')
    fallback.set_defaults(action='fallback', func=execute)
    fallback.add_argument('attempt')
    fallback.add_argument('--error', required=True)
    fallback.add_argument('--builder-provider')
    fallback.add_argument('--item')
    recent = sub.add_parser('attempt-split')
    recent.set_defaults(action='split', func=execute)
    recent.add_argument('--hours', type=float, default=DEFAULT_HOURS)
    recent.add_argument('--review-misses', action='store_true', help='report miss rates for the #1176 trial')
    miss = sub.add_parser('attempt-review-miss')
    miss.set_defaults(action='review-miss', func=execute)
    miss.add_argument('attempt')
    miss.add_argument('--evidence', required=True, help='fix commit, issue or failing main run')


def check_rotation_before_start(data, scope, save):
    thread = os.environ.get("T3CODE_THREAD_ID", "").strip()
    if thread:
        from .lead_rotation import before_dispatch
        before_dispatch(data, canon(data, scope), thread, save)


def register(sub, locked, load, save):
    from .git_metadata_receipt import register as register_verification

    def execute(args):
        exit_code = 0
        pending_warnings = []
        with locked():
            data = load()
            rows = data.setdefault('attempts', {})
            if args.action == 'report':
                report_rows = rows
                if getattr(args, 'include_archive', False):
                    from . import ledger_compact, ledger_io
                    from .store import store_dir
                    archived = ledger_compact.load_archived_attempts(ledger_io.ledger_path(store_dir()), args.task)
                    report_rows = {**archived, **rows}
                result = summary(report_rows, args.task)
                if not args.full:
                    result = preview_summary(result)
            elif args.action == 'split':
                result = attempt_shortcuts.split_report(rows, args)
            elif args.action == 'review-miss':
                result = attempt_shortcuts.record_review_miss(rows, args.attempt, args.evidence)
                save(data)
            elif args.action == 'fallback':
                mode = worker_routing.active_mode()
                if mode == worker_routing.BUDGET:
                    result = dict(action='no-target')
                elif mode == worker_routing.PLANS:
                    # A limit marks the per-user plan, which a worker's private store does not isolate.
                    worker_routing.require_plan_caller(data, plan_routing.OUT)
                    result = plan_routing.fallback(worker_routing.plans_policy(), Path.home(), rows, args.attempt,
                                                   args.error, args.builder_provider)
                else:
                    result = decide(rows, args.attempt, args.error, args.builder_provider,
                                    reserve=mode == worker_routing.RESERVE)
                exit_code = FALLBACK_EXIT[result['action']]
                if result['action'] == 'switch':
                    record_switch(data, rows[args.attempt], args, result)
                    save(data)
            else:
                rotation_check = None
                if args.action == 'start':
                    rotation_check = lambda: check_rotation_before_start(data, args.scope, save)
                result = apply(rows, args, pending_warnings, ledger=data, before_start=rotation_check)
                if args.action == 'start':
                    mark_running(data, result, args.item)
                elif args.action == 'check':
                    claim_running(data, result)
                save(data)
        for warning in pending_warnings:
            print(warning, file=sys.stderr)
        # Aggregate reports are keyed by scope or model, so only a single receipt row is filtered.
        if getattr(args, 'compact', False):
            receipt = dict(compact_receipt(result), attempt=args.attempt)
            if args.action == 'start':
                receipt.update(scope=result['expected']['scope'], revision=result['expected']['revision'])
                if route_verification.FIELD in result:
                    receipt[route_verification.FIELD] = result[route_verification.FIELD]
                if result.get('remote'):
                    receipt['assignment'] = result['remote']['assignment']
                elif worker_check := check_in.command(args.attempt, result):
                    receipt['worker_check'] = worker_check
            print(json.dumps(receipt))
        else:
            print(json.dumps(public(result) if args.action in ROW_ACTIONS else result))
        return exit_code

    add_routing_commands(sub, execute)
    register_verification(sub)
    for action in ('start', 'check', 'close', 'report', 'reviewed', 'usage'):
        parser = sub.add_parser('attempt-' + action)
        parser.set_defaults(action=action, func=execute)
        parser.add_argument('task' if action == 'report' else 'attempt')
        if action in ('start', 'close'):
            parser.add_argument('--compact', action='store_true', help='print only the handoff fields')
        if action in ('start', 'check'):
            parser.add_argument('--checkout', required=True)
            parser.add_argument('--scope', required=True)
        if action == 'start':
            for field in ('task', 'stage', 'model', 'provider'):
                parser.add_argument('--' + field, required=True)
            parser.add_argument('--kind', choices=KINDS)
            parser.add_argument('--isolated', action='store_true')
            parser.add_argument('--base-ref', help='dispatch base for an isolated start, as given to preflight')
            parser.add_argument('--remote-environment', help='issue a remote assignment in the same atomic write')
            parser.add_argument('--brief')
            parser.add_argument('--builder-attempt', help='verified work author attempt for a reserve review or validation')
            parser.add_argument('--fable-approved', action='store_true', help='legacy flag; Fable requires an Orchestrator grant')
            parser.add_argument('--thought-level', help='record optional Gemini thought_level on the receipt')
            parser.add_argument('--reasoning-effort', help='record optional reasoningEffort on the receipt')
            parser.add_argument('--dispatch-request', help='JSON file containing the proposed T3 delegate tool input')
            parser.add_argument('--worker-host', help='expected T3 environment ID for a verified local dispatch')
            parser.add_argument('--item', type=int, help='ledger item ID (defaults to a numeric task ID)')
        elif action == 'check':
            parser.add_argument('--assigned-checkout')
        elif action == 'report':
            parser.add_argument('--full', action='store_true', help='show full receipts and reports')
            parser.add_argument('--include-archive', action='store_true', help='include rows from ledger.archive.jsonl')
        elif action == 'close':
            parser.add_argument('outcome', choices=('accepted', 'failed', 'cancelled', 'rejected', 'limit'))
            parser.add_argument('--reason', help='short cause, especially for a cancellation')
            parser.add_argument('--reviewed', action='store_true', help='stamp reviewed timestamp in the same write')
        if action in ('close', 'usage'):
            usage = parser.add_mutually_exclusive_group()
            usage.add_argument('--tokens', type=int)
            usage.add_argument('--usage-file')
