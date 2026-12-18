import pytest

from test_ledger_levels import ledger


@pytest.mark.parametrize(('flags', 'expected'), [
    pytest.param((), 'No open epics', id='open'),
    pytest.param(('--all',), 'No epics', id='all'),
])
def test_brief_reports_empty_store(ledger, flags, expected):
    assert ledger.call('brief', '--by-epic', *flags) == expected


def test_brief_rejects_all_without_by_epic(ledger):
    result = ledger.run('brief', '--all')

    assert result.returncode == 2
    assert result.stderr.splitlines()[-1].endswith('error: --all requires --by-epic')


def test_brief_awaits_verification_when_all_stories_are_built(ledger):
    epic = ledger.add('Create', '--kind', 'epic')
    ledger.add('Entry', '--kind', 'story', '--parent', epic, '--state', 'landed')

    assert ledger.call('brief', '--by-epic').splitlines() == [
        'No goal',
        f'  #{epic} Create | stories 1/1 | Works awaiting verification | blocker none | next ask none',
    ]


@pytest.fixture
def grouped_epics(ledger):
    goal = ledger.add('Phone create flow', '--kind', 'goal')
    epic = ledger.add('Create', '--kind', 'epic', '--parent', goal)
    ungrouped = ledger.add('Maintenance', '--kind', 'epic')
    sibling = ledger.add('Join', '--kind', 'epic', '--parent', goal)
    ledger.add('Entry', '--kind', 'story', '--parent', epic, '--state', 'landed')
    ledger.add('Preview', '--kind', 'story', '--parent', epic)
    ledger.add('Old scope', '--kind', 'story', '--parent', epic, '--state', 'dropped')
    ledger.add('Legacy task', '--parent', epic)
    return epic, sibling, ungrouped


def test_ac_753_1_brief_groups_epics_and_counts_required_stories(ledger, grouped_epics):
    epic, sibling, ungrouped = grouped_epics
    assert ledger.call('brief', '--by-epic').splitlines() == [
        'Phone create flow',
        f'  #{epic} Create | stories 1/2 | Works not checked | blocker none | next ask none',
        f'  #{sibling} Join | stories 0/0 | Works not checked | blocker none | next ask none',
        'No goal',
        f'  #{ungrouped} Maintenance | stories 0/0 | Works not checked | blocker none | next ask none',
    ]


def test_ac_753_1_brief_reads_epic_verification_and_hides_closed_epics(ledger):
    epic = ledger.add('Create', '--kind', 'epic', '--goal', 'G8')
    dropped = ledger.add('Old epic', '--kind', 'epic', '--goal', 'G8', '--state', 'dropped')
    ledger.add('Entry', '--kind', 'story', '--parent', epic, '--state', 'landed')
    ledger.call('verify', epic, '--receipt', 'receipt:phone', '--env', 'public phone', '--rev', 'deploy-abc')
    ledger.call('add', '--repo', 'other', '--title', 'Other repo', '--kind', 'epic')
    before = ledger.read()

    assert ledger.call('brief', '--by-epic', '--repo', 'demo') == 'No open epics'
    assert ledger.call('brief', '--by-epic', '--all', '--repo', 'demo').splitlines() == [
        'G8',
        f'  #{epic} Create | stories 1/1 | Works pass public phone deploy-abc | blocker none | next ask none',
        f'  #{dropped} Old epic | stories 0/0 | Works not checked | blocker none | next ask none',
    ]
    assert ledger.read() == before


def test_brief_shows_blocker_and_next_unanswered_ask(ledger):
    epic = ledger.add('Create', '--kind', 'epic')
    blocked = ledger.add('Entry', '--kind', 'story', '--parent', epic, '--state', 'blocked')
    ledger.call('set', blocked, '--note', 'Waiting on access')
    answered = ledger.add('Old decision', '--kind', 'story', '--parent', epic)
    ledger.call('ask', answered, '--question', 'Obsolete?')
    ledger.call('answer', answered, '--text', 'Yes', '--via', 'coordinator')
    question = ledger.add('Device', '--kind', 'story', '--parent', epic)
    ledger.call('ask', question, '--question', 'Which phone?')

    assert ledger.call('brief', '--by-epic').splitlines()[-1] == (
        f'  #{epic} Create | stories 0/3 | Works not checked | '
        f'blocker #{blocked} Waiting on access | next ask #{question} Which phone?'
    )


def test_ac_753_2_brief_reserves_a_line_for_epic_overflow(ledger):
    for index in range(12):
        ledger.add(f'Epic {index}', '--kind', 'epic', '--goal', 'G8')

    lines = ledger.call('brief', '--by-epic').splitlines()

    assert len(lines) == 10
    assert lines[-1] == '... 4 more epics'


def test_ac_753_2_brief_caps_utf8_bytes_and_counts_omitted_epics(ledger):
    ledger.add('Small', '--kind', 'epic', '--goal', 'G8')
    ledger.add(chr(0x6F22) * 800, '--kind', 'epic', '--goal', 'G9')
    ledger.add('After overflow', '--kind', 'epic', '--goal', 'G9')

    result = ledger.run('brief', '--by-epic')

    assert result.returncode == 0, result.stderr
    assert len(result.stdout.encode('utf-8')) <= 2048
    assert result.stdout.splitlines()[-1] == '... 2 more epics'
    assert 'G9' not in result.stdout


def test_ac_gate_3_brief_by_epic_shows_gate_state(ledger):
    gate = ledger.add('Play', '--kind', 'epic', '--gate', 'play')

    open_line = ledger.call('brief', '--by-epic').splitlines()[-1]
    ledger.call('set', gate, '--state', 'landed')
    passed_line = ledger.call('brief', '--by-epic', '--all').splitlines()[-1]

    assert open_line.endswith('| next ask none | gate: play (open)')
    assert passed_line.endswith('| next ask none | gate: play (passed)')
