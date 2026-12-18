"""Journey maps and coverage: which ordinary user routes run, on which viewport, within which budget.

A journey is a list of steps a user could take. Detectors look at every settled state along it and know no control
by name. A project without a map still gets a nonempty provisional journey (open the page, look), never a silent skip.
Every journey that did not run is named with a reason, so a green run cannot hide missing coverage.
"""
import bounty_constants as K
import discovery_constants as D
from bounty_impact import over_budget, select

ANY_SCREEN = '*'


def viewport_ids(journey_map):
    return {viewport.get('id') for viewport in journey_map.get('viewports') or []}


def has_move_contract(journey_map):
    move = (journey_map.get('inputs') or {}).get('move') or {}
    where = move.get('selector') or (move.get('at') and move.get('surface'))  # a drawn zone, or a point on a surface
    return bool(where and move.get('probe'))


def journey_errors(journey, journey_map, seen):
    name, places = journey.get('id'), journey_map.get('places') or {}
    walks = [step for step in journey.get('steps') or [] if step.get('do') == 'walk_to']
    errors = [f'duplicate journey id: {name}'] if name in seen else []
    seen.add(name)
    errors += [f'journey {name} walks to unknown place: {step.get("place")}' for step in walks if step.get('place') not in places]
    if walks and not has_move_contract(journey_map):
        errors.append(f'journey {name} walks but the map declares no usable inputs.move (a selector, or an at point with a surface, and a probe)')
    viewports = viewport_ids(journey_map)
    errors += [f'journey {name} names unknown viewport: {item}' for item in journey.get('viewports') or [] if item not in viewports]
    return errors


def map_errors(journey_map):
    """Reasons the map cannot be used as declared; empty when it can."""
    errors = []
    if journey_map.get('version') != D.JOURNEY_MAP_VERSION:
        errors.append(f'version must be {D.JOURNEY_MAP_VERSION}')
    if not journey_map.get('viewports'):
        errors.append('the map has no viewports')
    if not journey_map.get('journeys'):
        return errors + ['the map has no journeys']
    seen = set()
    for journey in journey_map['journeys']:
        errors += journey_errors(journey, journey_map, seen)
    return errors


def resolve_steps(journey, journey_map):
    """The map's setup steps (wait until ready, dismiss the tutorial) then the journey, as self-contained replay steps.

    A walk_to place becomes a target and the move zone to drag."""
    places, move = journey_map.get('places') or {}, (journey_map.get('inputs') or {}).get('move')

    def walk(step):
        place = places[step['place']]
        close = {'arrive': place['arrive']} if 'arrive' in place else {}  # how near counts as there, when the default is too far
        return {**step, 'target': [place['x'], place['z']], 'move': move, **close}

    return [walk(step) if step.get('do') == 'walk_to' else dict(step)
            for step in (journey_map.get('setup') or []) + (journey.get('steps') or [])]


def provisional_map(project, page, viewports):
    """The fallback when a project has no journey map: one first-visit journey on every declared viewport."""
    return {'version': D.JOURNEY_MAP_VERSION, 'project': project, 'page': page, 'viewports': list(viewports), D.PROVISIONAL: True,
            'journeys': [{'id': D.PROVISIONAL_JOURNEY_ID, 'screen': ANY_SCREEN, 'steps': []}]}


def load_map(data, project, page, viewports):
    """{'map', 'errors'}. No map, or one that does not validate, falls back to the provisional map; the errors say why."""
    errors = map_errors(data) if data else []
    if data and not errors:
        return {'map': data, 'errors': []}
    return {'map': provisional_map(project, page, viewports), 'errors': errors}


def units(journey_map):
    """Every (journey, viewport) a nightly run covers, in map order."""
    everywhere = [viewport['id'] for viewport in journey_map['viewports']]
    return [{'journey': journey['id'], 'viewport': viewport, 'screen': journey.get('screen')}
            for journey in journey_map['journeys'] for viewport in journey.get('viewports') or everywhere]


def selected_screens(scope, changed, dep_map, critical, limits):
    if scope == D.JOURNEY_SCOPE_NIGHTLY:
        return None, []
    picked = select(changed or [], dep_map or {}, critical or [], limits.get('max_runs', K.CRITICAL_RUNS_MAX))
    return set(picked['screens']), picked['gaps']


def unit_view(unit):
    return {'journey': unit['journey'], 'viewport': unit['viewport']}


def plan(journey_map, scope, changed=None, dep_map=None, critical=None, limits=None):
    """{'run', 'uncovered', 'gaps'}. Nightly runs everything; changed runs the journeys the diff reaches."""
    limits = limits or {}
    screens, gaps = selected_screens(scope, changed, dep_map, critical, limits)
    run, uncovered = [], []
    for unit in units(journey_map):
        wanted = screens is None or unit['screen'] in (ANY_SCREEN, *screens)
        if not wanted:
            uncovered.append({**unit_view(unit), 'reason': D.NOT_RUN_UNSELECTED})
        elif 'max_runs' in limits and len(run) >= limits['max_runs']:
            uncovered.append({**unit_view(unit), 'reason': D.NOT_RUN_BUDGET, 'limit': 'max_runs'})
        else:
            run.append(unit_view(unit))
    return {'run': run, 'uncovered': uncovered, 'gaps': gaps}


def execute(planned, run_fn, limits, clock):
    """Run the plan under `limits`. `run_fn(item)` returns {'findings', 'model_cost'}. The rest is reported uncovered."""
    spent = {'runs': 0, 'seconds': 0.0, 'findings': 0, 'model_cost': 0.0}
    journeys, findings, uncovered = [], [], list(planned['uncovered'])
    for index, item in enumerate(planned['run']):
        reached = over_budget(spent, limits)
        if reached:
            uncovered += [{**rest, 'reason': D.NOT_RUN_BUDGET, 'limit': reached[0]} for rest in planned['run'][index:]]
            break
        started = clock()
        result = run_fn(item)
        runtime = clock() - started
        journeys.append({**item, 'runtime_s': runtime, 'model_cost': result.get('model_cost', 0.0), 'findings': len(result['findings']),
                         'notes': result.get('notes', [])})
        findings += result['findings']
        spent = {'runs': spent['runs'] + 1, 'seconds': spent['seconds'] + runtime, 'findings': spent['findings'] + len(result['findings']),
                 'model_cost': spent['model_cost'] + result.get('model_cost', 0.0)}
    return {'journeys': journeys, 'findings': findings, 'uncovered': uncovered, 'gaps': planned['gaps']}


def coverage_receipt(journey_map, executed):
    """What ran, what it cost, and what did not run and why."""
    journeys = executed['journeys']
    return {
        'project': journey_map.get('project'), D.PROVISIONAL: journey_map.get(D.PROVISIONAL, False),
        'journeys': journeys, 'uncovered': executed['uncovered'], 'gaps': executed['gaps'],
        'totals': {'runs': len(journeys), 'runtime_s': sum(item['runtime_s'] for item in journeys),
                   'model_cost': sum(item['model_cost'] for item in journeys), 'findings': sum(item['findings'] for item in journeys),
                   'uncovered': len(executed['uncovered'])},
    }
