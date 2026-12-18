#!/usr/bin/env python3
"""Bug Bounty CLI: replay a repro, replay it across a fix, triage findings, pick screens, check a close.

  bounty.py replay --spec S.json --url URL --out DIR [--adapter A.py]
  bounty.py history --spec S.json --worktree W --broken REV --fixed REV --server "CMD" [--port P] --out DIR
  bounty.py triage --findings F.json --replays R.json [--issues I.json] [--suppressions S.json]
                   [--lead-decisions L.json] [--check-files DIR] [--repo O/N] [--ledger L.json --run-id ID]
                   [--enforce-gate]
  bounty.py discover --project P (--url URL | --base-url URL) --out DIR [--map M.json] [--scope nightly|changed]
                     [--changed A B --dep-map M.json --critical C.json] [--max-runs N] [--max-seconds S]
                     [--max-findings N] [--max-model-cost C] [--adapter A.py]
  bounty.py impact --changed A B --dep-map M.json --critical C.json
  bounty.py can-close --issue N --retro R.json --base-dir DIR --repo GIT_CHECKOUT
  bounty.py board --owner O --number N --repos O/A O/B (--project-name NAME | --adapter FILE.py defining PROJECT_NAME)
  bounty.py board-scope [--auth-file F]

Every command prints one JSON document. replay exits 1 while the defect is present, history exits 1 on a bad
receipt (the check must fail on the broken revision and pass on the fix), triage with
--enforce-gate exits 1 while a confirmed deterministic P0/P1 is present, and board-scope exits 1 while the gh
token cannot use projects.
"""
import argparse
import importlib.util
import json
import shlex
import subprocess
import sys
from datetime import date
from functools import partial
from pathlib import Path

import bounty_constants as K
import discovery_constants as D
from bounty_board import board_contract, scope_status
from bounty_gate import gate
from bounty_impact import select
from bounty_issues import issue_commands
from bounty_ledger import load as load_ledger, record as record_ledger, save as save_ledger
from bounty_retro import prevention_errors
from bounty_triage import triage
from bounty_verify import closure_errors
from discover import discover
from history import free_port, run_project
from journey import load_map
from replay import replay


def load_json(path, default=None):
    return json.loads(Path(path).read_text()) if path else default


def load_adapter(path):
    if not path:
        return None
    spec = importlib.util.spec_from_file_location('bounty_adapter', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def adapter_hooks(adapter):
    return {'launcher': getattr(adapter, 'launcher', None), 'prepare': getattr(adapter, 'prepare', None)}


def with_viewport(spec, text):
    """The same spec at another size, under its own id; a phone-width viewport is a touch device."""
    width, height = (int(part) for part in text.split('x'))
    return {**spec, 'viewport': {'width': width, 'height': height}, 'touch': width <= D.PHONE_MAX_WIDTH,
            'id': f"{spec['id']}-{width}x{height}"}


def cmd_replay(args):
    spec = with_viewport(load_json(args.spec), args.viewport) if args.viewport else load_json(args.spec)
    url = args.url or args.base_url.rstrip('/') + '/' + spec.get('page', '')
    result = replay(spec, url, args.out, **adapter_hooks(load_adapter(args.adapter)))
    print(json.dumps(result, indent=2))
    return 0 if result['verdict'] == K.NOT_REPRODUCED else 1


def cmd_history(args):
    spec = with_viewport(load_json(args.spec), args.viewport) if args.viewport else load_json(args.spec)
    replay_fn = partial(replay, **adapter_hooks(load_adapter(args.adapter)))
    port = args.port or free_port()  # a fixed port may already belong to someone else's server
    receipt = run_project(spec, {'broken': args.broken, 'fixed': args.fixed}, args.worktree, shlex.split(args.server), port,
                          replay_fn, args.out)
    problems = prevention_errors(receipt)
    summary = {**receipt, 'problems': problems}
    (Path(args.out) / D.PREVENTION_FILE).write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))
    return 1 if problems else 0


def cmd_triage(args):
    today = date.fromisoformat(args.today) if args.today else date.today()
    if args.ledger and not args.run_id:
        print('triage --ledger needs --run-id so a re-run cannot count a finder twice', file=sys.stderr)
        return K.USAGE_EXIT
    result = triage(load_json(args.findings), load_json(args.replays, {}), load_json(args.issues, {}),
                    load_json(args.suppressions, []), today, load_json(args.lead_decisions, {}), args.check_files)
    result['gate'] = gate(result)
    if args.repo:
        for decision in result['decisions']:
            decision['commands'] = issue_commands(decision, args.repo) if decision['action'] != K.REJECTED else []
    if args.ledger:
        save_ledger(args.ledger, record_ledger(load_ledger(args.ledger), result, args.run_id, today))
    print(json.dumps(result, indent=2))
    return 1 if args.enforce_gate and result['gate']['blocked'] else 0


def cmd_discover(args):
    loaded = load_map(load_json(args.map), args.project, args.page, D.DEFAULT_VIEWPORTS)
    limits = {key: getattr(args, key) for key in K.BUDGET_KEYS if getattr(args, key) is not None}
    url = args.url or args.base_url.rstrip('/') + '/' + loaded['map'].get('page', '')
    found = discover(loaded['map'], url, args.out, args.scope, args.changed, load_json(args.dep_map, {}), load_json(args.critical, []),
                     limits, **adapter_hooks(load_adapter(args.adapter)))
    out = Path(args.out)
    for name in ('findings', 'replays', 'coverage'):
        (out / f'{name}{K.RECEIPT_SUFFIX}').write_text(json.dumps(found[name], indent=2))
    print(json.dumps({'findings': len(found['findings']), 'map_errors': loaded['errors'], 'coverage': found['coverage']['totals']}))
    return 0


