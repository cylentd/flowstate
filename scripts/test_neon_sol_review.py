"""Run the CLI and the installed hook adapter against a synthetic Neon delivery."""
import io
import json
import runpy
import sys
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from threading import Barrier

import pytest

from test_neon_trial import ATTEMPT as BUILD
from test_neon_trial import candidate, direct as claim_build, git, start as start_build  # noqa: F401
from test_worker_reserve import offline, reserve  # noqa: F401
from test_attempt_receipts import SCRIPT, brief

REVIEW = '1182-u5-neon-sol-review'
STAGE = 'w1-u5-neon-sol-review'
SOL = 'gpt-6.2-sol'
DENIED = 'reserve: Sol review is authorized only for the delivered 1182 U5 Neon trial.'
CONSUMED = 'reserve: this Sol review already has a dispatch claim.'
HOOK = SCRIPT.parents[1] / 'claude/hooks/t3-tool-gate.py'
THREAD_ENV = 'T3CODE_THREAD_ID'
BUILDER_THREAD = 'thread:delegated-task:fixture-builder'
REVIEWER_THREAD = 'thread:delegated-task:fixture-reviewer'
OTHER_THREAD = 'thread:delegated-task:fixture-other'
CHECK = ['attempt-check', REVIEW, '--checkout', '.', '--scope', 'agent-config']
BIND = ['attempt-bind-neon-review', REVIEW, '--thread', REVIEWER_THREAD]


def commit(checkout):
    git(checkout, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
        'commit', '--allow-empty', '-m', 'synthetic delivery')
    return git(checkout, 'rev-parse', 'HEAD')


@pytest.fixture
def review_runtime(monkeypatch):
    shared = SCRIPT.parents[1] / 'shared'
    monkeypatch.syspath_prepend(str(shared / 'skills'))
    monkeypatch.syspath_prepend(str(shared / 'hooks'))

    # Resolve the namespace before the CLI entry point can shadow it on sys.path.
    if not hasattr(sys.modules.get('flowstate'), '__path__'):
        monkeypatch.delitem(sys.modules, 'flowstate', raising=False)
    import_module('flowstate.scripts')
    import worker_routing_hook

    monkeypatch.syspath_prepend(str(shared / 'skills/flowstate/scripts'))
    from flowstate.scripts import flowstate

    return flowstate, (flowstate.worker_routing, worker_routing_hook.worker_routing)


@pytest.fixture
def ready_candidate(candidate, reserve, monkeypatch, review_runtime):
    flowstate, policies = review_runtime
    store = reserve / '.agent-conductor'
    trial = flowstate, None, store / 'ledger.json'
    base = git(candidate, 'rev-parse', 'HEAD')
    monkeypatch.setenv('FLOWSTATE_DIR', str(store))
    monkeypatch.chdir(candidate)
    for policy in policies:
        monkeypatch.setattr(policy, 'NEON_REVISION', base)
    return trial, policies


@pytest.fixture
def delivered(ready_candidate, candidate, reserve, monkeypatch):
    trial, policies = ready_candidate
    cli = trial[0].main
    assert start_build(trial) == 0
    assert cli(claim_build()) == 0
    assert cli(['attempt-check', BUILD, '--checkout', '.', '--scope', 'agent-config']) == 0
    revision = commit(candidate)
    report = reserve / 'delivery.txt'
    report.write_text(f'Delivered {revision}\n', encoding='utf-8')
    with monkeypatch.context() as worker:
        worker.setenv(THREAD_ENV, BUILDER_THREAD)
        assert cli(['attempt-deliver', BUILD, '--checkout', '.', '--report', str(report)]) == 0
    for policy in policies:
        monkeypatch.setattr(policy, 'NEON_REVIEW_REVISION', revision)
    return trial


def start(trial, attempt=REVIEW, **changes):
    fields = dict(task='1182', stage=STAGE, kind='review', scope='agent-config', checkout='.',
                  provider='codex', model=SOL, reasoning_effort='medium', builder_attempt=BUILD)
    fields.update(changes)
    flags = [part for key, value in fields.items() if value is not None
             for part in (f'--{key.replace("_", "-")}', value)]
    return trial[0].main(['attempt-start', attempt, '--brief', brief(trial[2].parent.parent, attempt), *flags])


