#!/usr/bin/env python3
"""Bug Bounty CLI: triage findings, pick screens, check a close.

  bounty.py triage --findings F.json --replays R.json [--issues I.json] [--suppressions S.json]
                   [--lead-decisions L.json] [--check-files DIR] [--repo O/N] [--ledger L.json --run-id ID]
                   [--enforce-gate]
  bounty.py impact --changed A B --dep-map M.json --critical C.json
  bounty.py can-close --issue N --retro R.json --base-dir DIR --repo GIT_CHECKOUT
  bounty.py board --owner O --number N --repos O/A O/B (--project-name NAME | --adapter FILE.py defining PROJECT_NAME)
  bounty.py board-scope [--auth-file F]

Every command prints one JSON document. Triage with --enforce-gate exits 1 while a confirmed deterministic
P0/P1 is present, and board-scope exits 1 while the gh token cannot use projects.
"""
import argparse
import importlib.util
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import bounty_constants as K
from bounty_board import board_contract, scope_status
from bounty_gate import gate
from bounty_impact import select
from bounty_issues import issue_commands
from bounty_ledger import load as load_ledger, record as record_ledger, save as save_ledger
from bounty_triage import triage
from bounty_verify import closure_errors


def load_json(path, default=None):
    return json.loads(Path(path).read_text()) if path else default


def load_adapter(path):
    if not path:
        return None
    spec = importlib.util.spec_from_file_location('bounty_adapter', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
