"""Offline checks of the Flowstate reserve switch and dispatch boundaries."""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import pytest

from test_attempt_receipts import SCRIPT, brief

FLOWSTATE_CLI = SCRIPT.parents[1] / 'shared/skills/flowstate/scripts/flowstate.py'
WORKER_TASK = f"Worker attempt: worker\npython '{FLOWSTATE_CLI.as_posix()}' attempt-check worker --checkout . --scope fixture"

DESIGN = 'claude-fable-5-2'
OPUS = 'claude-opus-5-5'
ART_LINE = 'Art direction: spec: the lighthouse look, done when the spec file lists its keyframes.'
LUNA = 'gpt-6-luna'
SOL = 'gpt-6.2-sol'
ASTRA = 'gpt-6.3-astra'
SONNET = 'claude-sonnet-5-5'
CLAUDE_RESERVE_DENIAL = ('reserve: Claude is available only for an authorized Fable design, '
                         'Opus art direction or the taste-reviewer.')
FABLE_CLAIM_DENIAL = 'This Fable attempt already has a dispatch claim.'
SOL_DESIGN_DENIAL = 'Sol is unavailable for visual work. Select a design model in shared/model-routing.md.'
FABLE_STAMP = '2026-12-16T19:00:00Z'
CLOCK_ENV = 'FLOWSTATE_FABLE_TEST_STAMP'
CLOCK_RUNNER = """
import datetime
import os
import runpy
import sys
import time
from pathlib import Path

stamp = datetime.datetime.fromisoformat(os.environ['FLOWSTATE_FABLE_TEST_STAMP'])

class FixtureDatetime(datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        return stamp.astimezone(tz) if tz else stamp.replace(tzinfo=None)

datetime.datetime = FixtureDatetime
time.time = stamp.timestamp
sys.argv.pop(0)
sys.path.insert(0, str(Path(sys.argv[0]).parent))
runpy.run_path(sys.argv[0], run_name='__main__')
"""


@pytest.fixture
def offline(tmp_path, monkeypatch):
    for key in ('HOME', 'USERPROFILE', 'FLOWSTATE_DIR'):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.delenv('T3CODE_THREAD_ID', raising=False)
    monkeypatch.setenv('AGENT_HOOK_WARN_LOG', str(tmp_path / 'warnings.jsonl'))
    return tmp_path


def script_command(script, *args):
    launcher = [sys.executable, '-c', CLOCK_RUNNER] if os.environ.get(CLOCK_ENV) else [sys.executable]
    return [*launcher, script, *args]


def cli(*args):
    return subprocess.run(script_command(SCRIPT, *args), capture_output=True, text=True)


def start(home, attempt, kind, provider, model, *args, brief_path=None):
    return cli('attempt-start', attempt, '--task', '1237', '--stage', kind, '--scope', 'fixture',
               '--checkout', SCRIPT.parent, '--provider', provider, '--model', model,
               '--brief', brief_path or brief(home, attempt), *args)


@pytest.fixture
def reserve(offline):
    config = offline / '.flowstate/config.json'
    config.parent.mkdir()
    config.write_text('{"worker_routing_mode": "reserve"}', encoding='utf-8')
    return offline


def test_switch_preserves_user_config_and_defaults_to_normal(offline):
    config = offline / '.flowstate/config.json'
    config.parent.mkdir()
    config.write_text('{"store": "repo", "routing_doc": "notes.md"}', encoding='utf-8')

    before = cli('routing-status')
    switch = cli('routing-set', 'reserve')
    after = cli('routing-status')

    assert (before.returncode, before.stdout.strip()) == (0, 'normal')
    assert (switch.returncode, switch.stdout.strip()) == (0, 'reserve')
    assert (after.returncode, after.stdout.strip()) == (0, 'reserve')
    assert json.loads(config.read_bytes()) == {
        'store': 'repo', 'routing_doc': 'notes.md', 'worker_routing_mode': 'reserve'}


@pytest.mark.parametrize('model', [SOL, 'Sol'])
def test_normal_refuses_sol_design_receipt_before_writing(offline, model):
    failure = start(offline, 'blocked', 'design', 'codex', model)

    assert (failure.returncode, failure.stderr.strip()) == (2, f'conductor-ledger: {SOL_DESIGN_DENIAL}')
    assert not (offline / 'ledger.json').exists()


