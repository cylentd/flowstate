"""The ledger: rejections and per-finder counters kept across triage runs, in one JSON file.

A run id makes recording idempotent: triage can be re-run on the same batch without double counting.
"""
import json
import os
from pathlib import Path

import bounty_constants as K

UNKNOWN_FINDER = 'unknown'
ACTION_COUNTER = {K.FILE: 'filed', K.DUPLICATE: 'duplicate', K.REOPEN: 'reopened', K.SUPPRESSED: 'suppressed',
                  K.DROPPED: 'dropped', K.REJECTED: 'rejected'}


def empty():
    return {'version': K.LEDGER_VERSION, 'runs': [], 'finders': {}, 'rejections': []}


def load(path):
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else empty()


def save(path, ledger):
    """Write whole or not at all: a half-written ledger would lose every earlier count."""
    path = Path(path)
    temporary = path.with_name(f'{path.name}.tmp')
    temporary.write_text(json.dumps(ledger, indent=2, sort_keys=True))
    os.replace(temporary, path)


def counters_for(decision):
    names = ['submitted']
    if decision['action'] in ACTION_COUNTER:
        names.append(ACTION_COUNTER[decision['action']])
    if decision.get('confidence') == K.CONFIRMED:
        names.append('confirmed')
    if decision.get('verdict') == K.INVALID:
        names.append('invalid')
    if decision.get('verdict') in (K.REPRODUCED, K.NOT_REPRODUCED):
        names.append('replayed')
    if decision.get('verdict') == K.NOT_REPRODUCED:
        names.append('not_reproduced')
    return names


def record(ledger, triaged, run_id, today):
    """A new ledger with this run's counts and rejections added. A run id already seen changes nothing."""
    if run_id in ledger['runs']:
        return ledger
    finders = {name: dict(row) for name, row in ledger['finders'].items()}
    rejections = list(ledger['rejections'])
    for decision in triaged['decisions']:
        for name in decision.get('finders') or [decision.get('finder')]:
            row = finders.setdefault(name or UNKNOWN_FINDER, dict.fromkeys(K.FINDER_COUNTERS, 0))
            for counter in counters_for(decision):
                row[counter] += 1
        if decision['action'] == K.REJECTED:
            rejections.append({'run_id': run_id, 'date': today.isoformat(), 'fingerprint': decision['fingerprint'],
                               'finder': decision.get('finder'), 'title': decision.get('title'), 'reasons': decision['reasons']})
    return {**ledger, 'runs': [*ledger['runs'], run_id], 'finders': finders, 'rejections': rejections}
