import pytest

import bounty_constants as K
from bounty_impact import over_budget, select

DEP_MAP = {
    'welcome': ['src/welcome.ts', 'src/cards/'],
    'valley': ['play/valley.js'],
    'settings': ['src/settings.ts'],
}
CRITICAL = ['welcome', 'valley']


def pick(changed, critical=CRITICAL, max_runs=K.CRITICAL_RUNS_MAX):
    return select(changed, DEP_MAP, critical, max_runs)


def test_a_file_in_a_screens_closure_picks_that_screen():
    got = pick(['src/welcome.ts'])
    assert got['screens'] == ['welcome']
    assert got['gaps'] == []


def test_a_folder_entry_picks_every_file_under_it():
    assert pick(['src/cards/hero.ts'])['screens'] == ['welcome']


def test_one_file_in_two_screens_picks_both_sorted():
    deps = {'b': ['x.ts'], 'a': ['x.ts']}
    assert select(['x.ts'], deps, [], K.CRITICAL_RUNS_MAX)['screens'] == ['a', 'b']


@pytest.mark.parametrize('path', ['docs/guide.md', 'tests/unit/a.test.ts', 'README.md'])
def test_docs_and_tests_are_ignored_on_purpose(path):
    got = pick([path])
    assert (got['screens'], got['gaps'], got['ignored']) == ([], [], [path])


def test_unknown_runtime_file_runs_the_critical_set_and_names_the_gap():
    got = pick(['src/new-feature.ts'])
    assert got['screens'] == CRITICAL
    assert got['gaps'] == ['impact gap: src/new-feature.ts reaches no screen']


def test_critical_set_is_cut_to_the_bound_and_says_so():
    got = select(['unknown.ts'], DEP_MAP, ['welcome', 'valley', 'settings'], 2)
    assert got['screens'] == ['welcome', 'valley']
    assert 'critical set cut to 2 of 3' in got['gaps'][-1]


def test_never_the_full_suite_when_everything_changed():
    many = {f's{i}': [f'f{i}.ts'] for i in range(5)}
    got = select([f'f{i}.ts' for i in range(5)], many, [], 3)
    assert len(got['screens']) == 3
    assert 'screen list cut to 3 of 5' in got['gaps'][-1]


def test_nothing_changed_runs_nothing():
    assert pick([])['screens'] == []


def test_budget_names_every_limit_reached():
    limits = {'max_runs': 10, 'max_seconds': 60, 'max_findings': 5}
    assert over_budget({'runs': 10, 'seconds': 59, 'findings': 6}, limits) == ['max_runs', 'max_findings']


def test_budget_within_limits_is_empty():
    assert over_budget({'runs': 1, 'seconds': 1, 'findings': 0}, {'max_runs': 2}) == []