def test_reserve_refuses_sol_design_receipt_before_writing(reserve):
    failure = start(reserve, 'blocked', 'design', 'codex', SOL)

    assert (failure.returncode, failure.stderr.strip()) == (2, f'conductor-ledger: reserve: {SOL_DESIGN_DENIAL}')
    assert not (reserve / 'ledger.json').exists()


def test_reserve_refuses_sol_design_dispatch_even_with_matching_old_receipt(reserve):
    assert start(reserve, 'worker', 'design', 'codex', ASTRA).returncode == 0
    ledger_path = reserve / 'ledger.json'
    data = json.loads(ledger_path.read_bytes())
    data['attempts']['worker']['model'] = SOL
    ledger_path.write_text(json.dumps(data), encoding='utf-8')
    request = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': 'design', 'task': 'Worker attempt: worker',
        'target': {'providerInstanceId': 'codex', 'model': SOL}}}

    assert denied(hook('t3-tool-gate', request)) == f'reserve: {SOL_DESIGN_DENIAL}'


@pytest.mark.parametrize('kind,provider,model', [
    ('build', 'claude', SONNET), ('other', 'codex', 'gpt-unsupported'),
    ('review', 'codex', SOL), ('design', 'claude', DESIGN),
])
def test_reserve_refuses_wrong_route_before_writing(reserve, kind, provider, model):
    failure = start(reserve, 'blocked', kind, provider, model)
    assert failure.returncode == 2
    assert 'reserve' in failure.stderr
    assert not (reserve / 'ledger.json').exists()


@pytest.mark.parametrize('error', ['HTTP 400', 'HTTP 429'])
def test_fallback_rereads_switch_and_queues_gpt_failure(offline, error):
    assert start(offline, 'first', 'build', 'codex', SOL).returncode == 0
    assert cli('routing-set', 'reserve').returncode == 0
    before = (offline / 'ledger.json').read_bytes()

    refused = cli('attempt-fallback', 'first', '--error', error)

    assert (refused.returncode, json.loads(refused.stdout)['action']) == (4, 'no-target')
    assert (offline / 'ledger.json').read_bytes() == before


def test_reserve_retries_a_legacy_claude_attempt_on_gpt(offline):
    assert start(offline, 'first', 'build', 'claude', SONNET).returncode == 0
    assert cli('routing-set', 'reserve').returncode == 0

    retry = cli('attempt-fallback', 'first', '--error', 'HTTP 429')

    assert retry.returncode == 0, retry.stderr
    assert json.loads(retry.stdout)['model'] == SOL
    assert start(offline, 'second', 'build', 'codex', SOL).returncode == 0


@pytest.mark.parametrize('kind', ['qa', 'lookup', 'summary'])
def test_AC_1315_1_mechanical_receipts_choose_luna(reserve, kind):
    refused = start(reserve, 'wrong', kind, 'codex', SOL)
    accepted = start(reserve, 'worker', kind, 'codex', LUNA)

    assert (refused.returncode, accepted.returncode) == (2, 0)
    assert set(json.loads((reserve / 'ledger.json').read_bytes())['attempts']) == {'worker'}


@pytest.mark.parametrize('classification', ['docs-only', 'trivial'])
def test_AC_1315_1_luna_build_records_brief_criterion(reserve, classification):
    path = reserve / 'scoped.md'
    criterion = f'Small build: {classification}: update the stale command in the guide.'
    path.write_text(f'Worker attempt: worker\n{criterion}\n', encoding='utf-8')

    result = start(reserve, 'worker', 'build', 'codex', LUNA, brief_path=path)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['small_build'] == criterion
    request = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': 'implementation', 'task': 'Worker attempt: worker',
        'target': {'providerInstanceId': 'codex', 'model': LUNA}}}
    assert hook('t3-tool-gate', request) == {}


def test_AC_1315_1_luna_build_requires_a_brief_criterion(reserve):
    result = start(reserve, 'worker', 'build', 'codex', LUNA)

    assert result.returncode == 2
    assert 'Small build:' in result.stderr