def direct(**changes):
    fields = dict(provider_instance='codex', model=SOL, reasoning_effort='medium', role='review')
    fields.update(changes)
    return ['attempt-claim-neon-review', REVIEW, *[part for key, value in fields.items()
            for part in (f'--{key.replace("_", "-")}', value)]]


def hook(monkeypatch, capsys, **changes):
    capsys.readouterr()
    request = dict(role='review', isolation='shared', task=f'Worker attempt: {REVIEW}', target={
        'providerInstanceId': 'codex', 'model': SOL, 'options': {'reasoningEffort': 'medium'}})
    request.update(changes)
    payload = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': request}
    with monkeypatch.context() as isolated:
        isolated.setattr(sys, 'stdin', io.StringIO(json.dumps(payload)))
        runpy.run_path(str(HOOK), run_name='__main__')
    output = capsys.readouterr().out
    return json.loads(output)['hookSpecificOutput']['permissionDecisionReason'] if output else ''


def rows(trial):
    return json.loads(trial[2].read_bytes())['attempts']


@pytest.mark.parametrize('via', ['direct', 't3'])
def test_delivered_trial_allows_one_medium_review(delivered, capsys, monkeypatch, via):
    cli = delivered[0].main
    assert start(delivered) == 0, capsys.readouterr().err
    result = cli(direct()) if via == 'direct' else hook(monkeypatch, capsys)
    assert result == (0 if via == 'direct' else '')
    assert rows(delivered)[REVIEW]['dispatch_claim']['via'] == via
    assert cli(BIND) == 0
    monkeypatch.setenv(THREAD_ENV, REVIEWER_THREAD)
    assert cli(CHECK) == 0


def test_check_rejects_review_without_dispatch_claim(delivered, capsys):
    assert start(delivered) == 0
    assert delivered[0].main(CHECK) == 2
    assert 'requires a dispatch claim' in capsys.readouterr().err


@pytest.fixture
def claimed_review(delivered):
    cli = delivered[0].main
    assert start(delivered) == 0
    assert cli(direct()) == 0
    return cli


def test_review_check_requires_lead_binding(claimed_review, monkeypatch, capsys):
    monkeypatch.setenv(THREAD_ENV, REVIEWER_THREAD)
    assert claimed_review(CHECK) == 2
    assert 'reviewer is not bound' in capsys.readouterr().err


def test_review_binding_excludes_builder_and_is_immutable(claimed_review, capsys):
    assert claimed_review(['attempt-bind-neon-review', REVIEW, '--thread', BUILDER_THREAD]) == 2
    assert 'fresh reviewer' in capsys.readouterr().err
    assert claimed_review(BIND) == 0
    assert claimed_review(['attempt-bind-neon-review', REVIEW, '--thread', OTHER_THREAD]) == 2
    assert 'reviewer is already bound' in capsys.readouterr().err


def test_worker_cannot_assign_reviewer(claimed_review, delivered, monkeypatch):
    monkeypatch.setenv(THREAD_ENV, OTHER_THREAD)
    assert claimed_review(BIND) != 0
    assert 'reviewer_thread' not in rows(delivered)[REVIEW]


@pytest.mark.parametrize('thread', [BUILDER_THREAD, OTHER_THREAD, ''])
def test_foreign_worker_cannot_check_in(claimed_review, monkeypatch, capsys, thread):
    assert claimed_review(BIND) == 0
    monkeypatch.setenv(THREAD_ENV, thread)
    assert claimed_review(CHECK) == 2
    assert 'bound reviewer may check in' in capsys.readouterr().err


def test_bound_reviewer_can_check_in_only_once(claimed_review, monkeypatch, capsys):
    assert claimed_review(BIND) == 0
    monkeypatch.setenv(THREAD_ENV, REVIEWER_THREAD)
    assert claimed_review(CHECK) == 0
    assert claimed_review(CHECK) == 2
    assert 'reviewer already checked in' in capsys.readouterr().err


