import json
import os
import runpy
import shutil
import subprocess
import sys

import pytest

from test_attempt_receipts import SCRIPT, brief, git


# The slowest contender per run reached p95 1.0 s across five Windows runs on a shared host.
CONTENDER_TIMEOUT_S = 15
OLD_LEDGER_TIME = 1
CONTENDER = '''
import contextlib
import io
import json
from pathlib import Path
import runpy
import sys

print('ready', flush=True)
sys.stdin.buffer.read(1)
cli = runpy.run_path(sys.argv[2])['main']
stdout, stderr = io.StringIO(), io.StringIO()
with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
    code = cli(sys.argv[3:])
if code == 0:
    Path(sys.argv[1]).write_text('launched', encoding='utf-8')
print(json.dumps(dict(code=code, stdout=stdout.getvalue(), stderr=stderr.getvalue())))
'''


def start_args(attempt, checkout, folder, task='job', stage='build', scope='alpha', provider='codex'):
    return ['attempt-start', attempt, '--checkout', str(checkout), '--task', task,
            '--stage', stage, '--scope', scope, '--provider', provider, '--model', 'fixture',
            '--brief', brief(folder, attempt)]


def stored_as_printed(ledger):
    """The ledger's attempts without the baseline that commands leave out of their output (#1559)."""
    return {name: {key: value for key, value in row.items() if key != 'git_metadata'}
            for name, row in json.loads(ledger.read_text())['attempts'].items()}


@pytest.fixture(scope='module')
def checkout_seed(tmp_path_factory):
    checkout = tmp_path_factory.mktemp('attempt_checkout')
    git('-C', str(checkout), 'init', '--quiet', '--template=', '-b', 'attempt-fixture')
    git('-C', str(checkout), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
        '-c', 'commit.gpgsign=false', 'commit', '--quiet', '--allow-empty', '-m', 'base')
    return checkout


@pytest.fixture
def cmd(monkeypatch, capsys):
    cli = runpy.run_path(str(SCRIPT))['main']

    def call(home, *args, ok=True):
        monkeypatch.setenv('AGENT_CONDUCTOR_DIR', str(home))
        status = cli(list(args))
        stdout, stderr = capsys.readouterr()
        if ok:
            assert status == 0, stderr
            return json.loads(stdout)
        assert status != 0
        return stderr

    return call


@pytest.mark.parametrize('model', ['claude-haiku-5-5', 'claude-sonnet-5-5', 'claude-opus-5-5'])
def test_closed_claude_build_routes_are_visible_to_attempt_split(tmp_path, checkout_seed, cmd, model):
    checkout = checkout_seed
    args = start_args('worker', checkout, tmp_path, provider='claude')
    args[args.index('--model') + 1] = model
    evidence = ('Hard slice: cross-boundary: Reconnect can overwrite a saved revision.\n'
                'Independent review: Codex Astra reviews the reconnect diff.')
    (tmp_path / 'hard-slice.md').write_text(f'worker\n{evidence}\n', encoding='utf-8')
    args[-1] = str(tmp_path / 'hard-slice.md')
    receipt = cmd(tmp_path, *args)
    cmd(tmp_path, 'attempt-check', 'worker', '--scope', 'alpha', '--checkout', str(checkout))
    cmd(tmp_path, 'attempt-close', 'worker', 'accepted')
    assert receipt.get('hard_slice') == (evidence if model == 'claude-opus-5-5' else None)
    assert cmd(tmp_path, 'attempt-split')['alpha']['flagged'] == []


def test_attempt_start_rejects_opus_build_without_hard_slice_evidence(tmp_path, checkout_seed, cmd):
    args = start_args('worker', checkout_seed, tmp_path, provider='claude')
    args[args.index('--model') + 1] = 'claude-opus-5-5'
    error = cmd(tmp_path, *args, ok=False)
    assert 'Hard slice:' in error and 'Independent review:' in error


@pytest.fixture
def sibling_checkouts(tmp_path, checkout_seed):
    base = shutil.copytree(checkout_seed, tmp_path / 'base')
    sibling = tmp_path / 'sibling'
    git('-C', str(base), 'worktree', 'add', '--detach', str(sibling))
    return base, sibling


