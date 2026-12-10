"""Per-attempt usage and starting checkout evidence in the conductor ledger."""
import json
import os
import re
from pathlib import Path
import subprocess
import time
from datetime import datetime, timezone

from .conductor_registry import Fail
from .attempt_usage import read_usage
from .model_fallback import DEFAULT_HOURS, KINDS, SECONDS_PER_HOUR, decide, logical_stage, provider_fallback_enabled, split
from .store import read_user_config

SWITCH_REASON_LENGTH = 120  # Keep the stored error excerpt short.
FALLBACK_EXIT = {'switch': 0, 'unknown': 2, 'not-limit': 2, 'already-switched': 3, 'no-target': 4, 'off': 4}  # CLI contract
TARGET_FIELDS = ('provider', 'providerInstanceId', 'model')


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def snapshot(checkout, scope):
    def git(*args):
        result = subprocess.run(['git', '-C', checkout, 'rev-parse', *args], capture_output=True, text=True)
        if result.returncode:
            raise Fail('cannot identify worker checkout: ' + result.stderr.strip(), 2)
        return result.stdout.strip()

    def canonical(path):
        return os.path.normcase(str(Path(path).resolve()))

    return dict(repo=canonical(git('--path-format=absolute', '--git-common-dir')),
                tree=canonical(git('--show-toplevel')), revision=git('HEAD'), scope=scope)


def summary(attempts, task):
    rows = [dict(attempt=key, **row) for key, row in attempts.items() if row['task'] == task]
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


def start(rows, args):
    if args.attempt in rows:
        raise Fail('attempt ID already exists', 2)
    kind = args.kind or (args.stage if args.stage in KINDS else 'other')
    row = dict(task=args.task, stage=args.stage, kind=kind, provider=args.provider, model=args.model,
               expected=snapshot(args.checkout, args.scope), isolated=args.isolated,
               observed=None, outcome='open', tokens=None, started=now())
    slot = logical_stage(row)
    for attempt, prior in rows.items():
        if prior['outcome'] == 'open' and logical_stage(prior) == slot:
            raise Fail(f'logical attempt already open: {attempt}; verify and close before retry', 2)
    rows[args.attempt] = row
    return row


def apply(rows, args):
    if args.action == 'start':
        return start(rows, args)
    key = args.attempt
    row = rows.get(key)
    if not row or row['outcome'] != 'open':
        raise Fail('attempt missing or closed', 2)
    if args.action == 'check':
        observed = snapshot(args.checkout, args.scope)
        expected = row['expected'].copy()
        if row['isolated']:
            if not args.assigned_checkout:
                raise Fail('isolated worker requires assigned checkout', 2)
            assigned = os.path.normcase(str(Path(args.assigned_checkout).resolve()))
            if assigned == expected['tree']:
                raise Fail('isolated worker checkout mismatch', 2)
            expected['tree'] = assigned
        if expected != observed:
            raise Fail('worker checkout mismatch; stop before work', 2)
        if row['observed'] and row['observed'] != observed:
            raise Fail('attempt already bound to another checkout', 2)
        row['observed'] = observed
    else:
        if args.outcome == 'accepted' and not row['observed']:
            raise Fail('starting checkout not verified', 2)
        if args.tokens is not None and args.tokens < 0:
            raise Fail('negative token count', 2)
        if args.usage_file:
            row['usage'], args.tokens = read_usage(row['provider'], args.usage_file)
        row.update(outcome=args.outcome, tokens=args.tokens, closed=now())
    return row


def record_switch(data, row, args, decision):
    stamp = now()
    if row['outcome'] == 'open':
        row.update(outcome='limit', closed=stamp)
    row['switched_to'] = {field: decision[field] for field in TARGET_FIELDS}
    row['switch_reason'] = re.sub(r'\r\n?|\n', ' ', args.error[:SWITCH_REASON_LENGTH])
    if args.item is not None:
        item = next((item for item in data['items'] if str(item['id']) == args.item), None)
        if item is not None:
            item.update(note=f"fallback: {row['stage']} {row['model']} -> {decision['model']} (limit), once",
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


def register(sub, locked, load, save):
    def execute(args):
        exit_code = 0
        with locked():
            data = load()
            rows = data.setdefault('attempts', {})
            if args.action == 'report':
                result = summary(rows, args.task)
            elif args.action == 'split':
                result = split(rows, time.time() - args.hours * SECONDS_PER_HOUR)
            elif args.action == 'fallback':
                try:
                    enabled = provider_fallback_enabled(read_user_config(Path(os.path.expanduser('~'))))
                except ValueError as err:
                    raise Fail(str(err), 2) from err
                result = decide(rows, args.attempt, args.error, args.builder_provider, enabled)
                exit_code = FALLBACK_EXIT[result['action']]
                if result['action'] == 'switch':
                    record_switch(data, rows[args.attempt], args, result)
                    save(data)
            else:
                result = apply(rows, args)
                save(data)
        print(json.dumps(result))
        return exit_code

    add_routing_commands(sub, execute)
    for action in ('start', 'check', 'close', 'report'):
        parser = sub.add_parser('attempt-' + action)
        parser.set_defaults(action=action, func=execute)
        parser.add_argument('task' if action == 'report' else 'attempt')
        if action in ('start', 'check'):
            parser.add_argument('--checkout', required=True)
            parser.add_argument('--scope', required=True)
        if action == 'start':
            for field in ('task', 'stage', 'model', 'provider'):
                parser.add_argument('--' + field, required=True)
            parser.add_argument('--kind', choices=KINDS)
            parser.add_argument('--isolated', action='store_true')
        elif action == 'check':
            parser.add_argument('--assigned-checkout')
        elif action == 'close':
            parser.add_argument('outcome', choices=('accepted', 'failed', 'cancelled', 'rejected', 'limit'))
            usage = parser.add_mutually_exclusive_group()
            usage.add_argument('--tokens', type=int)
            usage.add_argument('--usage-file')
