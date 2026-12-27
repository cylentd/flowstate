"""Flowstate #2040: compare the T3 request, effective policy and start receipt."""
import json
import os
import subprocess
import sys

import pytest

from test_attempt_dispatch import CLI, item
from test_attempt_dispatch import dispatch  # noqa: F401 - pytest fixture
from test_budget_routing import _NOW, _TODAY
from test_budget_routing import budget_env  # noqa: F401 - pytest fixture

MODEL = 'gpt-6.2-sol'
HOST = 'mac-worker'
ATTEMPT = 'worker'
CHECK = f'python "{CLI.as_posix()}" attempt-check worker --checkout . --scope alpha'


@pytest.fixture
def route(budget_env, dispatch, tmp_path):
    policy = tmp_path / '.flowstate' / 'routing.json'
    request = dict(role='implementation', task=f'Worker attempt: worker\n{CHECK}', target=dict(
        providerInstanceId='codex', model=MODEL, environmentId=HOST, options={'reasoningEffort': 'medium'}))
    rule = dict(models=[MODEL], roles=['implementation'], reasoningEffort='medium', hosts=[HOST])
    policy.write_text(json.dumps({'modes': {'budget': {'allow': {'codex': rule}}}}), encoding='utf-8')
    item(dispatch)
    return policy, request, dispatch[1], dispatch[2]


def reserve(route, *extra, request=..., verified=True):
    policy, proposed, ledger, brief = route
    request_path = ledger.with_name('request.json')
    request_path.write_text(json.dumps(proposed if request is ... else request), encoding='utf-8')
    home = str(policy.parents[1])
    env = dict(os.environ, HOME=home, USERPROFILE=home, FLOWSTATE_DIR=str(ledger.parent))
    env.pop('T3CODE_THREAD_ID', None)
    verification = ['--worker-host', HOST, '--dispatch-request', str(request_path)] if verified else []
    return subprocess.run([
        sys.executable, CLI, 'attempt-start', ATTEMPT, '--task', '1', '--stage', 'build', '--scope', 'alpha',
        '--checkout', str(CLI.parents[4]), '--provider', 'codex', '--model', MODEL,
        '--reasoning-effort', 'medium', '--brief', brief, *verification, *extra,
    ], env=env, capture_output=True, text=True)


def decide(budget_env, route):
    _, hook, _ = budget_env
    payload = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': route[1]}
    return hook.decide(payload, '', lambda: json.loads(route[2].read_bytes()), lambda: '',
                       today=_TODAY, now=_NOW)


@pytest.mark.parametrize('field,value', [
    ('provider', 'claude'), ('model', 'gpt-6.3-astra'),
    ('reasoning-effort', 'high'), ('worker-host', 'other-host'),
])
def test_receipt_mismatch_refuses_before_any_ledger_write(route, field, value):
    before = route[2].read_bytes()
    result = reserve(route, '--' + field, value)
    code = {'worker-host': 'host', 'reasoning-effort': 'reasoning_effort'}.get(field, field)
    assert result.returncode == 2
    assert f'routing: receipt-mismatch.{code}' in result.stderr
    assert route[2].read_bytes() == before


@pytest.mark.parametrize('bad_request', [None, [], {'target': []}, {'target': {'options': 'medium'}}])
def test_malformed_dispatch_request_leaves_ledger_untouched(route, bad_request):
    before = route[2].read_bytes()
    result = reserve(route, request=bad_request)
    assert result.returncode == 2
    assert 'routing: malformed-request' in result.stderr
    assert route[2].read_bytes() == before


@pytest.mark.parametrize('field,value,code', [
    ('providerInstanceId', 'antigravity', 'provider'), ('model', 'gpt-6.3-astra', 'model'),
    ('options', {'reasoningEffort': 'high'}, 'reasoning_effort'), ('environmentId', 'elsewhere', 'host'),
])
def test_hook_refuses_actual_dispatch_that_differs_from_receipt(route, budget_env, field, value, code):
    result = reserve(route)
    assert result.returncode == 0, result.stderr
    route[1]['target'][field] = value
    if field == 'providerInstanceId':
        route[1]['target']['options'] = {'thought_level': 'medium'}
    before = route[2].read_bytes()
    kind, diagnostic = decide(budget_env, route)
    assert kind == 'deny'
    assert f'receipt-mismatch.{code}' in diagnostic
    assert route[2].read_bytes() == before


