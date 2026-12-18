import json

import pytest

from test_ledger_levels import ledger


@pytest.fixture
def scoped_items(ledger):
    running = ledger.add('Private title', '--state', 'running', '--branch', 'feature/wire', '--owner', 'worker')
    ledger.call('set', running, '--note', 'Check\ncommit')
    blocked = ledger.add('Blocked', '--state', 'blocked')
    asked = ledger.add('Decision', '--state', 'needs-david')
    queued = ledger.add('Queued')
    landed = ledger.add('Landed', '--state', 'landed')
    ledger.call('add', '--repo', 'other', '--title', 'Foreign', '--state', 'running')
    return running, blocked, asked, queued, landed


def test_running_view_shows_only_reconciliation_fields_for_the_scope(ledger, scoped_items):
    running, blocked, asked, *_ = scoped_items
    before = ledger.read()

    assert ledger.call('list', '--repo', 'demo', '--running').splitlines() == [
        f'#{running} [running] branch=feature/wire owner=worker note=Check commit',
        f'#{blocked} [blocked] branch=- owner=- note=-',
        f'#{asked} [needs-david] branch=- owner=- note=-',
    ]
    assert ledger.read() == before


def test_json_list_keeps_full_scoped_records(ledger, scoped_items):
    rows = json.loads(ledger.call('list', '--repo', 'demo', '--json'))
    assert tuple(str(row['id']) for row in rows) == scoped_items
    assert rows[0]['note'] == 'Check\ncommit'


def test_registered_lead_list_defaults_to_its_open_items(ledger, scoped_items):
    ledger.call('hello', '--repo', 'demo', '--session', 't3:lead')
    ledger.env['T3CODE_THREAD_ID'] = 'lead'

    rows = json.loads(ledger.call('list', '--json'))

    assert tuple(str(row['id']) for row in rows) == scoped_items[:-1]


@pytest.mark.parametrize(('filters', 'visible'), [
    (('--repo', 'demo'), ['Private title', 'Blocked', 'Decision', 'Queued', 'Landed']),
    (('--open',), ['Private title', 'Blocked', 'Decision', 'Queued', 'Foreign']),
    (('--all',), ['Private title', 'Blocked', 'Decision', 'Queued', 'Landed', 'Foreign']),
])
def test_list_filters_override_the_registered_lead_default(ledger, scoped_items, filters, visible):
    ledger.call('hello', '--repo', 'demo', '--session', 't3:lead')
    ledger.env['T3CODE_THREAD_ID'] = 'lead'

    rows = json.loads(ledger.call('list', *filters, '--json'))

    assert [row['title'] for row in rows] == visible


def test_registered_lead_text_list_prints_its_open_items_and_a_scoped_notes_command(ledger, scoped_items):
    running, blocked, asked, queued, _ = scoped_items
    ledger.call('hello', '--repo', 'demo', '--session', 't3:lead')
    ledger.env['T3CODE_THREAD_ID'] = 'lead'

    lines = ledger.call('list').splitlines()

    assert lines == [
        f'#{running} [running] demo: Private title (worker) on feature/wire - Check commit',
        f'#{blocked} [blocked] demo: Blocked',
        f'#{asked} [needs-david] demo: Decision',
        f'#{queued} [queued] demo: Queued',
        'For full notes, run: list --repo demo --open --json',
    ]


def test_list_all_text_keeps_all_in_the_notes_command(ledger, scoped_items):
    ledger.call('hello', '--repo', 'demo', '--session', 't3:lead')
    ledger.env['T3CODE_THREAD_ID'] = 'lead'

    lines = ledger.call('list', '--all').splitlines()

    assert lines[-1] == 'For full notes, run: list --all --json'


def test_default_json_resolves_landed_pair_outside_the_visible_scope(ledger):
    producer = ledger.call('add', '--repo', 'other', '--title', 'Producer', '--state', 'landed').strip()
    consumer = ledger.add('Consumer', '--pair', producer)
    ledger.call('hello', '--repo', 'demo', '--session', 't3:lead')
    ledger.env['T3CODE_THREAD_ID'] = 'lead'

    rows = json.loads(ledger.call('list', '--json'))

    assert [(str(row['id']), row['pair_landed']) for row in rows] == [(consumer, True)]