@pytest.mark.parametrize('kind,expected', [('qa', LUNA), ('lookup', LUNA), ('summary', LUNA), ('build', SOL)])
def test_AC_1315_1_legacy_fallback_can_start_a_reserve_receipt(offline, kind, expected):
    former = SONNET if kind != 'build' else 'claude-haiku-5-5'
    assert start(offline, 'first', kind, 'claude', former).returncode == 0
    assert cli('routing-set', 'reserve').returncode == 0

    retry = cli('attempt-fallback', 'first', '--error', 'HTTP 429')

    assert retry.returncode == 0, retry.stderr
    model = json.loads(retry.stdout)['model']
    assert model == expected
    assert start(offline, 'second', kind, 'codex', model).returncode == 0


def test_AC_1315_1_old_qa_receipt_can_deliver_but_cannot_launch(reserve):
    assert start(reserve, 'worker', 'qa', 'codex', LUNA).returncode == 0
    ledger = reserve / 'ledger.json'
    data = json.loads(ledger.read_bytes())
    data['attempts']['worker']['model'] = SOL
    ledger.write_text(json.dumps(data), encoding='utf-8')
    request = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': 'test', 'task': 'Worker attempt: worker', 'target': {'providerInstanceId': 'codex', 'model': SOL}}}

    assert 'supported Codex model' in denied(hook('t3-tool-gate', request))
    report = reserve / 'report.md'
    report.write_text('QA fixture passed.\n', encoding='utf-8')
    assert cli('attempt-check', 'worker', '--checkout', SCRIPT.parent, '--scope', 'fixture').returncode == 0
    assert cli('attempt-deliver', 'worker', '--checkout', SCRIPT.parent, '--report', report).returncode == 0


def test_same_provider_review_needs_builder_receipt(reserve):
    assert start(reserve, 'build', 'build', 'codex', SOL).returncode == 0
    assert cli('attempt-check', 'build', '--checkout', SCRIPT.parent, '--scope', 'fixture').returncode == 0
    assert cli('attempt-close', 'build', 'accepted').returncode == 0

    denied = start(reserve, 'review', 'review', 'codex', ASTRA)
    review = start(reserve, 'review', 'review', 'codex', ASTRA, '--builder-attempt', 'build')

    assert 'builder attempt' in denied.stderr
    assert review.returncode == 0, review.stderr
    assert json.loads(review.stdout)['builder_attempt'] == 'build'


def test_review_rejects_lookup_as_author(reserve):
    assert start(reserve, 'lookup', 'lookup', 'codex', LUNA).returncode == 0
    assert cli('attempt-check', 'lookup', '--checkout', SCRIPT.parent, '--scope', 'fixture').returncode == 0
    assert cli('attempt-close', 'lookup', 'accepted').returncode == 0

    review = start(reserve, 'review', 'review', 'codex', ASTRA, '--builder-attempt', 'lookup')

    assert (review.returncode, review.stderr.strip()) == (
        2, 'conductor-ledger: reserve: independent review or validation requires a verified builder attempt '
        'for the same unit (--builder-attempt)')


@pytest.mark.parametrize('kind, role', [('design', 'design'), ('review', 'review'), ('validate', 'review')])
def test_reserve_accepts_the_catalog_astra_in_receipts_and_dispatch(reserve, monkeypatch, kind, role):
    model = 'gpt-6.4-astra'
    monkeypatch.setenv('CODEX_HOME', str(reserve))
    (reserve / 'models_cache.json').write_text(json.dumps({'models': [{'slug': model}]}), encoding='utf-8')
    assert start(reserve, 'build', 'build', 'codex', SOL).returncode == 0
    assert cli('attempt-check', 'build', '--checkout', SCRIPT.parent, '--scope', 'fixture').returncode == 0
    assert cli('attempt-close', 'build', 'accepted').returncode == 0

    receipt = start(reserve, 'worker', kind, 'codex', model, '--builder-attempt', 'build')
    assert receipt.returncode == 0, receipt.stderr
    target = {'providerInstanceId': 'codex', 'model': model, 'options': {'reasoningEffort': 'medium'}}
    assert hook('t3-tool-gate', {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': role, 'task': 'Worker attempt: worker', 'target': target,
    }}) == {}


@pytest.fixture
def fable_clock(monkeypatch):
    monkeypatch.setenv(CLOCK_ENV, FABLE_STAMP)
    monkeypatch.setenv('T3_TOOL_GATE_TODAY', FABLE_STAMP.split('T')[0])


