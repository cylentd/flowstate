"""Exercise routing independently of historical landing authority."""
import json
import subprocess
import sys

import pytest
from _fresh_helpers import sandbox_env


@pytest.fixture
def route(installed_home, repo, ledger):
    ledger('hello', '--repo', 'app', '--session', 'Lead t3:root', '--david')
    ledger('handoff', '--from', 't3:root', '--to', 't3:middle', '--note', 'first')
    skill = installed_home / '.claude/skills/flowstate'

    def invoke(script, thread, *args):
        env = dict(sandbox_env(installed_home), T3CODE_THREAD_ID=thread)
        return subprocess.run([sys.executable, str(skill / script), *args], cwd=repo, env=env,
                              input='{}', capture_output=True, text=True, check=True).stdout

    return invoke


@pytest.mark.parametrize('registered', [False, True])
def test_address_is_not_settled_authority(route, ledger, repo, registered):
    if registered:
        ledger('coordinator', '--session', 'Desk t3:desk')
    expected = 't3:desk' if registered else 'none'
    ledger('handoff', '--from', 't3:middle', '--to', 't3:latest', '--note', 'second')
    report = route('scripts/flowstate.py', 'latest', 'takeover', '--repo', 'app').splitlines()
    assert 'chain: t3:root' in report
    assert f'coordinator: {expected}' in report
    assert ledger('coordinator-for', '--repo', 'app').stdout.strip() == f'coordinator: {expected}'
    entry = json.loads((repo / '.flowstate/ledger.json').read_text())['conductors']['app']
    assert 'coordinator' not in entry


def test_successor_resolves_rebound_coordinator_without_storing_it(route, ledger, repo):
    ledger('coordinator', '--session', 't3:first')
    ledger('launch', '--by', 't3:first', '--to', 't3:lead', '--repo', 'new', '--path', 'project', '--note', 'go')
    ledger('handoff', '--from', 't3:lead', '--to', 't3:successor', '--note', 'continue')
    assert ledger('coordinator-for', '--repo', 'new').stdout.strip() == 'coordinator: t3:first'
    ledger('coordinator', '--session', 't3:second', '--repo', 'new')
    assert ledger('coordinator-for', '--repo', 'new').stdout.strip() == 'coordinator: t3:second'
    assert ledger('chain', 't3:successor').stdout.strip() == 't3:first'
    entry = json.loads((repo / '.flowstate/ledger.json').read_text())['conductors']['new']
    assert 'coordinator' not in entry


def test_rotation_preserves_legacy_scope_binding(route, ledger, repo):
    ledger('coordinator', '--session', 't3:first')
    ledger('coordinator', '--session', 't3:second')
    path = repo / '.flowstate/ledger.json'
    data = json.loads(path.read_text())
    data['conductors']['app']['coordinator'] = 't3:first'
    path.write_text(json.dumps(data))
    ledger('handoff', '--from', 't3:middle', '--to', 't3:latest', '--note', 'second')
    assert ledger('coordinator-for', '--repo', 'app').stdout.strip() == 'coordinator: t3:first'
    assert 'coordinator' not in json.loads(path.read_text())['conductors']['app']


def test_rekey_moves_the_report_binding(route, ledger, repo):
    ledger('coordinator', '--session', 't3:desk', '--repo', 'app')
    ledger('coordinator', '--session', 't3:other')
    assert ledger('rekey', '--from', 'app', '--to', 'renamed').returncode == 0
    assert ledger('coordinator-for', '--repo', 'app').stdout.strip() == 'coordinator: t3:desk'
    entry = json.loads((repo / '.flowstate/ledger.json').read_text())['conductors']['renamed']
    assert 'coordinator' not in entry


@pytest.mark.parametrize(('thread', 'expected'), [('middle', 't3:desk'), ('fresh', 'none')])
def test_hello_refresh_preserves_binding_but_fresh_registration_resets_it(route, ledger, thread, expected):
    ledger('coordinator', '--session', 't3:desk', '--repo', 'app')
    ledger('coordinator', '--session', 't3:other')
    assert ledger('hello', '--repo', 'app', '--session', f'Lead t3:{thread}').returncode == 0
    assert ledger('coordinator-for', '--repo', 'app').stdout.strip() == f'coordinator: {expected}'


def test_coordinator_rebind_moves_only_the_report_address(route, ledger):
    ledger('coordinator', '--session', 't3:first')
    ledger('launch', '--by', 't3:first', '--to', 't3:launched', '--repo', 'new', '--path', 'project', '--note', 'go')
    ledger('coordinator', '--session', 't3:second', '--repo', 'app')
    assert ledger('coordinator-for', '--repo', 'new').stdout.strip() == 'coordinator: t3:first'
    assert ledger('coordinator-for', '--repo', 'app').stdout.strip() == 'coordinator: t3:second'
    ledger('coordinator', '--session', 't3:second', '--repo', 'new')
    assert ledger('coordinator-for', '--repo', 'new').stdout.strip() == 'coordinator: t3:second'
    assert ledger('chain', 't3:launched').stdout.strip() == 't3:first'