def test_hook_rereads_local_policy_after_start(route, budget_env):
    result = reserve(route)
    assert result.returncode == 0, result.stderr
    assert decide(budget_env, route) == ('allow', '')
    raw = route[0].read_text(encoding='utf-8')
    route[0].write_text(raw.replace('"medium"', '"high"'), encoding='utf-8')
    kind, diagnostic = decide(budget_env, route)
    assert kind == 'deny'
    assert 'routing: unsupported.reasoning_effort' in diagnostic


def test_plans_mode_accepts_a_verified_receipt_without_an_allow_table(route, budget_env):
    budget_env[2].set_mode(budget_env[2].PLANS)
    route[0].unlink()
    # The tracked build rank holds Astra, so the Codex route under test is a best one.
    route[1]['target']['model'] = 'gpt-6.3-astra'
    result = reserve(route, '--model', 'gpt-6.3-astra')
    assert result.returncode == 0, result.stderr
    assert decide(budget_env, route) == ('allow', '')


def test_malformed_local_policy_cannot_fall_through_to_default(route, budget_env):
    route[0].write_text('[]', encoding='utf-8')
    before = route[2].read_bytes()
    result = reserve(route)
    assert result.returncode == 2
    assert 'routing: invalid-policy' in result.stderr
    assert decide(budget_env, route)[0] == 'deny'
    assert route[2].read_bytes() == before


@pytest.fixture
def fallback(route):
    switched = dict(provider='codex', providerInstanceId='codex', model=MODEL)
    ledger = json.loads(route[2].read_bytes())
    repo = subprocess.check_output(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                                   cwd=CLI.parents[4], text=True).strip()
    repo = os.path.normcase(os.path.realpath(repo))
    ledger['attempts'] = {'prior': dict(task='1', stage='build', outcome='limit', switched_to=switched,
                                      expected=dict(repo=repo, scope='alpha'))}
    route[2].write_text(json.dumps(ledger), encoding='utf-8')
    route[1]['task'] += '\nFallback: prior'
    return route


def test_recorded_fallback_is_reported_as_authorized(fallback):
    result = reserve(fallback)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['routing_verification']['fallback_from'] == 'prior'


def test_fallback_dispatch_must_carry_the_recorded_approval(fallback, budget_env):
    assert reserve(fallback).returncode == 0
    assert decide(budget_env, fallback) == ('allow', '')
    fallback[1]['task'] = 'Worker attempt: worker'
    assert 'receipt-mismatch.fallback_from' in decide(budget_env, fallback)[1]


def test_fallback_marker_without_approval_refuses_without_writing(route):
    route[1]['task'] += '\nFallback: prior'
    before = route[2].read_bytes()
    result = reserve(route)
    assert result.returncode == 2
    assert 'routing: unauthorized-fallback' in result.stderr
    assert route[2].read_bytes() == before


def test_valid_dispatch_preserves_existing_dependency_hold(route):
    ledger = json.loads(route[2].read_bytes())
    ledger['items'][0].update(depends_on=[2])
    ledger['items'].append(dict(id=2, repo='alpha', state='queued', gate='play', title='Prerequisite'))
    route[2].write_text(json.dumps(ledger), encoding='utf-8')
    before = route[2].read_bytes()
    result = reserve(route)
    assert result.returncode == 2
    assert 'blocked by play gate #2 Prerequisite' in result.stderr
    assert route[2].read_bytes() == before


@pytest.mark.parametrize('task', ['Worker attempt: worker', 'Plain brief'])
def test_guarded_route_without_start_receipt_is_refused(route, budget_env, task):
    route[1]['task'] = task
    before = route[2].read_bytes()
    assert decide(budget_env, route) == (
        'deny', 'routing: receipt-unavailable — dispatch requires a verified start receipt')
    assert route[2].read_bytes() == before


def test_shared_model_is_refused_even_when_request_and_receipt_agree(route):
    route[1]['target']['model'] = 'gpt-6.3-astra'
    before = route[2].read_bytes()
    result = reserve(route, '--model', 'gpt-6.3-astra')
    assert result.returncode == 2
    assert 'routing: unsupported.model' in result.stderr
    assert route[2].read_bytes() == before


def test_non_dispatch_tool_does_not_require_a_routing_receipt(budget_env):
    _, hook, _ = budget_env
    result = hook.decide({'tool_name': 'mcp__t3-code__t3_thread_read'}, '', lambda: {}, lambda: '',
                         today=_TODAY, now=_NOW)
    assert result == ('allow', '')


