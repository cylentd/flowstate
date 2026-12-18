"""Builders the tests share. Not part of the skill's runtime."""
import copy


def provenance(index, **over):
    """One replay run's provenance, as the runner writes it."""
    return {'context_id': f'replay-ctx-{index}', 'fresh': True, 'storage_empty': True, **over}


def replay_record(runs, start=0, **over):
    """A replay result as the replay record format triage reads: booleans in `runs`, one `per_run` entry with provenance each.

    `start` offsets the context ids so two replays in one test never share a context.
    """
    per_run = [{'run': index, 'reproduced': value, 'facts': {}, 'duration_s': 1.5, 'provenance': provenance(start + index)}
               for index, value in enumerate(runs)]
    return {'runs': list(runs), 'per_run': per_run, **over}


def edit_provenance(record, index, **over):
    """A copy of `record` with one run's provenance changed."""
    changed = copy.deepcopy(record)
    changed['per_run'][index]['provenance'].update(over)
    return changed


def open_issue(number=23, **over):
    """An existing GitHub issue as triage is told about it."""
    return {'number': number, 'state': 'open', 'priority': 'P1', 'confidence': 'confirmed', **over}