@pytest.fixture
def contenders(tmp_path, sibling_checkouts, request):
    processes = []
    for event, checkout in zip(('event-a', 'event-b'), sibling_checkouts):
        marker = tmp_path / (event + '.launch')
        process = subprocess.Popen(
            [sys.executable, '-c', CONTENDER, str(marker), str(SCRIPT),
             *start_args(event, checkout, tmp_path)],
            env=dict(os.environ, AGENT_CONDUCTOR_DIR=str(tmp_path / 'ledger')),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        request.addfinalizer(process.wait)
        request.addfinalizer(process.kill)
        processes.append(process)
    return processes


@pytest.fixture
def race_results(contenders):
    for process in contenders:
        assert process.stdout.readline().strip() == 'ready'
    for process in contenders:
        process.stdin.write('x')
        process.stdin.flush()
    results = []
    for process in contenders:
        stdout, stderr = process.communicate(timeout=CONTENDER_TIMEOUT_S)
        assert process.returncode == 0, stderr
        results.append(json.loads(stdout))
    return results


def test_competing_events_dispatch_only_one_across_worktrees(tmp_path, race_results):
    assert sorted(result['code'] for result in race_results) == [0, 2]
    markers = list(tmp_path.glob('*.launch'))
    assert len(markers) == 1
    winner = markers[0].stem
    loser = next(result for result in race_results if result['code'])
    assert 'already open' in loser['stderr'] and winner in loser['stderr']
    receipt = json.loads(next(result['stdout'] for result in race_results if not result['code']))
    ledger = tmp_path / 'ledger' / 'ledger.json'
    assert stored_as_printed(ledger) == {winner: receipt}
    assert receipt['outcome'] == 'open' and receipt['observed'] is None


def test_aged_race_winner_still_blocks_retry(tmp_path, sibling_checkouts, race_results, cmd):
    winner = next(tmp_path.glob('*.launch')).stem
    home = tmp_path / 'ledger'
    ledger = home / 'ledger.json'
    before = ledger.read_bytes()
    os.utime(ledger, (OLD_LEDGER_TIME, OLD_LEDGER_TIME))
    error = cmd(home, *start_args('event-c', sibling_checkouts[1], tmp_path), ok=False)
    assert 'already open' in error and winner in error
    assert ledger.read_bytes() == before


@pytest.mark.parametrize('outcome', ['accepted', 'failed', 'cancelled', 'rejected'])
def test_explicit_retry_after_verified_close(tmp_path, checkout_seed, cmd, outcome):
    checkout = checkout_seed
    original = cmd(tmp_path, *start_args('first', checkout, tmp_path))
    ledger = tmp_path / 'ledger.json'
    before = ledger.read_bytes()
    assert 'already open' in cmd(tmp_path, *start_args('overlap', checkout, tmp_path), ok=False)
    assert ledger.read_bytes() == before
    cmd(tmp_path, 'attempt-check', 'first', '--checkout', str(checkout), '--scope', 'alpha')
    closed = cmd(tmp_path, 'attempt-close', 'first', outcome)
    retry = cmd(tmp_path, *start_args('explicit-retry', checkout, tmp_path))
    assert retry['outcome'] == 'open' and retry['expected'] == original['expected']
    assert stored_as_printed(ledger) == {'first': closed, 'explicit-retry': retry}


@pytest.mark.parametrize('different', ['task', 'stage', 'scope', 'repo'])
def test_logical_slots_are_independent(tmp_path, checkout_seed, cmd, different):
    home = tmp_path / 'ledger'
    first = cmd(home, *start_args('first', checkout_seed, tmp_path))
    options = {different: 'other'} if different != 'repo' else {}
    checkout = shutil.copytree(checkout_seed, tmp_path / 'other repo') if different == 'repo' else checkout_seed
    second = cmd(home, *start_args('independent', checkout, tmp_path, **options))
    assert first['outcome'] == second['outcome'] == 'open'
    assert stored_as_printed(home / 'ledger.json') == {'first': first, 'independent': second}
