"""Journey maps: ingestion, the provisional fallback, nightly and changed coverage, budgets and the coverage receipt."""
import copy

import pytest

import discovery_constants as D
from journey import coverage_receipt, execute, load_map, map_errors, plan, provisional_map, resolve_steps

PHONE = {'id': 'phone', 'width': 390, 'height': 844, 'touch': True}
DESKTOP = {'id': 'desktop', 'width': 1500, 'height': 920, 'touch': False}
MAP = {
    'version': D.JOURNEY_MAP_VERSION, 'project': 'myapp', 'page': 'app/', 'viewports': [PHONE, DESKTOP],
    'places': {'hall': {'x': 3.6, 'z': 0.4}}, 'inputs': {'move': {'selector': '.pad', 'probe': '() => [0, 0]'}},
    'journeys': [
        {'id': 'first-visit', 'screen': 'start', 'steps': []},
        {'id': 'tour-hall', 'screen': 'hall', 'viewports': ['phone'], 'steps': [{'do': 'walk_to', 'place': 'hall'}]},
        {'id': 'tour-cafe', 'screen': 'cafe', 'viewports': ['phone'], 'steps': []},
    ],
}
DEP_MAP = {'start': ['src/start.js'], 'hall': ['src/hall.js'], 'cafe': ['src/cafe.js']}
CRITICAL = ['start', 'hall']


def pairs(planned):
    return [(item['journey'], item['viewport']) for item in planned['run']]


NO_MOVE = 'journey tour-hall walks but the map declares no usable inputs.move (a selector, or an at point with a surface, and a probe)'


def test_a_complete_map_has_no_errors():
    assert map_errors(MAP) == []


@pytest.mark.parametrize('edit, error', [
    (lambda m: m.update(version=99), f'version must be {D.JOURNEY_MAP_VERSION}'),
    (lambda m: m.update(journeys=[]), 'the map has no journeys'),
    (lambda m: m.update(viewports=[]), 'the map has no viewports'),
    (lambda m: m['journeys'].append(copy.deepcopy(m['journeys'][0])), 'duplicate journey id: first-visit'),
    (lambda m: m['journeys'][1]['steps'].append({'do': 'walk_to', 'place': 'moon'}), 'journey tour-hall walks to unknown place: moon'),
    (lambda m: m['journeys'][1].update(viewports=['tablet']), 'journey tour-hall names unknown viewport: tablet'),
    (lambda m: m.pop('inputs'), NO_MOVE),
    (lambda m: m['inputs']['move'].pop('probe'), NO_MOVE),
    (lambda m: m['inputs'].update(move={'at': [0.2, 0.8], 'probe': '() => [0, 0]'}), NO_MOVE),
])
def test_a_broken_map_is_named_not_guessed(edit, error):
    broken = copy.deepcopy(MAP)
    edit(broken)
    assert error in map_errors(broken)


def test_a_pad_drawn_nowhere_is_declared_by_where_the_thumb_starts_it():
    drawn_nowhere = copy.deepcopy(MAP)
    drawn_nowhere['inputs'] = {'move': {'at': [0.2, 0.8], 'surface': 'canvas', 'probe': '() => [0, 0]'}}
    assert map_errors(drawn_nowhere) == []


def test_the_provisional_map_is_never_empty():
    got = provisional_map('myapp', 'app/', [PHONE, DESKTOP])
    assert (got[D.PROVISIONAL], [j['id'] for j in got['journeys']], map_errors(got)) == (True, [D.PROVISIONAL_JOURNEY_ID], [])


def test_no_map_falls_back_to_the_provisional_journey_for_every_viewport():
    got = load_map(None, 'myapp', 'app/', [PHONE, DESKTOP])
    assert (got['map'][D.PROVISIONAL], got['errors'], pairs(plan(got['map'], D.JOURNEY_SCOPE_NIGHTLY))) == (
        True, [], [(D.PROVISIONAL_JOURNEY_ID, 'phone'), (D.PROVISIONAL_JOURNEY_ID, 'desktop')])


def test_a_broken_map_reports_its_errors_and_still_covers_something():
    got = load_map({**MAP, 'journeys': []}, 'myapp', 'app/', [PHONE])
    assert (got['map'][D.PROVISIONAL], got['errors']) == (True, ['the map has no journeys'])


def test_a_good_map_is_used_as_declared():
    assert load_map(MAP, 'myapp', 'app/', [PHONE])['map'].get(D.PROVISIONAL) is None


def test_nightly_runs_every_journey_on_each_of_its_viewports():
    assert pairs(plan(MAP, D.JOURNEY_SCOPE_NIGHTLY)) == [
        ('first-visit', 'phone'), ('first-visit', 'desktop'), ('tour-hall', 'phone'), ('tour-cafe', 'phone')]


