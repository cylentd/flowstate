import json
import os
import pathlib
import shutil
import subprocess

import pytest

import milestone
from test_milestone import SCRIPTS, SUMMARY, configure, git, mutation, repo, template

NO_MATCH = 'floor unchanged: no matching milestone score'


def enable_c6(repo, floor, summary=None):
    configure(repo, mutate_argv=mutation(repo, summary)[0])
    path = repo / '.testing.json'
    config = json.loads(path.read_text())
    config['mutate'] = {'c6': True, 'floor': floor}
    path.write_text(json.dumps(config))
    git(repo, 'commit', '-qam', 'enable c6')
    return config


@pytest.fixture(scope='module')
def passing_milestone_template(template, tmp_path_factory):
    repo = shutil.copytree(template, tmp_path_factory.mktemp('passing-milestone') / 'repo')
    enable_c6(repo, 75)
    status = milestone.run(repo, base='start')['status']
    return repo, status


@pytest.fixture
def passing_milestone(passing_milestone_template, tmp_path):
    # Copy the real receipts and refs along with the working tree for each land.
    source, status = passing_milestone_template
    return shutil.copytree(source, tmp_path / 'repo'), status


def run_land(repo, push_fails=False):
    """Run git-land.sh against a fresh bare origin; (CompletedProcess, origin path)."""
    origin = repo.parent / 'origin.git'
    git(repo, 'init', '--bare', str(origin))
    git(repo, 'remote', 'add', 'origin', str(origin))
    git(repo, 'push', 'origin', 'start:refs/heads/main')
    git(repo, 'config', 'user.name', 'Fixture')
    git(repo, 'config', 'user.email', 'fixture@example.com')
    if push_fails:  # fetch still works, the push goes to a path that is not a repository
        git(repo, 'config', 'remote.origin.pushurl', str(repo.parent / 'missing.git'))
    exec_path = subprocess.run(['git', '--exec-path'], capture_output=True, text=True, check=True).stdout.strip()
    bash = str(pathlib.Path(exec_path).parents[2] / 'bin/bash.exe') if os.name == 'nt' else 'bash'
    env = {key: value for key, value in os.environ.items() if key not in ('AGENT_LAND_RUN', 'AGENT_LAND_TIMER')}
    env.update(TESTING_SKILL=str(SCRIPTS), AGENT_TIMELOG=str(repo.parent / 'log'))
    script = SCRIPTS.parents[3] / 'scripts/git-land.sh'
    return subprocess.run([bash, str(script)], cwd=repo, env=env, capture_output=True, text=True), origin


def land(repo):
    result, origin = run_land(repo)
    result.check_returncode()
    return result.stderr, json.loads(git(origin, 'show', 'main:.testing.json'))['mutate']['floor']


def test_fake_land_leaves_inherited_timing_state_untouched(repo, monkeypatch):
    state = repo.parent / 'inherited.run'
    original = '{"started": 1, "stage": "tests", "stage_started": 1, "stages": {}}'
    state.write_text(original)
    monkeypatch.setenv('AGENT_LAND_RUN', state.as_posix())
    monkeypatch.setenv('AGENT_LAND_TIMER', (SCRIPTS / 'land_run.py').as_posix())

    run_land(repo)[0].check_returncode()

    assert state.read_text() == original


def test_land_raises_floor_from_matching_milestone(passing_milestone):
    repo, status = passing_milestone
    assert status == 'passed'
    message, remote_floor = land(repo)
    assert remote_floor == 90
    assert 'floor raised: 75 -> 90' in message


def test_land_keeps_floor_when_inputs_changed_after_milestone(passing_milestone):
    repo, status = passing_milestone
    assert status == 'passed'
    (repo / 'a.py').write_text('different inputs\n')
    git(repo, 'commit', '-qam', 'changed')
    message, remote_floor = land(repo)
    assert remote_floor == 75
    assert NO_MATCH in message


def test_land_keeps_floor_when_only_the_gate_ran(repo):
    config = enable_c6(repo, 75)
    assert milestone.mutate_gate_check(repo, 'start', config)[0] == 0
    message, remote_floor = land(repo)
    assert remote_floor == 75
    assert NO_MATCH in message


