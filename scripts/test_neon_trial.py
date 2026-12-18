"""Exercise the Neon reservation and both claim paths using an isolated Git repo."""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from test_attempt_receipts import SCRIPT, brief
from test_worker_reserve import offline, reserve  # noqa: F401

ATTEMPT = '1182-u5-neon'
STAGE = 'w1-u5-neon'
MODEL = 'gemini-4-neon'
DENIED = 'reserve: Neon is authorized only for the 1182 U5 trial.'
CONSUMED = 'reserve: this Neon trial already has a dispatch claim.'


@pytest.fixture
def candidate(reserve):
    checkout = reserve / 'Github\x2fagent-config'
    checkout.mkdir(parents=True)
    git(checkout, 'init', '-b', '1182-w1-status')
    git(checkout, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
        'commit', '--allow-empty', '-m', 'synthetic U5 candidate')
    return checkout


@pytest.fixture
def trial(candidate, reserve, monkeypatch):
    root = SCRIPT.parents[1]
    monkeypatch.syspath_prepend(str(root / 'shared/hooks'))
    monkeypatch.setitem(sys.modules, 'flowstate', sys.modules.get('flowstate'))
    del sys.modules['flowstate']
    import worker_routing_hook

    monkeypatch.syspath_prepend(str(root / 'shared/skills/flowstate/scripts'))
    from flowstate.scripts import flowstate

    monkeypatch.setattr(worker_routing_hook, 'worker_routing', flowstate.worker_routing)
    monkeypatch.setattr(flowstate.worker_routing, 'NEON_REVISION', git(candidate, 'rev-parse', 'HEAD'), raising=False)
    store = reserve / '.agent-conductor'
    monkeypatch.setenv('FLOWSTATE_DIR', str(store))
    monkeypatch.chdir(candidate)
    return flowstate, worker_routing_hook, store / 'ledger.json'


def git(checkout, *args):
    return subprocess.run(['git', '-C', checkout, *args], check=True, capture_output=True, text=True).stdout.strip()


def start(trial, **changes):
    fields = dict(task='1182', stage=STAGE, kind='build', scope='agent-config', checkout='.',
                  provider='antigravity', model=MODEL, thought_level='medium')
    fields.update(changes)
    flags = [part for key, value in fields.items() for part in (f'--{key.replace("_", "-")}', value)]
    return trial[0].main(['attempt-start', ATTEMPT, '--brief', brief(trial[2].parent.parent, ATTEMPT), *flags])


def direct(effort='medium'):
    return ['attempt-claim-neon', ATTEMPT, '--provider-instance', 'antigravity', '--model', MODEL,
            '--thought-level', effort]


def hook(trial, **changes):
    target = dict(providerInstanceId='antigravity', model=MODEL, options={'thought_level': 'medium'})
    request = dict(role='implementation', task=f'Worker attempt: {ATTEMPT}', target=target)
    request.update(changes)
    return trial[1].t3_problem(request, lambda: {})


@pytest.mark.parametrize('changes', [
    {'task': '1242'}, {'scope': 'fixture'}, {'stage': 'build'}, {'kind': 'design'},
    {'model': 'gemini-other'}, {'provider': 'codex'}, {'thought_level': 'high'},
])
def test_neon_start_denies_other_work(trial, capsys, changes):
    assert start(trial, **changes) == 2
    assert DENIED in capsys.readouterr().err
    assert not trial[2].exists()


def test_neon_start_denies_same_commit_in_different_repo(trial, candidate, capsys):
    other = trial[2].parent.parent / 'other-repo'
    git(candidate, 'clone', '--local', '.', other)

    assert start(trial, checkout=str(other)) == 2
    assert DENIED in capsys.readouterr().err


def test_neon_start_denies_alternate_ledger(trial, monkeypatch, capsys):
    monkeypatch.setenv('FLOWSTATE_DIR', str(trial[2].parent.parent / 'another-ledger'))

    assert start(trial) == 2
    assert DENIED in capsys.readouterr().err


