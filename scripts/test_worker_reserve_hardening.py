"""Reserve dispatch rejects stale or invalid art-direction receipts."""
import json

import pytest

from test_worker_reserve import CLAUDE_RESERVE_DENIAL, OPUS, agent, art_start, denied, hook, offline, reserve

OPEN_ATTEMPT_REQUIRED = 'reserve: run attempt-start and put Worker attempt: ID on its own line in the task.'
TARGET_MISMATCH = 'reserve: the dispatch target must match the worker attempt.'


@pytest.mark.parametrize('field, value, reason', [
    ('started', '2000-01-01T00:00:00Z', OPEN_ATTEMPT_REQUIRED),
    ('started', None, OPEN_ATTEMPT_REQUIRED),
    ('started', 'yesterday', OPEN_ATTEMPT_REQUIRED),
    ('art_direction', 'Build the scene.', CLAUDE_RESERVE_DENIAL),
    ('provider', ['claude'], TARGET_MISMATCH),
])
def test_invalid_art_direction_receipt_denies_both_dispatches(reserve, field, value, reason):
    assert art_start(reserve).returncode == 0
    path = reserve / 'ledger.json'
    data = json.loads(path.read_bytes())
    data['attempts']['art'][field] = value
    path.write_text(json.dumps(data), encoding='utf-8')
    request = {'tool_name': 'mcp__t3-code__delegate_task', 'tool_input': {
        'role': 'design', 'task': 'Worker attempt: art',
        'target': {'providerInstanceId': 'claudeAgent', 'model': OPUS}}}

    native = agent('art-director', 'opus')
    delegated = hook('t3-tool-gate', request)

    assert (denied(native), denied(delegated)) == (reason, reason)