def cmd_impact(args):
    result = select(args.changed, load_json(args.dep_map, {}), load_json(args.critical, []), args.max_runs)
    print(json.dumps(result, indent=2))
    return 0


def cmd_can_close(args):
    problems = closure_errors(args.issue, load_json(args.retro), args.base_dir, args.repo)
    print(json.dumps({'issue': args.issue, 'problems': problems}))
    return 1 if problems else 0


def cmd_board(args):
    name = args.project_name or getattr(load_adapter(args.adapter), 'PROJECT_NAME', None)
    try:
        contract = board_contract(args.owner, args.number, args.repos, name)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    print(json.dumps(contract, indent=2))
    return 0


def cmd_board_scope(args):
    if args.auth_file:
        text = Path(args.auth_file).read_text()
    else:
        done = subprocess.run(['gh', 'auth', 'status'], capture_output=True, text=True)
        text = done.stdout + done.stderr
    status = scope_status(text)
    print(json.dumps(status))
    return 0 if status['ok'] else 1


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    rep = sub.add_parser('replay')
    rep.add_argument('--spec', required=True)
    rep.add_argument('--url')
    rep.add_argument('--base-url')
    rep.add_argument('--out', required=True)
    rep.add_argument('--viewport', help='WxH, replaces the spec viewport, e.g. 1500x920')
    rep.add_argument('--adapter')
    rep.set_defaults(run=cmd_replay)
    his = sub.add_parser('history')
    his.add_argument('--spec', required=True)
    his.add_argument('--worktree', required=True)
    his.add_argument('--broken', required=True)
    his.add_argument('--fixed')
    his.add_argument('--server', required=True, help='dev server command as one quoted string; {port} is replaced')
    his.add_argument('--port', type=int, help='default: a free port, never one another server already answers on')
    his.add_argument('--out', required=True)
    his.add_argument('--viewport', help='WxH, replaces the spec viewport')
    his.add_argument('--adapter')
    his.set_defaults(run=cmd_history)
    tri = sub.add_parser('triage')
    tri.add_argument('--findings', required=True)
    tri.add_argument('--replays', required=True)
    tri.add_argument('--issues')
    tri.add_argument('--suppressions')
    tri.add_argument('--today')
    tri.add_argument('--lead-decisions', help='JSON {fingerprint: {priority, decided_by: lead, reason}}; the only way a priority changes')
    tri.add_argument('--check-files', help='folder the finding capture and clip paths must exist in')
    tri.add_argument('--repo', help='owner/name: add the gh calls each decision needs (printed, never run)')
    tri.add_argument('--ledger', help='JSON file of per-finder counts and rejections, kept across runs')
    tri.add_argument('--run-id', help='names this run so the ledger counts it once')
    tri.add_argument('--enforce-gate', action='store_true', help='exit 1 while a confirmed deterministic P0/P1 is present')
    tri.set_defaults(run=cmd_triage)
    dis = sub.add_parser('discover')
    dis.add_argument('--map', help='journey map JSON; without one, the provisional first-visit journey runs')
    dis.add_argument('--project', required=True)
    dis.add_argument('--page', default='')
    dis.add_argument('--url')
    dis.add_argument('--base-url')
    dis.add_argument('--out', required=True)
    dis.add_argument('--scope', choices=(D.JOURNEY_SCOPE_NIGHTLY, D.JOURNEY_SCOPE_CHANGED), default=D.JOURNEY_SCOPE_NIGHTLY)
    dis.add_argument('--changed', nargs='*', default=[])
    dis.add_argument('--dep-map')
    dis.add_argument('--critical')
    dis.add_argument('--max-runs', type=int, dest='max_runs')
    dis.add_argument('--max-seconds', type=float, dest='max_seconds')
    dis.add_argument('--max-findings', type=int, dest='max_findings')
    dis.add_argument('--max-model-cost', type=float, dest='max_model_cost')
    dis.add_argument('--adapter')
    dis.set_defaults(run=cmd_discover)
    imp = sub.add_parser('impact')
    imp.add_argument('--changed', nargs='+', required=True)
    imp.add_argument('--dep-map')
    imp.add_argument('--critical')
    imp.add_argument('--max-runs', type=int, default=K.CRITICAL_RUNS_MAX)
    imp.set_defaults(run=cmd_impact)
    close = sub.add_parser('can-close')
    close.add_argument('--issue', type=int, required=True)
    close.add_argument('--retro', required=True)
    close.add_argument('--base-dir', required=True, help='folder holding the prevention receipt the retro names')
    close.add_argument('--repo', required=True, help='git checkout where the two revisions resolve')
    close.set_defaults(run=cmd_can_close)
    board = sub.add_parser('board')
    board.add_argument('--owner', required=True)
    board.add_argument('--number', type=int, required=True)
    board.add_argument('--repos', nargs='+', required=True)
    board.add_argument('--project-name', help='the board title; else PROJECT_NAME from --adapter')
    board.add_argument('--adapter')
    board.set_defaults(run=cmd_board)
    scope = sub.add_parser('board-scope')
    scope.add_argument('--auth-file', help='read this text instead of running `gh auth status`')
    scope.set_defaults(run=cmd_board_scope)
    return parser


if __name__ == '__main__':
    args = build_parser().parse_args()
    sys.exit(args.run(args))
