import json
import os
import subprocess
import sys

import pytest

from test_attempt_receipts import SCRIPT, brief

CHECKOUT = str(SCRIPT.parents[1])
CLI = SCRIPT.parents[1] / 'shared/skills/flowstate/scripts/flowstate.py'
WORKER = 'thread:delegated-task:example'
LEAD = 'mcp:launch:parent'


@pytest.fixture
def dispatch(tmp_path):
    def run(*args, worker=None):
        env = dict(os.environ, FLOWSTATE_DIR=str(tmp_path))
        env.pop('T3CODE_THREAD_ID', None)
        if worker:
            env['T3CODE_THREAD_ID'] = worker
        return subprocess.run([sys.executable, CLI, *args], env=env, capture_output=True, text=True)

    return run, tmp_path / 'ledger.json', brief(tmp_path, 'worker')


def start(dispatch, task='1', *args):
    run, _, brief_path = dispatch
    return run('attempt-start', 'worker', '--task', task, '--stage', 'build', '--scope', 'alpha',
               '--checkout', CHECKOUT, '--provider', 'codex', '--model', 'fixture',
               '--brief', brief_path, *args)


def check(dispatch, worker=WORKER, scope='alpha'):
    run, _, _ = dispatch
    return run('attempt-check', 'worker', '--checkout', CHECKOUT, '--scope', scope, worker=worker)


def item(dispatch, state='queued', repo='alpha', owner='prior', **fields):
    row = dict(id=1, repo=repo, state=state, owner=owner, **fields)
    dispatch[1].write_text(json.dumps(dict(items=[row])), encoding='utf-8')
    return row


def items(dispatch):
    return json.loads(dispatch[1].read_bytes())['items']


@pytest.mark.parametrize('task, flags, owner', [
    ('1', (), WORKER), ('named-job', ('--item', '1'), WORKER), ('1', (), None),
])
def test_dispatch_marks_running_and_verified_worker_claims_item(dispatch, task, flags, owner):
    item(dispatch)

    started = start(dispatch, task, *flags)
    state_after_start = items(dispatch)[0]
    checked = check(dispatch, owner)

    assert started.returncode == 0, started.stderr
    assert checked.returncode == 0, checked.stderr
    assert (state_after_start['state'], state_after_start['owner']) == ('running', 'prior')
    assert (items(dispatch)[0]['state'], items(dispatch)[0]['owner']) == (
        'running', f'task:{WORKER}' if owner else 'prior')


@pytest.mark.parametrize('state', ['needs-david', 'landed', 'dropped'])
def test_dispatch_preserves_and_reports_protected_item(dispatch, state):
    before = item(dispatch, state)

    started = start(dispatch)
    checked = check(dispatch)

    assert started.returncode == 0, started.stderr
    assert checked.returncode == 0, checked.stderr
    assert items(dispatch) == [before]
    assert f'item #1 is {state}' in started.stderr


@pytest.mark.parametrize('task, repo, flags', [
    ('9', 'alpha', ()), ('1', 'beta', ()), ('named-job', 'beta', ()),
])
def test_dispatch_with_no_matching_item_keeps_legacy_receipt(dispatch, task, repo, flags):
    before = item(dispatch, repo=repo)

    started = start(dispatch, task, *flags)
    checked = check(dispatch)

    assert started.returncode == 0, started.stderr
    assert checked.returncode == 0, checked.stderr
    assert json.loads(started.stdout)['task'] == task
    assert items(dispatch) == [before]


@pytest.mark.parametrize('state, named, kind', [
    ('landed', '1', 'build'), ('dropped', '1', 'build'),
])
def test_an_explicit_item_is_recorded_when_it_cannot_be_marked_running(dispatch, state, named, kind):
    before = item(dispatch, state)

    started = start(dispatch, 'named-job', '--kind', kind, '--item', named)

    assert started.returncode == 0, started.stderr
    assert json.loads(dispatch[1].read_bytes())['attempts']['worker'].get('item') == int(named)
    assert items(dispatch) == [before]


def test_failed_worker_check_does_not_write(dispatch):
    item(dispatch)
    assert start(dispatch).returncode == 0
    before = dispatch[1].read_bytes()

    result = check(dispatch, scope='beta')

    assert (result.returncode, result.stderr.strip()) == (
        2, 'conductor-ledger: worker checkout mismatch; stop before work\nscope: assigned alpha, got beta')
    assert dispatch[1].read_bytes() == before


@pytest.mark.parametrize('kind', ['build', 'design'])
def test_verified_worker_claims_a_running_item(dispatch, kind):
    item(dispatch, state='running')
    assert start(dispatch, '1', '--kind', kind).returncode == 0

    result = check(dispatch)

    assert result.returncode == 0, result.stderr
    assert items(dispatch)[0]['owner'] == f'task:{WORKER}'


@pytest.mark.parametrize('kind', ['review', 'qa'])
def test_non_worker_check_preserves_builder_owner(dispatch, kind):
    owned = item(dispatch, state='running', owner=f'task:{WORKER}')
    assert start(dispatch, '1', '--kind', kind).returncode == 0
    # Earlier versions linked review and QA receipts to the item at start.
    ledger = json.loads(dispatch[1].read_bytes())
    ledger['attempts']['worker']['item'] = owned['id']
    dispatch[1].write_text(json.dumps(ledger), encoding='utf-8')

    result = check(dispatch, LEAD)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['observed']['scope'] == 'alpha'
    assert items(dispatch)[0]['owner'] == f'task:{WORKER}'


@pytest.mark.parametrize('kind', ['review', 'qa'])
def test_non_worker_start_preserves_blocked_item(dispatch, kind):
    before = item(dispatch, state='blocked')

    result = start(dispatch, '1', '--kind', kind)

    assert result.returncode == 0, result.stderr
    assert items(dispatch) == [before]


@pytest.fixture
def play_gate(dispatch):
    gate = dict(id=2, repo='alpha', state='queued', gate='play', title='Play check')

    def add(state):
        dependent = item(dispatch, state=state, depends_on=[2])
        rows = [dependent, gate]
        dispatch[1].write_text(json.dumps(dict(items=rows)), encoding='utf-8')
        return rows

    return add


@pytest.mark.parametrize('kind', ['build', 'design'])
def test_worker_attempt_start_cannot_bypass_play_gate(dispatch, play_gate, kind):
    play_gate('queued')
    before = dispatch[1].read_bytes()

    result = start(dispatch, '1', '--kind', kind)

    assert (result.returncode, result.stderr.strip()) == (
        2, 'conductor-ledger: #1 is blocked by play gate #2 Play check')
    assert dispatch[1].read_bytes() == before


@pytest.mark.parametrize('kind', ['review', 'qa'])
def test_non_worker_start_accepts_running_item_behind_play_gate(dispatch, play_gate, kind):
    before = play_gate('running')

    result = start(dispatch, '1', '--kind', kind)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['outcome'] == 'open'
    assert items(dispatch) == before


@pytest.mark.parametrize('task, repo, named, kind', [
    ('named-job', 'beta', '1', 'build'), ('5', 'alpha', '9', 'build'), ('5', 'alpha', '9', 'review'),
    ('5', 'alpha', '1', 'build'),
])
def test_invalid_explicit_binding_refuses_without_writing(dispatch, task, repo, named, kind):
    item(dispatch, repo=repo)
    before = dispatch[1].read_bytes()
    started = start(dispatch, task, '--kind', kind, '--item', named)
    assert started.returncode == 2 and 'item' in started.stderr
    assert dispatch[1].read_bytes() == before
