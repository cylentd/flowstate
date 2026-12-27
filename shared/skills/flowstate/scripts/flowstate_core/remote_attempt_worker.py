"""The remote worker's half (#1734): prove the starting checkout, then return one receipt.

These commands never read or write a ledger. Their only state is in the folder the worker names with
--store, outside the checkout: one check-in file per assignment, and one claim file once delivered.
Both refusals hold for that store only; the single import on the PC is the authority.
"""
import json
import os
from pathlib import Path

from . import check_in, git_metadata, remote_attempt
from .attempt_delivery import REPORT_MAX_LINES
from .attempt_receipts import snapshot
from .conductor_registry import Fail

COMMANDS = ('attempt-remote-check', 'attempt-remote-deliver')  # flowstate.py skips ledger follow-ups for these
ALREADY_DELIVERED = 'already delivered; send a correction to the dispatching thread'


def current_worker_thread():
    thread = os.environ.get('T3CODE_THREAD_ID', '').strip()
    if not remote_attempt.worker_thread_shape(thread):
        raise Fail('no supported T3 thread ID; run this from the delegated worker session', 2)
    return thread


def state_file(args, assignment):
    store = Path(args.store).resolve()
    tree = snapshot(args.checkout, assignment['scope'])['tree']
    if Path(git_metadata.canonical(store)).is_relative_to(tree):
        raise Fail('--store must be a private folder outside the checkout', 2)
    return store / f'{assignment["correlation"]}.json'


def starting_checkout(assignment, args):
    if not Path(args.assigned_checkout).is_absolute():
        raise Fail('--assigned-checkout must be the absolute path the host assigned', 2)
    here = snapshot(args.checkout, assignment['scope'])
    if here['tree'] != git_metadata.canonical(args.assigned_checkout):
        raise Fail('this is not the assigned checkout; stop before work', 2)
    if git_metadata.local_dir(here['tree'], here['repo']) == Path(here['repo']):
        raise Fail('remote work needs a registered Git worktree, not the main checkout', 2)
    check_in.worker_tree(here['tree'])
    if remote_attempt.repo_roots(args.checkout, here['revision']) != assignment['repo_roots']:
        raise Fail('this checkout belongs to another repository; stop before work', 2)
    if here['revision'] != assignment['revision']:
        raise Fail('HEAD is not the assigned starting revision; stop before work', 2)
    return here


def check(args):
    assignment = remote_attempt.read_assignment(args.assignment)
    thread = current_worker_thread()
    if args.scope != assignment['scope']:
        raise Fail('the assignment scope differs from --scope in the brief; stop before work', 2)
    path = state_file(args, assignment)
    here = starting_checkout(assignment, args)
    # 'checkout' keeps the host's spelling, which the PC compares exactly; 'tree' is for local Git checks.
    state = dict(assignment=assignment, thread=thread, checkout=args.assigned_checkout, tree=here['tree'],
                 repo=here['repo'])
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('x', encoding='utf-8') as stream:
            json.dump(state, stream)
    except FileExistsError:
        raise Fail('this assignment was already checked in; a replay is refused', 2) from None
    except OSError as err:
        raise Fail(f'cannot write the remote attempt store: {err}', 1) from err
    print(json.dumps(dict(attempt=assignment['attempt'], checkout=here['tree'], revision=here['revision'])))


def checked_state(path, assignment):
    try:
        state = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise Fail('no starting check for this assignment; run attempt-remote-check first', 2) from None
    except (OSError, ValueError) as err:
        raise Fail(f'cannot read the remote attempt store: {err}', 1) from err
    if state['assignment'] != assignment:
        raise Fail('the assignment changed after the starting check', 2)
    return state


def delivery_head(state, args):
    here = snapshot(args.checkout, state['assignment']['scope'])
    if (here['tree'], here['repo']) != (state['tree'], state['repo']):
        raise Fail('--checkout is not the checkout attempt-remote-check verified', 2)
    if not remote_attempt.contains(args.checkout, state['assignment']['revision'], here['revision']):
        raise Fail('HEAD does not contain the starting revision; report this to the Lead', 2)
    return here['revision']


def read_remote_report(path):
    try:
        text = Path(path).read_text(encoding='utf-8-sig')
    except UnicodeDecodeError as err:
        raise Fail(f'report is not UTF-8 text: {err.reason}', 2) from err
    except OSError as err:
        raise Fail(f'cannot read report: {err}', 2) from err
    return '\n'.join(text.splitlines()[:REPORT_MAX_LINES])


def claim_delivery(claim):
    """Exclusive create: of two concurrent deliveries from one store, only one gets to print."""
    try:
        claim.open('x').close()
    except FileExistsError:
        raise Fail(ALREADY_DELIVERED, 2) from None
    except OSError as err:
        raise Fail(f'cannot write the remote attempt store: {err}', 1) from err


def deliver(args):
    assignment = remote_attempt.read_assignment(args.assignment)
    path = state_file(args, assignment)
    state = checked_state(path, assignment)
    thread = current_worker_thread()
    if state['thread'] != thread:
        raise Fail('the starting check ran in another thread', 2)
    claim = path.with_suffix('.delivered')
    if claim.exists():
        raise Fail(ALREADY_DELIVERED, 2)
    head = delivery_head(state, args)
    report = read_remote_report(args.report)
    remote_attempt.check_report(report)
    line = remote_attempt.wire_receipt(
        dict(assignment, thread=thread, checkout=state['checkout'], head=head, report=report))
    claim_delivery(claim)  # Last, so a refused report leaves the delivery available.
    print(line)


def register(sub):
    for name, action in (('check', check), ('deliver', deliver)):
        parser = sub.add_parser('attempt-remote-' + name, help=f'remote worker: {name} (no ledger)')
        parser.add_argument('--assignment', required=True, help='the assignment JSON from the brief, saved to a file')
        parser.add_argument('--store', required=True, help='a private folder outside the checkout')
        parser.add_argument('--checkout', required=True)
        if name == 'check':
            parser.add_argument('--assigned-checkout', required=True, help="the host's worktree assignment")
            parser.add_argument('--scope', required=True, help="the scope named in the Lead's brief")
        else:
            parser.add_argument('--report', required=True, help='a text file; the first 15 lines are kept')
        parser.set_defaults(func=action)