def grant_fable(home, attempt):
    """Seed via the CLI so dispatch tests exercise the actual grant and receipt format."""
    env = dict(os.environ, T3CODE_THREAD_ID='fixture-orchestrator')
    command = script_command(SCRIPT)
    registration = subprocess.run([*command, 'orchestrator', '--session', 't3:fixture-orchestrator'],
                                  env=env, capture_output=True, text=True)
    assert registration.returncode == 0, registration.stderr
    data = json.loads((home / 'ledger.json').read_bytes())
    if not data['items']:
        data['items'].append(dict(id=1237, repo='fixture', title='Fable design', state='queued'))
        (home / 'ledger.json').write_text(json.dumps(data), encoding='utf-8')
    result = subprocess.run([*command, 'fable-grant', '1237', attempt, '--provider', 'claude', '--model', DESIGN],
                            env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.usefixtures('fable_clock')
def test_authorized_fable_is_once_per_unit_without_monitor_flag(reserve):
    grant_fable(reserve, 'fable')
    assert start(reserve, 'fable', 'design', 'claude', DESIGN).returncode == 0
    assert cli('attempt-close', 'fable', 'failed').returncode == 0

    grant_fable(reserve, 'repeat')
    repeated = start(reserve, 'repeat', 'design', 'claude', DESIGN)

    assert 'Fable attempt already recorded' in repeated.stderr
    split = cli('attempt-split')
    assert json.loads(split.stdout)['fixture'] == {'claude': 1, 'codex': 0, 'other': 0, 'flagged': []}


def test_t3_gate_reloads_mode_before_delegate(offline):
    payload = dict(tool_name='mcp__t3-code__delegate_task', tool_input={
        'role': 'implementation', 'target': {'providerInstanceId': 'claudeAgent', 'model': SONNET}})

    assert hook('t3-tool-gate', payload) == {}
    assert cli('routing-set', 'reserve').returncode == 0
    assert denied(hook('t3-tool-gate', payload)).startswith('reserve:')


def test_native_gate_rejects_implicit_claude_under_reserve(reserve):
    payload = {'tool_name': 'Agent', 'tool_input': {'subagent_type': 'builder'}}
    assert denied(hook('agent-gate', payload)).startswith('reserve:')


@pytest.mark.parametrize('role,kind,model', [
    ('general', 'other', ASTRA), ('implementation', 'build', SOL),
    ('design', 'design', DESIGN), ('design', 'design', ASTRA),
])
@pytest.mark.usefixtures('fable_clock')
def test_t3_adapter_allows_only_matching_reserve_targets(reserve, role, kind, model):
    provider, instance = ('claude', 'claudeAgent') if model == DESIGN else ('codex', 'codex')
    if model == DESIGN:
        grant_fable(reserve, 'worker')
    assert start(reserve, 'worker', kind, provider, model).returncode == 0
    target = {'providerInstanceId': instance, 'model': model}
    request = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': role, 'task': WORKER_TASK, 'target': target}}

    assert hook('t3-tool-gate', request) == {}
    target['model'] = 'unsupported'
    assert denied(hook('t3-tool-gate', request)).startswith('reserve:')


@pytest.mark.parametrize('role,kind,model', [
    ('design', 'build', SOL), ('implementation', 'design', ASTRA),
])
def test_t3_design_role_requires_a_design_receipt(reserve, role, kind, model):
    assert start(reserve, 'worker', kind, 'codex', model).returncode == 0
    request = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': role, 'task': 'Worker attempt: worker',
        'target': {'providerInstanceId': 'codex', 'model': model}}}

    assert denied(hook('t3-tool-gate', request)) == 'reserve: design dispatch requires a matching design attempt.'


def hook(name, payload):
    path = SCRIPT.parents[1] / f'claude/hooks/{name}.py'
    done = subprocess.run(script_command(path), input=json.dumps(payload), capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout or '{}')


def denied(result):
    output = result['hookSpecificOutput']
    assert output['permissionDecision'] == 'deny'
    return output['permissionDecisionReason']


@pytest.mark.usefixtures('fable_clock')
def test_native_adapter_requires_recorded_fable_authorization(reserve):
    request = {'tool_input': {'subagent_type': 'designer', 'model': 'fable', 'prompt': 'Worker attempt: fable'}}
    assert 'matching Fable grant is required' in denied(hook('agent-gate', request))
    grant_fable(reserve, 'fable')
    assert start(reserve, 'fable', 'design', 'claude', DESIGN).returncode == 0

    assert hook('agent-gate', request) == {}


