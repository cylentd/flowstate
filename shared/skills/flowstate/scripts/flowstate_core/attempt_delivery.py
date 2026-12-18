"""A worker's report on its open or expired attempt receipt (#1037, #1183).

A Lead may rotate while a worker runs, so the report goes into the ledger.
Takeover lists reports on open or expired receipts, and attempt-report shows the attempt history.
"""
import json
import os
from pathlib import Path

from . import codex_attempt_usage, git_metadata, worker_routing
from .aliases import canon
from .attempt_receipts import BASELINE_FIELD, EXPIRED, now, public, refuse_remote, snapshot
from .conductor_registry import Fail, with_fix

# #1003 S5 plan: a delivered report is clipped to 15 lines, the cap worker briefs already set.
REPORT_MAX_LINES = 15
DELIVERY_HELP = 'a worker writes its report onto its open or expired attempt receipt'
# #1038: what the worker does next after each refusal.
REPORT_HINT = 'point --report at a readable report file'
ATTEMPT_HINT = 'use the attempt ID from your brief, or send the report to the dispatching thread'
UNCHECKED_HINT = 'run attempt-check in the worker checkout, then deliver again'
CHECKOUT_HINT = 'pass --checkout the folder you work in'
FOREIGN_HINT = 'pass --checkout the folder attempt-check ran in for this attempt'
REPEAT_HINT = 'send the correction to the dispatching thread'


def read_report(path):
    try:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError as err:
        raise with_fix(f'cannot read report: {err}', REPORT_HINT) from err
    return '\n'.join(text.splitlines()[:REPORT_MAX_LINES])


def worker_snapshot(checkout, scope):
    try:
        return snapshot(checkout, scope)
    except Fail as err:
        raise with_fix(err, CHECKOUT_HINT, err.code) from err


def deliver(rows, attempt, report, checkout, thread):
    """Only the worker whose checkout attempt-check verified may report, and only once."""
    row = rows.get(attempt)
    if not row or row['outcome'] not in ('open', EXPIRED):
        raise with_fix('attempt missing or closed', ATTEMPT_HINT)
    refuse_remote(row)
    observed = row.get('observed')
    if not observed:
        raise with_fix('attempt has no verified checkout; run attempt-check first', UNCHECKED_HINT)
    if BASELINE_FIELD in row:
        if not Path(checkout).is_dir():
            raise with_fix('cannot identify worker checkout', CHECKOUT_HINT)
        try:
            tree = git_metadata.bound_tree(checkout, observed['tree'])
        except Fail:
            raise with_fix('--checkout is not the checkout attempt-check verified for this attempt', FOREIGN_HINT) from None
        git_metadata.verify_baseline(row[BASELINE_FIELD], tree, observed)
    here = worker_snapshot(checkout, observed['scope'])
    if attempt == worker_routing.NEON_REVIEW_ATTEMPT:
        worker_routing.check_neon_reviewer(row, thread)
        if here != observed or not worker_routing.clean_candidate_branch(checkout):
            raise with_fix('the reviewed checkout must match the clean pinned revision', CHECKOUT_HINT)
    # Revision is not compared: a worker commits after attempt-check.
    if (here['repo'], here['tree']) != (observed['repo'], observed['tree']):
        raise with_fix('--checkout is not the checkout attempt-check verified for this attempt', FOREIGN_HINT)
    if row.get('report') is not None:
        raise with_fix('attempt already delivered; the first report is kept', REPEAT_HINT)
    worker = row.get('codex_worker')
    if worker and worker['thread'] == thread and codex_attempt_usage.current_worker() == worker:
        row['codex_delivery'] = True
    row.update(report=report, delivered=now(), delivered_thread=thread)
    return row


def delivered_lines(data, repo):
    """One line for each delivered attempt on this key that nobody has closed."""
    lines = []
    for attempt, row in (data.get('attempts') or {}).items():
        if row['outcome'] not in ('open', EXPIRED) or not row.get('delivered'):
            continue
        if canon(data, row['expected']['scope']) != repo:
            continue
        first = next(iter(row['report'].splitlines()), '')
        lines.append(f"{attempt} task={row['task']} {row['stage']}: {first}")
    return lines


def register(sub, locked, load, save):
    def execute(args):
        report = read_report(args.report)
        with locked():
            data = load()
            thread = os.environ.get('T3CODE_THREAD_ID', '')
            row = deliver(data.get('attempts') or {}, args.attempt, report, args.checkout, thread)
            save(data)
        print(json.dumps(public(row)))

    parser = sub.add_parser('attempt-deliver', help=DELIVERY_HELP)
    parser.add_argument('attempt')
    parser.add_argument('--checkout', required=True, help='the worker checkout attempt-check verified')
    parser.add_argument('--report', required=True, help='a text file; the first 15 lines are kept')
    parser.set_defaults(func=execute)