@pytest.mark.parametrize('changes', [
    {'role': 'review'}, {'isolation': 'worktree'},
    {'target': {'providerInstanceId': 'antigravity', 'model': 'gemini-other'}},
    {'target': {'providerInstanceId': 'antigravity', 'model': MODEL, 'options': {'thought_level': 'high'}}},
    {'target': {'providerInstanceId': 'antigravity', 'model': MODEL, 'options': [
        {'id': 'thought_level', 'value': 'high'}, {'id': 'thought_level', 'value': 'medium'}]}},
])
def test_neon_hook_denies_different_launch(trial, changes):
    assert start(trial) == 0
    assert hook(trial, **changes) == DENIED
    assert 'dispatch_claim' not in json.loads(trial[2].read_bytes())['attempts'][ATTEMPT]


def test_neon_hook_and_cli_race_for_one_claim(trial):
    assert start(trial) == 0
    cli_args = trial[0].build_parser().parse_args(direct())
    ready = Barrier(2, timeout=10)

    def claim(call):
        ready.wait()
        try:
            return call() or ''
        except trial[0].Fail as err:
            return str(err)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(claim, [lambda: cli_args.func(cli_args), lambda: hook(trial)]))
    assert results == ['', CONSUMED]


def test_neon_direct_cli_denies_wrong_effort(trial, capsys):
    assert start(trial) == 0

    assert trial[0].main(direct(effort='high')) == 2
    assert DENIED in capsys.readouterr().err
    assert 'dispatch_claim' not in json.loads(trial[2].read_bytes())['attempts'][ATTEMPT]


def test_neon_failed_launch_retains_claim(trial, capsys):
    assert start(trial) == 0
    assert trial[0].main(direct()) == 0
    assert trial[0].main(['attempt-close', ATTEMPT, 'failed']) == 0
    row = json.loads(trial[2].read_bytes())['attempts'][ATTEMPT]
    assert (row['outcome'], row['dispatch_claim']['via']) == ('failed', 'direct')
    assert trial[0].main(direct()) == 2
    assert CONSUMED in capsys.readouterr().err


def test_neon_worker_can_check_checkout_only_after_claim(trial, capsys):
    assert start(trial) == 0
    check = ['attempt-check', ATTEMPT, '--checkout', '.', '--scope', 'agent-config']
    assert trial[0].main(check) == 2
    assert 'the Neon trial requires a dispatch claim' in capsys.readouterr().err
    assert hook(trial) == ''

    assert trial[0].main(check) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1])['observed']['scope'] == 'agent-config'


def test_neon_unchanged_head_with_dirty_files_cannot_claim(trial, candidate, capsys):
    assert start(trial) == 0
    git(candidate, 'config', 'status.showUntrackedFiles', 'no')
    (candidate / 'untracked.txt').write_text('candidate changed', encoding='utf-8')

    assert trial[0].main(direct()) == 2
    assert DENIED in capsys.readouterr().err


@pytest.mark.parametrize('after_reservation', [False, True])
def test_neon_refuses_open_play_gate(trial, capsys, after_reservation):
    if after_reservation:
        assert start(trial) == 0
    ledger = trial[2]
    data = json.loads(ledger.read_bytes()) if ledger.exists() else {}
    data['items'] = [
        {'id': 1182, 'repo': 'agent-config', 'state': 'blocked', 'depends_on': [99]},
        {'id': 99, 'repo': 'agent-config', 'state': 'queued', 'gate': 'play', 'title': 'Fixture gate'},
    ]
    ledger.parent.mkdir(exist_ok=True)
    ledger.write_text(json.dumps(data), encoding='utf-8')
    result = trial[0].main(direct()) if after_reservation else start(trial)
    assert result != 0
    assert 'blocked by play gate #99' in capsys.readouterr().err


def test_neon_receipt_does_not_dispatch_if_reserve_is_removed(trial):
    from t3_tool_gate import decide

    assert start(trial) == 0
    assert trial[0].main(['routing-set', 'normal']) == 0
    target = dict(providerInstanceId='antigravity', model=MODEL, options={'thought_level': 'medium'})
    payload = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': 'implementation', 'task': f'Worker attempt: {ATTEMPT}', 'target': target}}

    assert decide(payload, '', lambda: {}, lambda: '') == ('deny', 'reserve: Neon claims require reserve mode.')