@pytest.mark.parametrize('field,value', [
    ('provider', 'claude'), ('model', 'gpt-6.3-astra'), ('reasoning-effort', 'high'),
])
def test_strict_start_requires_request_before_reserving(route, field, value):
    before = route[2].read_bytes()
    result = reserve(route, '--' + field, value, verified=False)
    assert result.returncode == 2
    assert 'routing: receipt-unavailable' in result.stderr
    assert route[2].read_bytes() == before


@pytest.mark.parametrize('task,effort,code', [
    ('Worker attempt: missing', 'medium', 'receipt-unavailable'),
    ('Fallback: invented', 'medium', 'unauthorized-fallback'),
    ('Do work', 'bogus', 'unsupported.reasoning_effort'),
    ('Do work', 'low', 'unsupported.reasoning_effort'),
])
def test_shared_budget_dispatch_refuses_unverified_inputs(route, budget_env, task, effort, code):
    route[0].unlink()
    route[1]['task'] = task
    route[1]['target'].update(model='gpt-6.3-astra', options={'reasoningEffort': effort})
    before = route[2].read_bytes()
    kind, message = decide(budget_env, route)
    assert (kind, message.split(' — ')[0]) == ('deny', f'routing: {code}')
    assert route[2].read_bytes() == before


@pytest.mark.parametrize('switch', [None, {'providerInstanceId': 'codex', 'model': 'other'}])
def test_dispatch_rechecks_fallback_switch(fallback, budget_env, switch):
    result = reserve(fallback)
    assert result.returncode == 0, result.stderr
    ledger = json.loads(fallback[2].read_bytes())
    ledger['attempts']['prior']['switched_to'] = switch
    fallback[2].write_text(json.dumps(ledger), encoding='utf-8')
    before = fallback[2].read_bytes()
    kind, message = decide(budget_env, fallback)
    assert (kind, message.split(' — ')[0]) == ('deny', 'routing: unauthorized-fallback')
    assert fallback[2].read_bytes() == before


def test_explicit_reasoning_effort_requires_exact_option(route, budget_env):
    result = reserve(route)
    assert result.returncode == 0, result.stderr
    route[1]['target']['options'] = {'effort': 'medium'}
    kind, message = decide(budget_env, route)
    assert (kind, message.split(' — ')[0]) == ('deny', 'routing: unsupported.reasoning_effort')


def test_explicit_reasoning_effort_alias_is_refused_at_start(route):
    route[1]['target']['options'] = {'effort': 'medium'}
    before = route[2].read_bytes()
    result = reserve(route)
    assert result.returncode == 2
    assert 'routing: unsupported.reasoning_effort' in result.stderr
    assert route[2].read_bytes() == before


def test_verified_start_refuses_owner_hold_without_writing(route, dispatch):
    item(dispatch, 'needs-david')
    before = route[2].read_bytes()
    result = reserve(route)
    assert result.returncode == 2
    assert 'routing: item-held' in result.stderr
    assert route[2].read_bytes() == before


def test_verified_dispatch_refuses_new_owner_hold_without_writing(route, budget_env):
    result = reserve(route)
    assert result.returncode == 0, result.stderr
    ledger = json.loads(route[2].read_bytes())
    ledger['items'][0]['state'] = 'needs-david'
    route[2].write_text(json.dumps(ledger), encoding='utf-8')
    before = route[2].read_bytes()
    kind, message = decide(budget_env, route)
    assert (kind, message.split(' — ')[0]) == ('deny', 'routing: item-held')
    assert route[2].read_bytes() == before


@pytest.mark.parametrize('line', ['', 'echo ' + CHECK, CHECK.replace('check worker', 'check other'),
                                  CHECK.replace('alpha', 'other'), CHECK + '\n' + CHECK])
def test_final_task_requires_one_executable_check(route, budget_env, line):
    assert reserve(route).returncode == 0
    route[1]['task'] = 'Worker attempt: worker\n' + line
    before = route[2].read_bytes()
    kind, reason = decide(budget_env, route)
    assert kind == 'deny' and 'check-in' in reason
    assert route[2].read_bytes() == before


def test_dispatch_cannot_change_shared_to_worktree(route, budget_env):
    assert reserve(route).returncode == 0
    route[1]['isolation'] = 'worktree'
    assert 'isolation' in decide(budget_env, route)[1]


def test_dispatch_with_ledger_items_cannot_use_an_unbound_start(route, budget_env):
    route[0].unlink()
    route[1]['target']['model'] = 'gpt-6.3-astra'
    result = reserve(route, '--task', 'slice', '--model', 'gpt-6.3-astra', verified=False)
    assert result.returncode == 0, result.stderr
    assert 'item' in decide(budget_env, route)[1]


