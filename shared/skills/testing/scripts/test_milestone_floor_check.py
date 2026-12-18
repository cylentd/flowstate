import json

import pytest

import land_gate
import milestone
from test_milestone import git, repo, template  # noqa: F401  (fixtures)
from test_milestone_floor import enable_c6


def check_after(repo, floor):
    enable_c6(repo, 75)
    git(repo, 'tag', 'base75')
    base_config = land_gate.read_json_at(repo, 'base75')
    path = repo / '.testing.json'
    config = json.loads(path.read_text())
    config['mutate']['floor'] = floor
    path.write_text(json.dumps(config))
    git(repo, 'commit', '-qa', '--allow-empty', '-m', 'edit the floor')
    return milestone.floor_check(repo, 'base75', base_config)


def test_a_hand_edit_that_lowers_the_floor_fails_the_check(repo):
    code, lines = check_after(repo, 50)
    assert code == 1
    assert lines == ['mutate.floor lowered: 75 -> 50; the floor only goes up (git land raises it)']


@pytest.mark.parametrize('floor', [75, 90])
def test_a_floor_that_holds_or_rises_passes_the_check(repo, floor):
    assert check_after(repo, floor)[0] == 0


def test_removing_the_mutate_block_lowers_the_floor_to_the_default(repo):
    enable_c6(repo, 90)
    git(repo, 'tag', 'base90')
    (repo / '.testing.json').write_text('{}')
    git(repo, 'commit', '-qam', 'drop the block')
    assert milestone.floor_check(repo, 'base90', {})[0] == 1


def commit_config(repo, text, tag=None):
    (repo / '.testing.json').write_text(text)
    git(repo, 'add', '.testing.json')
    git(repo, 'commit', '-q', '--allow-empty', '-m', 'config')
    if tag:
        git(repo, 'tag', tag)


def test_a_branch_adding_a_low_floor_to_a_base_without_a_block_fails_the_check(repo):
    commit_config(repo, '{}', tag='bare')
    commit_config(repo, json.dumps({'mutate': {'floor': 10}}))
    code, lines = milestone.floor_check(repo, 'bare', {})
    assert (code, lines) == (1, ['mutate.floor lowered: 75 -> 10; the floor only goes up (git land raises it)'])


def test_an_unreadable_base_config_fails_the_check(repo):
    commit_config(repo, '{not json', tag='broken')
    commit_config(repo, json.dumps({'mutate': {'floor': 10}}))
    code, lines = milestone.floor_check(repo, 'broken', {})
    assert code == 2
    assert lines[0].startswith('cannot read .testing.json at broken: ')


def test_the_floor_check_runs_in_the_cheap_land_gate():
    assert ('floor', 'milestone', 'floor_check', False) in land_gate.CHECKS