def test_floor_is_compared_with_the_base_floor_not_the_branch_floor(repo):
    enable_c6(repo, 75, summary={**SUMMARY, 'score': 60.0})
    git(repo, 'tag', 'base75')
    config = json.loads((repo / '.testing.json').read_text())
    config['mutate']['floor'] = 50
    (repo / '.testing.json').write_text(json.dumps(config))
    git(repo, 'commit', '-qam', 'lower the floor')
    assert milestone.run(repo, base='base75')['status'] == 'passed'
    assert milestone.floor_proposal(repo, 'base75') == (
        'floor unchanged: matching milestone score is not above the floor', None)


def test_land_goes_on_when_the_floor_proposal_fails(repo):
    configure(repo, mutate_argv=mutation(repo)[0])
    (repo / '.testing.json').write_text(json.dumps({'mutate': {'c6': True, 'floor': 'high'}}))
    git(repo, 'commit', '-qam', 'malformed floor')
    result, origin = run_land(repo)
    assert result.returncode == 0
    assert 'floor unchanged: ' in result.stderr
    assert json.loads(git(origin, 'show', 'main:.testing.json'))['mutate']['floor'] == 'high'


def test_floor_proposal_reports_an_invalid_base_config_as_one_line(repo, capsys):
    (repo / '.testing.json').write_text('{not json')
    git(repo, 'add', '.testing.json')
    git(repo, 'commit', '-qm', 'broken base config')
    git(repo, 'tag', 'badbase')
    enable_c6(repo, 75)
    assert milestone.main(['--repo', str(repo), 'floor-proposal', '--base', 'badbase']) == milestone.EXIT_ERROR
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1
    assert err[0].startswith('milestone: cannot read .testing.json at badbase')


def test_floor_proposal_reports_an_invalid_branch_mutate_block_as_one_line(repo, capsys):
    enable_c6(repo, 75)
    (repo / '.testing.json').write_text(json.dumps({'mutate': {'c6': True, 'floor': 'high'}}))
    git(repo, 'commit', '-qam', 'malformed branch floor')
    assert milestone.main(['--repo', str(repo), 'floor-proposal', '--base', 'start']) == milestone.EXIT_ERROR
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1
    assert err[0].startswith('milestone: .testing.json: mutate.floor')


def test_floor_proposal_reports_an_unknown_base_ref_as_one_line(repo, capsys):
    enable_c6(repo, 75)
    assert milestone.main(['--repo', str(repo), 'floor-proposal', '--base', 'no-such-ref']) == milestone.EXIT_ERROR
    assert capsys.readouterr().err.strip().splitlines() == ["milestone: unknown base ref 'no-such-ref'"]


def test_failed_push_drops_the_floor_commit_and_keeps_the_tree_clean(passing_milestone):
    repo, status = passing_milestone
    assert status == 'passed'
    head = git(repo, 'rev-parse', 'HEAD')
    result, _ = run_land(repo, push_fails=True)
    assert result.returncode == 4
    assert git(repo, 'rev-parse', 'HEAD') == head
    assert json.loads((repo / '.testing.json').read_text())['mutate']['floor'] == 75
    assert git(repo, 'status', '--porcelain', '--untracked-files=no') == ''


def test_the_raised_floor_is_written_to_the_working_tree_with_unix_line_endings(passing_milestone):
    # Reads the working-tree bytes on purpose: with core.autocrlf=true git rewrites CRLF to LF in the blob,
    # so only the file git-land wrote can show a CRLF.
    repo, status = passing_milestone
    assert status == 'passed'
    run_land(repo)[0].check_returncode()
    assert b'\r' not in (repo / '.testing.json').read_bytes()


def test_land_keeps_floor_when_milestone_failed_below_it(repo):
    enable_c6(repo, 95)
    assert milestone.run(repo, base='start')['status'] == 'failed'
    message, remote_floor = land(repo)
    assert remote_floor == 95
    assert NO_MATCH in message