@pytest.mark.parametrize('thread,result', [(REVIEWER_THREAD, 0), (BUILDER_THREAD, 2), (OTHER_THREAD, 2), ('', 2)])
def test_only_bound_reviewer_can_deliver(claimed_review, delivered, reserve, monkeypatch, thread, result):
    assert claimed_review(BIND) == 0
    monkeypatch.setenv(THREAD_ENV, REVIEWER_THREAD)
    assert claimed_review(CHECK) == 0
    monkeypatch.setenv(THREAD_ENV, thread)
    report = reserve / 'review.txt'
    report.write_text('Review verdict', encoding='utf-8')
    assert claimed_review(['attempt-deliver', REVIEW, '--checkout', '.', '--report', str(report)]) == result
    assert rows(delivered)[REVIEW].get('delivered_thread') == (REVIEWER_THREAD if result == 0 else None)


def test_bound_reviewer_cannot_deliver_after_checkout_changes(claimed_review, candidate, reserve, monkeypatch):
    assert claimed_review(BIND) == 0
    monkeypatch.setenv(THREAD_ENV, REVIEWER_THREAD)
    assert claimed_review(CHECK) == 0
    commit(candidate)
    report = reserve / 'review.txt'
    report.write_text('Review verdict', encoding='utf-8')
    assert claimed_review(['attempt-deliver', REVIEW, '--checkout', '.', '--report', str(report)]) == 2


@pytest.mark.parametrize('changes', [
    {'scope': 'other'}, {'stage': 'review'}, {'task': '1245'}, {'kind': 'validate'},
    {'model': 'gpt-6.3-astra'}, {'provider': 'openai'}, {'reasoning_effort': 'high'},
    {'reasoning_effort': None}, {'builder_attempt': 'other-build'},
])
def test_reservation_requires_the_fixed_review_route(delivered, capsys, changes):
    assert start(delivered, **changes) == 2
    assert DENIED in capsys.readouterr().err
    assert REVIEW not in rows(delivered)


@pytest.mark.parametrize('field', ['dispatch_claim', 'delivered', 'observed'])
@pytest.mark.parametrize('after_reservation', [False, True])
def test_review_requires_verified_delivered_source(delivered, capsys, field, after_reservation):
    if after_reservation:
        assert start(delivered) == 0
    ledger = delivered[2]
    data = json.loads(ledger.read_bytes())
    del data['attempts'][BUILD][field]
    ledger.write_text(json.dumps(data), encoding='utf-8')

    result = delivered[0].main(direct()) if after_reservation else start(delivered)
    assert result == 2
    assert DENIED in capsys.readouterr().err
    assert 'dispatch_claim' not in rows(delivered).get(REVIEW, {})


@pytest.mark.parametrize('changes', [{'role': 'implementation'}, {'model': 'gpt-6.3-astra'},
                                     {'reasoning_effort': 'high'}, {'provider_instance': 'claudeAgent'}])
def test_hookless_claim_checks_role_and_target(delivered, capsys, changes):
    assert start(delivered) == 0
    assert delivered[0].main(direct(**changes)) == 2
    assert DENIED in capsys.readouterr().err
    assert 'dispatch_claim' not in rows(delivered)[REVIEW]


@pytest.mark.parametrize('changes', [
    {'role': 'implementation'}, {'isolation': 'worktree'},
    {'target': {'providerInstanceId': 'codex', 'model': 'gpt-6.3-astra', 'options': {'reasoningEffort': 'medium'}}},
    {'target': {'providerInstanceId': 'codex', 'model': SOL, 'options': {'reasoningEffort': 'high'}}},
    {'target': {'providerInstanceId': 'codex', 'model': SOL, 'options': [
        {'id': 'reasoningEffort', 'value': 'high'}, {'id': 'reasoningEffort', 'value': 'medium'}]}},
])
def test_hook_checks_role_isolation_and_target(delivered, capsys, monkeypatch, changes):
    assert start(delivered) == 0
    assert hook(monkeypatch, capsys, **changes) == DENIED
    assert 'dispatch_claim' not in rows(delivered)[REVIEW]


def change_candidate(candidate, reserve, monkeypatch, change):
    if change == 'dirty':
        git(candidate, 'config', 'status.showUntrackedFiles', 'no')
        (candidate / 'untracked.txt').write_text('dirty', encoding='utf-8')
    elif change == 'revision':
        commit(candidate)
    elif change == 'worktree':
        git(candidate, 'worktree', 'add', '--force', reserve / 'other', '1182-w1-status')
        monkeypatch.chdir(reserve / 'other')
    else:
        git(candidate, 'clone', '--local', '.', reserve / 'other')
        monkeypatch.chdir(reserve / 'other')