@pytest.mark.parametrize('mode', ['normal', 'reserve'])
@pytest.mark.parametrize('model', ['Fable', ' fable ', 'CLAUDE-FABLE-5-2'])
@pytest.mark.usefixtures('fable_clock')
def test_native_fable_spellings_leave_grant_available(offline, mode, model):
    assert cli('routing-set', mode).returncode == 0
    grant_fable(offline, 'worker')
    assert start(offline, 'worker', 'design', 'claude', DESIGN).returncode == 0
    request = {'tool_input': {'subagent_type': 'designer', 'model': model, 'prompt': 'Worker attempt: worker'}}

    assert 'requires the exact Claude provider and model' in denied(hook('agent-gate', request))
    request['tool_input']['model'] = DESIGN
    assert hook('agent-gate', request) == {}


@pytest.mark.parametrize('mode', ['normal', 'reserve'])
@pytest.mark.parametrize('instance,model', [('codex', DESIGN), ('claudeAgent', 'fable'), (None, DESIGN)])
@pytest.mark.usefixtures('fable_clock')
def test_t3_fable_target_mismatch_leaves_grant_available(offline, mode, instance, model):
    assert cli('routing-set', mode).returncode == 0
    grant_fable(offline, 'worker')
    assert start(offline, 'worker', 'design', 'claude', DESIGN).returncode == 0
    target = dict(providerInstanceId=instance, model=model)
    request = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': 'design', 'task': WORKER_TASK, 'target': target}}

    assert 'requires the exact Claude provider and model' in denied(hook('t3-tool-gate', request))
    target.update(providerInstanceId='claudeAgent', model=DESIGN)
    assert hook('t3-tool-gate', request) == {}


@pytest.mark.usefixtures('fable_clock')
def test_budget_t3_policy_allowing_fable_still_requires_grant(offline):
    assert cli('routing-set', 'budget').returncode == 0
    policy = {'allow': {'claudeAgent': {'models': [DESIGN], 'roles': ['design']}}}
    config = offline / '.flowstate/routing.json'
    config.write_text(json.dumps({'modes': {'budget': policy}}), encoding='utf-8')
    target = dict(providerInstanceId='claudeAgent', model=DESIGN)
    request = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': 'design', 'task': 'Worker attempt: worker', 'target': target}}

    assert 'matching Fable grant is required' in denied(hook('t3-tool-gate', request))


@pytest.mark.parametrize('today,reason,audit_rule', [
    ('2026-12-06', CLAUDE_RESERVE_DENIAL, 'worker_routing_mode'),
    ('2026-12-07', 'Workers never delegate', 'nested_dispatch'),
])
def test_reserve_claude_remains_blocked_during_nested_rollout(reserve, monkeypatch, today, reason, audit_rule):
    monkeypatch.setenv('T3_TOOL_GATE_TODAY', today)
    request = {'agent_id': 'fixture', 'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': 'implementation', 'target': {'providerInstanceId': 'claudeAgent', 'model': SONNET}}}

    result = hook('t3-tool-gate', request)

    assert denied(result).startswith(reason)
    event = json.loads((reserve / 'warnings.jsonl').read_text(encoding='utf-8'))
    assert (event['mode'], event['rule']) == ('block', audit_rule)


def dispatch_fable(route):
    prompt = 'Worker attempt: worker'
    if route == 'direct':
        result = cli('attempt-claim-fable', 'worker')
        return '' if result.returncode == 0 else result.stderr.strip().removeprefix('conductor-ledger: ')
    if route == 'native':
        outcome = hook('agent-gate', {'tool_input': {
            'subagent_type': 'designer', 'model': 'fable', 'prompt': prompt}})
    else:
        outcome = hook('t3-tool-gate', {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
            'role': 'design', 'task': WORKER_TASK,
            'target': {'providerInstanceId': 'claudeAgent', 'model': DESIGN}}})
    return denied(outcome) if outcome else ''


@pytest.mark.parametrize('routes', [
    ('t3', 't3'), ('native', 'native'), ('direct', 'direct'), ('t3', 'native', 'direct'),
])
@pytest.mark.usefixtures('fable_clock')
def test_concurrent_fable_dispatches_share_one_claim(reserve, routes):
    grant_fable(reserve, 'worker')
    assert start(reserve, 'worker', 'design', 'claude', DESIGN).returncode == 0
    barrier = Barrier(len(routes), timeout=10)

    def dispatch(route):
        barrier.wait()
        return dispatch_fable(route)

    with ThreadPoolExecutor(max_workers=len(routes)) as executor:
        outcomes = sorted(executor.map(dispatch, routes))

    assert outcomes == [''] + [FABLE_CLAIM_DENIAL] * (len(routes) - 1)


