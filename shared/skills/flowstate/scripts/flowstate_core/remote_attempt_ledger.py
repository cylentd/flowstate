"""The PC half of a remote attempt (#1734): issue one assignment, import one receipt.

Import fills only what a local check-in and delivery would have: observed, report and delivery
thread. Outcome, review and close stay with the ordinary commands. The imported checkout carries no
repository path, so nothing can treat it as a verified PC checkout.
"""
import json
import os
import secrets
from datetime import datetime, timedelta, timezone

from . import attempt_shortcuts, remote_attempt, worker_fleet
from .attempt_receipts import BASELINE_FIELD, expiry_due, now, started_at
from .conductor_registry import Fail
from .constants import ATTEMPT_EXPIRY_HOURS, REMOTE_CORRELATION_BYTES


def open_row(rows, attempt):
    row = rows.get(attempt)
    if not row or row['outcome'] != 'open':
        raise Fail('attempt missing or closed', 2)
    current = datetime.now(timezone.utc)
    remote = row.get('remote')
    # An undelivered remote row ends where its assignment does, the instant the worker refuses it too.
    if (remote and not row.get('delivered') and remote_attempt.expired(remote['assignment']['expires'], current)
            or expiry_due(row, current)):
        raise Fail('attempt expired; start a new attempt', 2)
    return row


def assign(rows, attempt, environment):
    row = open_row(rows, attempt)
    if not row['isolated']:
        raise Fail('a remote assignment needs an ordinary attempt started with --isolated', 2)
    if row.get('remote') or row['observed'] or row.get('delivered'):
        raise Fail('attempt already assigned or checked in', 2)
    if not environment.strip():
        raise Fail('--environment is empty', 2)
    worker_fleet.require_slot({key: other for key, other in rows.items() if key != attempt}, environment)
    expected = row['expected']
    expires = started_at(row) + timedelta(hours=ATTEMPT_EXPIRY_HOURS)
    assignment = dict(version=remote_attempt.VERSION, attempt=attempt, scope=expected['scope'],
                      repo_roots=remote_attempt.repo_roots(expected['tree'], expected['revision']),
                      revision=expected['revision'], environment=environment,
                      correlation=secrets.token_hex(REMOTE_CORRELATION_BYTES),
                      expires=expires.isoformat(timespec='seconds').replace('+00:00', 'Z'))
    requester = os.environ.get('T3CODE_THREAD_ID', '').strip()
    row['remote'] = dict(assignment=assignment, requester=requester)
    row.pop(BASELINE_FIELD, None)  # A PC checkout baseline says nothing about the remote worker.
    return assignment


def check_match(assignment, receipt, args):
    """The receipt must echo the assignment, and agree with what the Lead read from T3."""
    wrong = [key for key, value in assignment.items() if receipt[key] != value]
    if wrong:
        raise Fail(f'receipt does not match the assignment: {", ".join(wrong)}', 2)
    trusted = (('environment', args.environment == assignment['environment']),
               ('thread', args.thread == receipt['thread']),
               ('checkout', remote_attempt.same_checkout(args.checkout_path, receipt['checkout'])))
    for name, matches in trusted:
        if not matches:
            raise Fail(f'receipt {name} differs from the trusted value the Lead supplied', 2)
    if not remote_attempt.worker_thread_shape(args.thread):
        raise Fail('--thread is not a delegated worker thread; pass the delegated task thread from T3', 2)


def check_delegator(remote, args):
    if not remote_attempt.needs_delegator(args.thread):
        return
    requester = remote.get('requester')
    if not requester:
        raise Fail('this assignment has no recorded requester; start a new attempt from the Lead thread', 2)
    if args.delegated_from != requester:
        raise Fail('--delegated-from must match the recorded requester; read delegatedFrom.threadId in T3 thread metadata', 2)


def import_receipt(rows, args):
    receipt = remote_attempt.read_receipt(args.receipt)
    row = open_row(rows, args.attempt)
    if not row.get('remote'):
        raise Fail('attempt is not remote; local attempts use attempt-check and attempt-deliver', 2)
    if row['observed'] or row.get('delivered'):
        raise Fail('receipt already imported', 2)
    assignment = row['remote']['assignment']
    check_match(assignment, receipt, args)
    check_delegator(row['remote'], args)
    row['observed'] = dict(scope=assignment['scope'], revision=assignment['revision'], tree=receipt['checkout'],
                           environment=assignment['environment'], thread=receipt['thread'])
    row['remote']['head'] = receipt['head']
    row.update(report=receipt['report'], delivered=now(), delivered_thread=receipt['thread'])
    return row


def register(sub, locked, load, save):
    def execute(args):
        with locked():
            data = load()
            rows = data.get('attempts') or {}
            if args.command == 'attempt-remote-assign':
                result = assign(rows, args.attempt, args.environment)
            else:
                row = import_receipt(rows, args)
                stamp = now()
                if args.reviewed:
                    attempt_shortcuts.stamp_reviewed(row, stamp)
                if args.close:
                    row.update(outcome=args.close, closed=stamp)
                result = dict(attempt=args.attempt, delivered=row['delivered'], head=row['remote']['head'])
                if row.get('reviewed'):
                    result['reviewed'] = row['reviewed']
                if args.close:
                    result['outcome'] = row['outcome']
            save(data)
        print(json.dumps(result))

    issue = sub.add_parser('attempt-remote-assign', help='PC: issue the assignment for a remote worker')
    issue.add_argument('attempt')
    issue.add_argument('--environment', required=True, help='the T3 environment ID the worker is sent to')
    take = sub.add_parser('attempt-remote-import', help="PC: record a remote worker's receipt")
    take.add_argument('attempt')
    take.add_argument('--receipt', required=True, help='the receipt JSON from the completion, saved to a file')
    take.add_argument('--environment', required=True, help='from the T3 environment list, not from the receipt')
    take.add_argument('--thread', required=True, help='the delegated thread ID from T3, not from the receipt')
    take.add_argument('--checkout-path', required=True, help="that thread's worktree path from T3 metadata")
    take.add_argument('--delegated-from', help="required for mcp:launch: and plain mcp:<uuid> threads: the worker's delegatedFrom.threadId from T3")
    take.add_argument('--reviewed', action='store_true', help='record first review timestamp in the same write')
    take.add_argument('--close', choices=('accepted', 'failed', 'cancelled', 'rejected', 'limit'),
                      help='close the imported attempt in the same atomic write')
    for parser in (issue, take):
        parser.set_defaults(func=execute)