def test_verified_review_binds_item_and_rechecks_scope(route, budget_env):
    result = reserve(route, '--kind', 'review')
    assert result.returncode == 0, result.stderr
    ledger = json.loads(route[2].read_bytes())
    assert ledger['attempts'][ATTEMPT].get('item') == 1
    ledger['items'][0]['repo'] = 'elsewhere'
    route[2].write_text(json.dumps(ledger), encoding='utf-8')
    assert 'item' in decide(budget_env, route)[1]


def test_verified_start_cannot_reserve_a_missing_item(route):
    before = route[2].read_bytes()
    result = reserve(route, '--task', 'slice', '--item', '99')
    assert result.returncode == 2 and 'item' in result.stderr
    assert route[2].read_bytes() == before


@pytest.fixture
def remote_route(route):
    result = reserve(route, '--remote-environment', HOST, '--base-ref', 'HEAD', '--compact')
    assert result.returncode == 0, result.stderr
    issued = json.loads(result.stdout)['assignment']
    route[1].update(isolation='worktree', task="Worker attempt: worker\npython3 /tmp/flowstate.py "
                    "attempt-remote-check --assignment /tmp/a.json --store /tmp/store --checkout . "
                    "--scope alpha --assigned-checkout 'WORKTREE_PATH'")
    return issued


def test_final_remote_task_must_include_issued_assignment(route, budget_env, remote_route):
    issued = remote_route
    assert 'assignment' in decide(budget_env, route)[1]
    route[1]['task'] += '\nAssignment: ' + json.dumps(issued)
    assert decide(budget_env, route) == ('allow', '')
    route[1].update(isolation='shared')
    assert 'isolation' in decide(budget_env, route)[1]
    route[1]['task'] = 'First run t3_worktree_status then t3_worktree_handoff before check-in.\n' + route[1]['task']
    assert decide(budget_env, route) == ('allow', '')
    route[1]['task'] = route[1]['task'].replace(issued['correlation'], 'wrong')
    assert 'assignment' in decide(budget_env, route)[1]


@pytest.mark.parametrize('mode', ['plans', 'normal', 'budget'])
@pytest.mark.parametrize('task', ['Build this', 'Worker attempt: unknown'])
def test_registered_delegate_needs_worker_check_in(route, budget_env, mode, task):
    _, hook, routing = budget_env
    route[0].unlink()
    routing.set_mode(mode)
    route[1]['target']['model'] = 'gpt-6.3-astra'
    route[1]['task'] = task
    ledger = dict(json.loads(route[2].read_bytes()), conductors={'alpha': {'session': 't3:lead'}})
    payload = dict(tool_name='mcp__t3-code__delegate_task', tool_input=route[1])
    kind, message = hook.decide(payload, 'lead', lambda: ledger, lambda: '', _TODAY, _NOW)
    assert kind == 'deny' and 'receipt-unavailable' in message
    assert hook.decide(payload, 'unrelated', lambda: ledger, lambda: '', _TODAY, _NOW) == ('allow', '')


def test_remote_handoff_ignores_prose(route, budget_env, remote_route):
    task = ('Read about flowstate.py attempt-remote-check here.\n'
            'First run t3_worktree_status then t3_worktree_handoff before check-in.\n'
            + route[1]['task'] + '\nAssignment: ' + json.dumps(remote_route))
    route[1].update(isolation='shared', task=task)
    assert decide(budget_env, route) == ('allow', '')


def test_shared_check_accepts_absolute_checkout_and_prose(route, budget_env):
    assert reserve(route).returncode == 0
    route[1]['task'] = route[1]['task'].replace('--checkout .', f'--checkout "{CLI.parents[4]}"')
    route[1]['task'] += '\nThe flowstate.py attempt-check command must pass.'
    assert decide(budget_env, route) == ('allow', '')


@pytest.mark.parametrize('task, item_id, state', [('2', '1', 'queued'), ('job', '9', 'queued'),
                                                 ('job', '1', 'needs-david')])
def test_explicit_binding_without_route(route, dispatch, task, item_id, state):
    route[0].unlink()
    item(dispatch, state)
    before = route[2].read_bytes()
    result = reserve(route, '--task', task, '--item', item_id, verified=False)
    assert result.returncode == 2 and 'item' in result.stderr
    assert route[2].read_bytes() == before
