import json
import re
from pathlib import Path

import pytest

from test_ledger_levels import ledger

SKILLS = Path(__file__).resolve().parents[2]
# Keep the fixtures live without depending on the wall clock.
LIVE_STAMP = '9999-01-01T00:00:00Z'


@pytest.fixture(autouse=True)
def isolated_ledger_env(ledger, monkeypatch):
    for key in ('HOME', 'USERPROFILE'):
        monkeypatch.setitem(ledger.env, key, str(ledger.path))
    monkeypatch.delitem(ledger.env, 'T3CODE_THREAD_ID', raising=False)


def running(item_id, **fields):
    return dict(id=item_id, state='running', repo='demo', branch='feature/wire',
                owner='worker', **fields)


@pytest.fixture
def state(ledger):
    row = dict(session='Lead t3:new', seen=LIVE_STAMP, lead=2, predecessor='t3:old')
    data = dict(items=[], conductors={'demo': row}, settled={'t3:old': {'root': "--david"[2:]}},
                coordinators={'t3:coord': dict(root="--david"[2:], seen=LIVE_STAMP)})

    def save(items, **fields):
        row.update(fields.pop('registration', {}))
        path = ledger.path / 'ledger.json'
        path.write_text(json.dumps(dict(data, items=items, **fields)), encoding='utf-8')
        return path

    return save


def digest(ledger, session='t3:new'):
    return ledger.run('digest', '--repo', 'demo', '--session', session)


def test_digest_caps_fat_results_and_counts_omitted_rows(ledger, state):
    note = 'Unrelated prose ' * 500
    state([running(i, note=f'checkout=C:/work/{i}\n{note}') for i in range(1, 501)])

    result = digest(ledger)

    assert result.returncode == 0, result.stderr
    assert len(result.stdout) / 4 <= 1500
    rows = result.stdout.splitlines()
    count = sum(row.startswith('#') for row in rows)
    assert 0 < count < 500
    assert rows[-1] == f'{500 - count} more: list --repo demo --running'
    assert 'Unrelated prose' not in result.stdout


@pytest.mark.parametrize('file_backed', [True, False])
def test_digest_lists_named_paths_and_scope_metadata(ledger, state, file_backed):
    handoff = '- #7 running: checkout C:/work/stale, report /reports/7.md'
    path = ledger.path / 'handoff.md'
    path.write_text(handoff, encoding='utf-8')
    attempt = dict(task='7', outcome='open', expected={'scope': 'demo'}, observed={'tree': 'C:/work/active'})
    asks = dict(id=8, repo='demo', state='needs-david', question='Which region?')
    saved = state([running(7, note='build; brief-C:/work/7.md,base-main'), asks],
                  attempts={'7-build': attempt}, registration={'handoff_note': str(path) if file_backed else handoff})
    before = saved.read_bytes()
    result = digest(ledger)
    assert result.returncode == 0, result.stderr
    assert '#7 branch=feature/wire owner=worker checkout=C:/work/active brief=C:/work/7.md report=/reports/7.md' in result.stdout
    assert 'coordinator: t3:coord\nparked asks: 1' in result.stdout
    assert 'lead=2 predecessor=t3:old handoff=' + (str(path) if file_backed else 'inline') in result.stdout
    assert saved.read_bytes() == before


def test_digest_prints_the_recorded_wake_task_id_but_never_the_url(ledger, state):
    state([])
    (ledger.path / 'wake').mkdir()
    (ledger.path / 'wake' / 'demo.task').write_text('task-abc123\n', encoding='utf-8')
    (ledger.path / 'wake' / 'demo.url').write_text('https://secret.example/hook?token=s3cr3t\n', encoding='utf-8')

    result = digest(ledger)

    assert result.returncode == 0, result.stderr
    assert 'wake-task: task-abc123' in result.stdout.splitlines()
    assert 's3cr3t' not in result.stdout