@pytest.mark.parametrize('change', ['dirty', 'revision', 'worktree', 'repo'])
def test_reservation_requires_the_same_clean_candidate(delivered, candidate, reserve, monkeypatch, capsys, change):
    change_candidate(candidate, reserve, monkeypatch, change)

    assert start(delivered) == 2
    assert DENIED in capsys.readouterr().err
    assert REVIEW not in rows(delivered)


@pytest.mark.parametrize('change', ['dirty', 'revision', 'worktree', 'repo'])
def test_claim_requires_the_same_clean_candidate(delivered, candidate, reserve, monkeypatch, capsys, change):
    assert start(delivered) == 0
    change_candidate(candidate, reserve, monkeypatch, change)

    assert delivered[0].main(direct()) == 2
    assert DENIED in capsys.readouterr().err
    assert 'dispatch_claim' not in rows(delivered)[REVIEW]


def test_review_requires_the_delivered_head_to_have_the_trial_base_as_sole_parent(
        delivered, candidate, monkeypatch, capsys):
    monkeypatch.setattr(delivered[0].worker_routing, 'NEON_REVIEW_REVISION', commit(candidate))

    assert start(delivered) == 2
    assert DENIED in capsys.readouterr().err


@pytest.mark.parametrize('field,value', [('stage', 'review'), ('reasoning_effort', 'high'), ('kind', 'validate')])
def test_claim_rechecks_the_reserved_route(delivered, capsys, field, value):
    assert start(delivered) == 0
    ledger = delivered[2]
    data = json.loads(ledger.read_bytes())
    data['attempts'][REVIEW][field] = value
    ledger.write_text(json.dumps(data), encoding='utf-8')

    assert delivered[0].main(direct()) == 2
    assert DENIED in capsys.readouterr().err


def test_claim_requires_a_review_reservation(delivered, monkeypatch, capsys):
    assert hook(monkeypatch, capsys) == DENIED
    assert REVIEW not in rows(delivered)


def test_hook_and_cli_compete_for_the_same_claim(delivered, capsys, monkeypatch):  # shape: allow both claimants share one barrier
    assert start(delivered) == 0
    args = delivered[0].build_parser().parse_args(direct())
    barrier = Barrier(2, timeout=10)

    def claim():
        barrier.wait()
        try:
            return args.func(args) or ''
        except delivered[0].Fail as err:
            return str(err)

    with ThreadPoolExecutor(max_workers=1) as pool:
        contender = pool.submit(claim)
        barrier.wait()
        outcomes = sorted([hook(monkeypatch, capsys), contender.result()])
    assert outcomes == ['', CONSUMED]


def test_failed_launch_keeps_claim(delivered, capsys):
    cli = delivered[0].main
    assert start(delivered) == 0
    assert cli(direct()) == 0
    assert cli(['attempt-close', REVIEW, 'failed']) == 0
    assert cli(direct()) == 2
    assert CONSUMED in capsys.readouterr().err
    assert rows(delivered)[REVIEW]['dispatch_claim']['via'] == 'direct'


def test_review_cannot_fall_back_after_switching_out_of_reserve(delivered):
    cli = delivered[0].main
    assert start(delivered) == 0
    assert cli(direct()) == 0
    assert cli(['routing-set', 'normal']) == 0

    assert cli(['attempt-fallback', REVIEW, '--error', 'HTTP 429', '--builder-provider', 'codex']) == 4


def test_hook_denies_special_review_after_reserve_is_removed(delivered, monkeypatch, capsys):
    assert start(delivered) == 0
    assert delivered[0].main(['routing-set', 'normal']) == 0

    assert hook(monkeypatch, capsys) == 'reserve: Sol review claims require reserve mode.'


def test_ordinary_reserve_review_still_requires_astra(delivered):
    assert start(delivered, 'other-sol', reasoning_effort=None) == 2
    assert start(delivered, 'other-astra', model='gpt-6.3-astra', reasoning_effort=None) == 0
