#!/usr/bin/env python3
"""Bug Bounty CLI: triage findings.

  bounty.py triage --findings F.json --replays R.json [--issues I.json] [--suppressions S.json]
                   [--lead-decisions L.json] [--check-files DIR] [--repo O/N] [--ledger L.json --run-id ID]
                   [--enforce-gate]

Every command prints one JSON document. Triage with --enforce-gate exits 1 while a confirmed deterministic
P0/P1 is present.
"""
import argparse
import json
import sys
from datetime import date
from pathlib import Path

import bounty_constants as K
from bounty_gate import gate
from bounty_issues import issue_commands
from bounty_ledger import load as load_ledger, record as record_ledger, save as save_ledger
from bounty_triage import triage


def load_json(path, default=None):
    return json.loads(Path(path).read_text()) if path else default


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
    return parser


if __name__ == '__main__':
    args = build_parser().parse_args()
    sys.exit(args.run(args))
