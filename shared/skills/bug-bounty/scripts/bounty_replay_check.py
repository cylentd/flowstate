"""Is this replay record evidence? Only booleans from distinct, fresh, empty-storage contexts count.

The check is structural: it proves the record is internally consistent and independent of the finder's
context id, not that the runner told the truth. A runner that measures the storage itself is the project's to supply.
"""
import bounty_constants as K


def outcome_errors(runs):
    if not all(isinstance(run, bool) for run in runs):
        return [f'non-boolean replay outcome: {runs!r}']
    return []


def provenance_errors(per_run, finder_contexts):
    marks = [item.get('provenance') or {} for item in per_run]
    ids = [mark.get(K.FINDER_CONTEXT_FIELD) for mark in marks]
    errors = []
    if not all(isinstance(item, str) and item for item in ids):
        errors.append('a run has no context id')
    elif len(set(ids)) != len(ids):
        errors.append('runs share the same context')
    elif set(ids) & set(finder_contexts):
        errors.append('the replay reused the finder context')
    if not all(mark.get('fresh') is True for mark in marks):
        errors.append('a run was not fresh')
    if not all(mark.get('storage_empty') is True for mark in marks):
        errors.append('storage was not empty at the start of a run')
    return errors


def replay_errors(record, finder_contexts=()):
    """Reasons the record cannot be trusted; empty when it is usable or when nothing was replayed."""
    runs = record.get('runs')
    if not runs:
        return []
    errors = outcome_errors(runs)
    if errors:
        return errors
    per_run = record.get('per_run')
    if not per_run:
        return ['no per-run provenance: the replay did not record where it ran']
    if len(per_run) != len(runs):
        return [f'{len(per_run)} per-run records for {len(runs)} runs']
    if [item.get('reproduced') for item in per_run] != runs:
        return ['runs and per-run results disagree']
    return provenance_errors(per_run, finder_contexts)