@pytest.mark.usefixtures('fable_clock')
def test_direct_fable_claim_persists_audit_on_close(reserve):
    grant_fable(reserve, 'worker')
    assert start(reserve, 'worker', 'design', 'claude', DESIGN).returncode == 0
    assert dispatch_fable('direct') == ''
    assert cli('attempt-close', 'worker', 'failed').returncode == 0

    row = json.loads((reserve / 'ledger.json').read_bytes())['attempts']['worker']

    assert row['dispatch_claim']['via'] == 'direct'
    assert row['dispatch_claim']['at'] >= row['started']


@pytest.mark.usefixtures('fable_clock')
def test_failed_fable_claim_write_preserves_authorization(reserve, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parents[1] / 'shared/skills/flowstate/scripts'))
    from flowstate_core import attempt_receipts, worker_routing

    grant_fable(reserve, 'worker')
    assert start(reserve, 'worker', 'design', 'claude', DESIGN).returncode == 0
    before = (reserve / 'ledger.json').read_bytes()
    with monkeypatch.context() as scoped:
        scoped.setattr('os.replace', Mock(side_effect=OSError('fixture replacement failure')))
        scoped.setattr(attempt_receipts, 'now', lambda: FABLE_STAMP)
        with pytest.raises(worker_routing.Fail, match='Could not record the Fable dispatch claim'):
            worker_routing.claim_fable('worker', via='direct')

    assert (reserve / 'ledger.json').read_bytes() == before
    assert dispatch_fable('direct') == ''


def test_t3_review_uses_fresh_astra_delegate_at_medium(reserve):
    assert start(reserve, 'build', 'build', 'codex', SOL).returncode == 0
    assert cli('attempt-check', 'build', '--checkout', SCRIPT.parent, '--scope', 'fixture').returncode == 0
    assert start(reserve, 'review', 'review', 'codex', ASTRA, '--builder-attempt', 'build').returncode == 0
    target = dict(providerInstanceId='codex', model=ASTRA, options={'reasoningEffort': 'medium'})
    request = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': 'review', 'task': 'Worker attempt: review', 'target': target}}

    assert hook('t3-tool-gate', request) == {}
    target['options']['reasoningEffort'] = 'high'
    assert 'Medium effort' in denied(hook('t3-tool-gate', request))


def test_worker_cannot_change_mode_with_private_ledger(reserve, monkeypatch):
    monkeypatch.setenv('T3CODE_THREAD_ID', 'thread:delegated-task:fixture')

    result = cli('routing-set', 'normal')

    assert result.returncode == 5
    assert 'only the Lead or user' in result.stderr
    assert cli('routing-status').stdout.strip() == 'reserve'


def test_invalid_mode_blocks_dispatch_and_can_be_fixed(offline):
    config = offline / '.flowstate/config.json'
    config.parent.mkdir()
    config.write_text('{"worker_routing_mode": "typo"}', encoding='utf-8')

    assert cli('routing-status').returncode == 2
    assert start(offline, 'worker', 'build', 'codex', SOL).returncode == 2
    assert cli('routing-set', 'normal').stdout.strip() == 'normal'
    assert start(offline, 'worker', 'build', 'codex', SOL).returncode == 0


def test_digest_reports_the_mode_for_a_successor(reserve):
    data = {'items': [], 'conductors': {'fixture': {
        'session': 't3:lead', 'seen': '9999-01-01T00:00:00Z', 'root': "--david"[2:]}}}
    (reserve / 'ledger.json').write_text(json.dumps(data), encoding='utf-8')

    result = cli('digest', '--repo', 'fixture', '--session', 't3:lead')

    assert result.returncode == 0, result.stderr
    assert 'worker routing: reserve (routing-status before dispatch)' in result.stdout.splitlines()