def test_changed_runs_only_the_journeys_the_diff_reaches_and_names_the_rest():
    got = plan(MAP, D.JOURNEY_SCOPE_CHANGED, ['src/hall.js'], DEP_MAP, CRITICAL)
    assert pairs(got) == [('tour-hall', 'phone')]
    assert {(u['journey'], u['reason']) for u in got['uncovered']} == {
        ('first-visit', D.NOT_RUN_UNSELECTED), ('tour-cafe', D.NOT_RUN_UNSELECTED)}


def test_a_change_no_screen_reaches_runs_the_critical_set_not_everything():
    got = plan(MAP, D.JOURNEY_SCOPE_CHANGED, ['src/unmapped.js'], DEP_MAP, CRITICAL)
    assert sorted({journey for journey, _ in pairs(got)}) == ['first-visit', 'tour-hall']


def test_the_provisional_journey_is_selected_by_any_change():
    provisional = provisional_map('myapp', 'app/', [PHONE])
    assert pairs(plan(provisional, D.JOURNEY_SCOPE_CHANGED, ['src/anything.js'], DEP_MAP, CRITICAL)) == [(D.PROVISIONAL_JOURNEY_ID, 'phone')]


def test_the_run_count_budget_cuts_the_plan_and_says_so():
    got = plan(MAP, D.JOURNEY_SCOPE_NIGHTLY, limits={'max_runs': 2})
    assert len(got['run']) == 2
    assert {u['reason'] for u in got['uncovered']} == {D.NOT_RUN_BUDGET}


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def runner(clock, seconds, findings=0, cost=0.0):
    def run(item):
        clock.now += seconds
        return {'findings': [{'rule': 'x'}] * findings, 'model_cost': cost}
    return run


def test_execute_records_runtime_cost_and_findings_per_journey():
    clock = Clock()
    got = execute(plan(MAP, D.JOURNEY_SCOPE_NIGHTLY), runner(clock, 5, findings=1, cost=0.25), {}, clock)
    first = got['journeys'][0]
    assert (first['journey'], first['runtime_s'], first['model_cost'], first['findings']) == ('first-visit', 5, 0.25, 1)


def test_a_time_budget_stops_the_run_and_the_rest_is_uncovered_with_the_limit_named():
    clock = Clock()
    got = execute(plan(MAP, D.JOURNEY_SCOPE_NIGHTLY), runner(clock, 10), {'max_seconds': 15}, clock)
    assert len(got['journeys']) == 2
    assert {(u['reason'], u['limit']) for u in got['uncovered']} == {(D.NOT_RUN_BUDGET, 'max_seconds')}


def test_a_model_cost_budget_is_enforced_too():
    clock = Clock()
    got = execute(plan(MAP, D.JOURNEY_SCOPE_NIGHTLY), runner(clock, 1, cost=0.6), {'max_model_cost': 1.0}, clock)
    assert (len(got['journeys']), got['uncovered'][0]['limit']) == (2, 'max_model_cost')


def test_the_receipt_totals_what_ran_and_what_did_not():
    clock = Clock()
    got = coverage_receipt(MAP, execute(plan(MAP, D.JOURNEY_SCOPE_NIGHTLY), runner(clock, 3, cost=0.5), {'max_runs': 3}, clock))
    assert (got['totals']['runs'], got['totals']['runtime_s'], got['totals']['model_cost']) == (3, 9, 1.5)
    assert (got['totals']['uncovered'], got['provisional']) == (1, False)


def test_a_walk_step_resolves_to_a_target_and_the_move_zone():
    steps = resolve_steps(MAP['journeys'][1], MAP)
    assert steps == [{'do': 'walk_to', 'place': 'hall', 'target': [3.6, 0.4], 'move': MAP['inputs']['move']}]


def test_a_place_that_asks_for_a_closer_arrival_hands_it_to_the_walk():
    close = {**MAP, 'places': {'hall': {'x': 3.6, 'z': 0.4, 'arrive': 1.5}}}
    assert resolve_steps(MAP['journeys'][1], close)[0]['arrive'] == 1.5


def test_a_place_that_asks_for_nothing_leaves_the_walker_default():
    assert 'arrive' not in resolve_steps(MAP['journeys'][1], MAP)[0]


def test_a_journey_with_no_steps_resolves_to_none():
    assert resolve_steps(MAP['journeys'][0], MAP) == []


def test_execute_keeps_what_the_walk_reported_in_the_journey_record():
    notes = [{'place': 'hall', 'status': 'stalled'}]
    got = execute(plan(MAP, D.JOURNEY_SCOPE_NIGHTLY, limits={'max_runs': 1}),
                  lambda item: {'findings': [], 'notes': notes}, {}, Clock())
    assert got['journeys'][0]['notes'] == notes


def test_every_uncovered_journey_carries_a_reason():
    got = execute(plan(MAP, D.JOURNEY_SCOPE_CHANGED, ['src/hall.js'], DEP_MAP, CRITICAL), runner(Clock(), 1), {}, Clock())
    assert all(item['reason'] for item in got['uncovered'])