@pytest.mark.parametrize('binding', [(), ('--repo', 'app')], ids=['unbound', 'bind-app'])
def test_coordinator_registration_refuses_a_settled_thread(route, ledger, repo, binding):
    ledger('coordinator', '--session', 't3:desk', '--repo', 'app')
    path = repo / '.flowstate/ledger.json'
    before = path.read_bytes()
    result = ledger('coordinator', '--session', 't3:root', *binding)
    assert result.returncode == 2
    assert 't3:root is settled' in result.stderr
    assert path.read_bytes() == before
    assert ledger('coordinator-for', '--repo', 'app').stdout.strip() == 'coordinator: t3:desk'


def test_stale_binding_never_redirects_to_an_unrelated_desk(route, ledger, repo):
    ledger('coordinator', '--session', 't3:desk', '--repo', 'app')
    ledger('coordinator', '--session', 't3:other')
    path = repo / '.flowstate/ledger.json'
    data = json.loads(path.read_text())
    data['coordinators']['t3:desk']['seen'] = '2000-01-01T00:00:00Z'
    path.write_text(json.dumps(data))
    ledger('handoff', '--from', 't3:middle', '--to', 't3:latest', '--note', 'second')
    report = route('scripts/flowstate.py', 'latest', 'takeover', '--repo', 'app').splitlines()
    assert 'coordinator: none' in report
    assert ledger('coordinator', '--session', 't3:desk').returncode == 0
    renewed = route('scripts/flowstate.py', 'latest', 'takeover', '--repo', 'app').splitlines()
    assert 'coordinator: t3:desk' in renewed


def test_unknown_coordinator_key_does_not_write_ledger(ledger, repo):
    result = ledger('coordinator', '--session', 't3:desk', '--repo', 'unknown')
    assert result.returncode == 2
    assert 'unknown has no Lead registration' in result.stderr
    assert not (repo / '.flowstate/ledger.json').exists()


def test_settled_thread_that_still_owns_a_key_gets_no_retired_notice(route, ledger):
    assert ledger('hello', '--repo', 'other', '--session', 'Lead t3:root').returncode == 0
    assert 'Retired Lead' not in route('hooks/conductor_context.py', 'root')


@pytest.mark.parametrize('hook', ['conductor_context', 'fresh_start_guard'])
def test_registered_coordinator_with_a_retired_lead_record_gets_no_notice(route, ledger, hook):
    assert ledger('coordinator', '--session', 'Desk t3:middle', '--repo', 'app').returncode == 0
    ledger('handoff', '--from', 't3:middle', '--to', 't3:latest', '--note', 'second')
    assert 'Retired Lead' not in route(f'hooks/{hook}.py', 'middle')
    assert ledger('coordinator-for', '--repo', 'app').stdout.strip() == 'coordinator: none'


@pytest.mark.parametrize('hook', ['conductor_context', 'fresh_start_guard'])
def test_stale_coordinator_with_a_retired_lead_record_still_gets_the_notice(route, ledger, repo, hook):
    assert ledger('coordinator', '--session', 'Desk t3:middle', '--repo', 'app').returncode == 0
    ledger('handoff', '--from', 't3:middle', '--to', 't3:latest', '--note', 'second')
    path = repo / '.flowstate/ledger.json'
    data = json.loads(path.read_text())
    data['coordinators']['t3:middle']['seen'] = '2000-01-01T00:00:00Z'
    path.write_text(json.dumps(data))
    assert 'Retired Lead' in route(f'hooks/{hook}.py', 'middle')


@pytest.mark.parametrize('hook', ['conductor_context', 'fresh_start_guard'])
def test_retired_turn_only_forwards_to_current_owner(route, ledger, hook):
    ledger('handoff', '--from', 't3:middle', '--to', 't3:latest', '--note', 'second')
    notice = route(f'hooks/{hook}.py', 'root').lower()
    assert 'forward' in notice and 'completion' in notice and 't3:latest' in notice
    assert 'no other work' in notice and 't3:middle' not in notice
    assert 'no other work' not in route(f'hooks/{hook}.py', 'root-extra').lower()


def test_retired_notice_includes_stale_registrations_in_the_owner_lookup(route, repo):
    path = repo / '.flowstate/ledger.json'
    data = json.loads(path.read_text())
    data['conductors']['app']['seen'] = '2000-01-01T00:00:00Z'
    path.write_text(json.dumps(data))

    notice = route('hooks/conductor_context.py', 'root')
    assert 'verify its current owner with who --json --all before sending' in notice