def test_digest_omits_the_wake_task_line_when_no_task_is_recorded(ledger, state):
    state([])

    result = digest(ledger)

    assert result.returncode == 0, result.stderr
    assert 'wake-task:' not in result.stdout


def test_digest_shows_a_failed_chain_in_the_block(ledger, state):
    state([], registration={'predecessor': 't3:missing'})

    result = digest(ledger)

    assert result.returncode == 2
    assert 'chain: failed: t3:missing is not a known registration' in result.stdout


def test_digest_resolves_legacy_paths_and_points_to_delivered_report(ledger, state):
    handoff = 'handoff.md'
    checkout = 'C:/work/two  spaces'
    (ledger.path / handoff).write_text(f'Running #7 checkout="{checkout}" brief=briefs/7.md', encoding='utf-8')
    attempt = dict(item=7, task='7', outcome='open', delivered=True, report='Full report body',
                   expected={'scope': 'demo'})
    state([running(7)], attempts={'7-review': attempt}, registration={'handoff_note': handoff})

    result = digest(ledger)

    brief = ledger.path / 'briefs/7.md'
    assert result.returncode == 0, result.stderr
    assert f'checkout={checkout} brief={brief} delivered=7-review (attempt-report 7)' in result.stdout
    assert 'Full report body' not in result.stdout


def test_digest_reports_no_live_registration_when_the_key_is_stale(ledger, state):
    state([], registration={'seen': '2000-01-01T00:00:00Z'})

    result = digest(ledger)

    assert result.returncode == 2
    assert 'registration: none' in result.stdout


@pytest.mark.parametrize('session, fields, registration', [
    pytest.param('t3:old', {}, 'registration: t3:new ', id='another-session-is-live'),
    pytest.param('t3:old', {'conductors': {}}, 'registration: none', id='no-registration'),
])
def test_digest_exits_non_zero_when_the_session_is_not_the_live_registration(
        ledger, state, session, fields, registration):
    state([], **fields)

    result = digest(ledger, session)

    assert result.returncode == 2
    assert 'chain: passed: t3:old' in result.stdout
    assert registration in result.stdout


def test_digest_names_both_sessions_when_another_key_owns_the_requested_session(ledger):
    ledger.call('hello', '--repo', 'K', '--session', 't3:ID', '--david', '--path', str(ledger.path))
    ledger.call('hello', '--repo', 'Other', '--session', 't3:other', '--david', '--path', str(ledger.path))

    result = ledger.run('digest', '--repo', 'K', '--session', 't3:other')

    assert result.returncode == 2
    assert result.stderr == ''
    assert 'chain: passed: t3:other' in result.stdout.splitlines()
    assert result.stdout.splitlines().count(
        't3:other is not the live registration for K. The live session is t3:ID.') == 1


def test_digest_names_the_key_when_no_live_registration_exists(ledger):
    ledger.call('hello', '--repo', 'K', '--session', 't3:ID', '--david', '--path', str(ledger.path))

    result = ledger.run('digest', '--repo', 'UNKNOWN', '--session', 't3:ID')

    assert result.returncode == 2
    assert result.stderr == ''
    assert 'registration: none' in result.stdout.splitlines()
    assert result.stdout.splitlines().count('No live registration exists for UNKNOWN.') == 1


def test_startup_docs_use_the_digest():
    docs = ['adapters/t3-successor.md', 'adapters/t3-start.md', 'reference/startup-reads.md']

    assert [doc for doc in docs if 'digest --repo K --session' not in (SKILLS / 'flowstate' / doc).read_text(
        encoding='utf-8')] == []


def test_lead_and_adapter_docs_skip_worktree_enumeration():
    docs = [path for folder in ('flowstate/adapters', 'lead')
            for path in (SKILLS / folder).rglob('*') if path.is_file()]
    command = re.compile(r'\bgit\s+worktree\s+list\b')

    assert [path for path in docs if command.search(path.read_text(encoding='utf-8', errors='replace'))] == []