def test_failed_atomic_replace_preserves_config_and_cleans_staging(reserve, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parents[1] / 'shared/skills/flowstate/scripts'))
    from flowstate_core.worker_routing import Fail, set_mode

    def replace(source, target):
        raise OSError('fixture replacement failure')

    directory = reserve / '.flowstate'
    before = (directory / 'config.json').read_bytes()
    monkeypatch.setattr('os.replace', replace)
    with pytest.raises(Fail, match='cannot write Flowstate config.*fixture replacement failure'):
        set_mode('normal')

    assert (directory / 'config.json').read_bytes() == before
    assert sorted(path.name for path in directory.iterdir()) == ['config.json']


def test_t3_implementation_rejects_luna_lookup_receipt(reserve):
    assert start(reserve, 'worker', 'lookup', 'codex', LUNA).returncode == 0
    request = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': 'implementation', 'task': 'Worker attempt: worker',
        'target': {'providerInstanceId': 'codex', 'model': LUNA}}}
    result = hook('t3-tool-gate', request)
    assert denied(result) == 'reserve: implementation dispatch requires a build attempt.'


def art_start(home, attempt='art'):
    path = home / f'{attempt}-art.md'
    path.write_text(f'Worker attempt: {attempt}\n{ART_LINE}\n', encoding='utf-8')
    return start(home, attempt, 'design', 'claude', OPUS, brief_path=path)


def agent(kind, model='', prompt='Worker attempt: art'):
    return hook('agent-gate', {'tool_input': {'subagent_type': kind, 'model': model, 'prompt': prompt}})


def test_opus_design_receipt_needs_an_art_direction_line(reserve):
    failure = start(reserve, 'art', 'design', 'claude', OPUS)

    assert failure.returncode == 2
    assert 'Art direction:' in failure.stderr
    assert not (reserve / 'ledger.json').exists()


def test_opus_design_receipt_records_the_art_direction_line(reserve):
    result = art_start(reserve)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['art_direction'] == ART_LINE


@pytest.mark.parametrize('model', ['', 'opus'])
def test_native_art_director_needs_a_recorded_receipt(reserve, model):
    assert denied(agent('art-director', model)).startswith('reserve:')
    assert art_start(reserve).returncode == 0

    assert agent('art-director', model) == {}


@pytest.mark.parametrize('kind, model', [('builder', 'opus'), ('designer', 'opus'), ('art-director', 'fable')])
def test_an_art_direction_receipt_opens_no_other_native_route(reserve, kind, model):
    assert art_start(reserve).returncode == 0

    assert denied(agent(kind, model)).startswith('reserve:')


def test_t3_design_delegate_may_use_opus_for_art_direction(reserve):
    assert art_start(reserve).returncode == 0
    target = {'providerInstanceId': 'claudeAgent', 'model': OPUS}
    request = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': 'design', 'task': 'Worker attempt: art', 'target': target}}

    assert hook('t3-tool-gate', request) == {}
    request['tool_input']['role'] = 'implementation'
    assert denied(hook('t3-tool-gate', request)) == CLAUDE_RESERVE_DENIAL


@pytest.mark.parametrize('model', ['', 'opus', OPUS])
def test_native_taste_reviewer_needs_no_receipt(reserve, model):
    assert agent('taste-reviewer', model, prompt='Judge the captures.') == {}


def test_native_taste_reviewer_cannot_be_moved_to_fable(reserve):
    assert denied(agent('taste-reviewer', 'fable')).startswith('reserve:')


@pytest.mark.parametrize('catalog, model', [
    ([], ASTRA), (['gpt-6.3-astra', 'gpt-6.4-astra'], 'gpt-6.4-astra'),
])
def test_the_newest_astra_may_build(reserve, monkeypatch, catalog, model):
    monkeypatch.setenv('CODEX_HOME', str(reserve))
    listed = [{'slug': slug} for slug in catalog]
    (reserve / 'models_cache.json').write_text(json.dumps({'models': listed}), encoding='utf-8')

    receipt = start(reserve, 'worker', 'build', 'codex', model)

    assert receipt.returncode == 0, receipt.stderr
    assert hook('t3-tool-gate', {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': 'implementation', 'task': 'Worker attempt: worker',
        'target': {'providerInstanceId': 'codex', 'model': model}}}) == {}


def test_an_older_astra_may_not_build(reserve):
    failure = start(reserve, 'worker', 'build', 'codex', 'gpt-6.2-astra')

    assert failure.returncode == 2
    assert not (reserve / 'ledger.json').exists()
