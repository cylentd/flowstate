"""Suppressions: a reason, an expiry and a reviewer who is not the owner. An invalid one suppresses nothing."""
from datetime import date, timedelta

import bounty_constants as K


def suppression_errors(entry, today):
    errors = [f'missing {name}' for name in K.SUPPRESSION_FIELDS if not entry.get(name)]
    if errors:
        return errors
    expires = date.fromisoformat(entry['expires'])
    if expires < today:
        errors.append(f"expired on {entry['expires']}")
    if expires > today + timedelta(days=K.SUPPRESSION_MAX_DAYS):
        errors.append(f'expiry more than {K.SUPPRESSION_MAX_DAYS} days out')
    if entry['reviewed_by'] == entry['owner']:
        errors.append('reviewer is the owner')
    return errors


def split_suppressions(entries, today):
    """(valid suppressions by fingerprint, one error line per invalid entry)."""
    valid, problems = {}, []
    for entry in entries:
        errors = suppression_errors(entry, today)
        if errors:
            problems.append(f"suppression {entry.get('fingerprint', '?')}: {', '.join(errors)}")
        else:
            valid[entry['fingerprint']] = entry
    return valid, problems