@pytest.mark.parametrize('scopes', [('demo', 'other'), ('other', 'demo')])
def test_default_list_includes_every_registered_scope(ledger, scoped_items, scopes):
    ledger.call('hello', '--repo', scopes[0], '--session', 't3:lead')
    ledger.call('hello', '--repo', scopes[1], '--session', 't3:lead')
    ledger.env['T3CODE_THREAD_ID'] = 'lead'

    lines = ledger.call('list').splitlines()
    rows = json.loads(ledger.call('list', '--json'))

    assert any('[running] other: Foreign' in line for line in lines)
    assert lines[-1] == 'For full notes, run: list --json'
    assert [row['title'] for row in rows] == ['Private title', 'Blocked', 'Decision', 'Queued', 'Foreign']


def test_plain_brief_adds_pointer_when_only_width_is_clipped(ledger):
    item = ledger.add('x' * 300)

    row, pointer = ledger.call('brief', '--repo', 'demo').splitlines()

    assert row.startswith(f'#{item} [queued] x')
    assert len(row) == 200 and row.endswith('...')
    assert pointer == 'See flowstate/reference/startup-reads.md'


def test_plain_brief_uses_all_25_lines_when_nothing_is_clipped(ledger):
    items = [dict(id=index, repo='demo', state='queued', title='Wire', **{'from': None})
             for index in range(1, 26)]
    (ledger.path / 'ledger.json').write_text(json.dumps({'items': items}), encoding='utf-8')

    assert ledger.call('brief', '--repo', 'demo').splitlines() == [
        f'#{index} [queued] Wire' for index in range(1, 26)
    ]


def test_plain_brief_row_overflow_keeps_24_rows_and_reports_where_to_read_more(ledger):
    items = [dict(id=index, repo='demo', state='queued', title='Wire', **{'from': None})
             for index in range(1, 41)]
    (ledger.path / 'ledger.json').write_text(json.dumps({'items': items}), encoding='utf-8')

    assert ledger.call('brief', '--repo', 'demo').splitlines() == [
        *(f'#{index} [queued] Wire' for index in range(1, 25)),
        'See flowstate/reference/startup-reads.md; ... 16 more',
    ]


def test_running_view_says_when_the_scope_has_no_matching_items(ledger):
    ledger.add('Queued')
    ledger.call('add', '--repo', 'other', '--title', 'Foreign', '--state', 'running')

    assert ledger.call('list', '--repo', 'demo', '--running').splitlines() == [
        'demo: no running, needs-david or blocked items'
    ]


def test_running_view_rejects_json(ledger):
    result = ledger.run('list', '--repo', 'demo', '--running', '--json')

    assert result.returncode == 2
    assert result.stdout == ''
    assert 'argument --json: not allowed with argument --running' in result.stderr


def test_running_view_ellipsizes_only_the_notes_and_adds_one_pointer(ledger):
    running = ledger.add('Wire', '--state', 'running', '--branch', 'feature/wire', '--owner', 'worker')
    blocked = ledger.add('Blocked', '--state', 'blocked')
    ledger.call('set', running, '--note', 'x' * 300)
    ledger.call('set', blocked, '--note', 'y' * 300)

    assert ledger.call('list', '--repo', 'demo', '--running').splitlines() == [
        f'#{running} [running] branch=feature/wire owner=worker note=' + 'x' * 157 + '...',
        f'#{blocked} [blocked] branch=- owner=- note=' + 'y' * 157 + '...',
        'For full notes, run: list --repo demo --open --json',
    ]


def test_plain_brief_caps_width_and_counts_multiline_items_as_one_line(ledger):
    items = [dict(id=index, repo='demo', state='running', title='Wire', note='first\n' + 'x' * 300,
                  **{'from': None}) for index in range(1, 31)]
    (ledger.path / 'ledger.json').write_text(json.dumps({'items': items}), encoding='utf-8')

    lines = ledger.call('brief', '--repo', 'demo').splitlines()

    assert len(lines) == 25
    assert lines[0].startswith('#1 [running] Wire - first ')
    assert len(lines[0]) == 200 and lines[0].endswith('...')
    assert max(map(len, lines)) == 200
    assert lines[-2] == '... 7 more'
    assert lines[-1] == 'See flowstate/reference/startup-reads.md'


def test_epic_brief_caps_long_rows_that_fit_the_byte_budget(ledger):
    epic = ledger.add('x' * 300, '--kind', 'epic')

    heading, line = ledger.call('brief', '--by-epic').splitlines()

    assert heading == 'No goal'
    assert line.startswith(f'  #{epic} x')
    assert len(line) == 200 and line.endswith('...')
