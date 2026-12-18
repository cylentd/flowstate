"""Impact selection from a dependency map, and per-run cost budgets. Never the full suite.

`dep_map` maps a screen id to the files that own it; an entry ending in `/` is a folder. The project builds the map
from its own import graph on the base branch, so a branch cannot hide a screen by editing its own imports.
"""
import bounty_constants as K


def ignorable(path):
    return path.startswith(K.IGNORABLE_PREFIXES) or path.endswith(K.IGNORABLE_SUFFIXES)


def reaches(owners, path):
    return any(path == owner or (owner.endswith('/') and path.startswith(owner)) for owner in owners)


def select(changed, dep_map, critical, max_runs):
    """Screens to run for `changed` files. A runtime file no screen reaches runs the critical set instead.

    Returns {'screens', 'gaps', 'ignored'}. The screen list never exceeds `max_runs`; a cut is named in `gaps`.
    """
    reached, gaps, ignored, unknown = set(), [], [], []
    for path in changed:
        if ignorable(path):
            ignored.append(path)
            continue
        hit = [screen for screen, owners in dep_map.items() if reaches(owners, path)]
        reached.update(hit)
        if not hit:
            unknown.append(path)
            gaps.append(f'impact gap: {path} reaches no screen')
    # Screens a change reaches come first; the critical list keeps its own order (most important first) so a cut drops the tail.
    ordered = sorted(reached) + [screen for screen in (critical if unknown else []) if screen not in reached]
    if len(ordered) > max_runs:
        cut = 'critical set' if unknown else 'screen list'
        gaps.append(f'{cut} cut to {max_runs} of {len(ordered)} screens: coverage is incomplete')
        ordered = ordered[:max_runs]
    return {'screens': ordered, 'gaps': gaps, 'ignored': ignored}


def over_budget(spent, limits):
    """The limit names the run has reached. `spent` has runs, seconds, findings and model_cost; a missing limit is unbounded."""
    return [name for name in K.BUDGET_KEYS if name in limits and spent.get(K.BUDGET_COUNTERS[name], 0) >= limits[name]]
