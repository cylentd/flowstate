import pytest

from test_ledger_levels import ledger


def states(ledger):
    return {str(item['id']): item['state'] for item in ledger.read()}


@pytest.fixture
def two_items(ledger):
    return ledger.add('First'), ledger.add('Second')


def test_batch_applies_two_writes_in_order(ledger, two_items):
    first, second = two_items

    result = ledger.run('batch', f'set {first} --state running', f'set {second} --state blocked')

    assert result.returncode == 0
    assert states(ledger) == {first: 'running', second: 'blocked'}
    assert result.stdout.splitlines()[0] == f'== set {first} --state running'
    assert f'== set {second} --state blocked' in result.stdout.splitlines()


def test_batch_keeps_a_quoted_note_as_one_argument(ledger, two_items):
    first, _ = two_items

    result = ledger.run('batch', f'set {first} --state running --note "two words"')

    assert result.returncode == 0
    assert [item['note'] for item in ledger.read() if str(item['id']) == first] == ['two words']


def test_batch_stops_at_first_failure_and_skips_the_rest(ledger, two_items):
    first, second = two_items

    result = ledger.run('batch', f'set {first} --state bogus', f'set {second} --state running')

    assert result.returncode == 2
    assert states(ledger) == {first: 'queued', second: 'queued'}
    assert f'set {first} --state bogus' in result.stderr
    assert '1 skipped' in result.stderr


def test_batch_returns_the_failed_lines_exit_code_after_earlier_writes(ledger, two_items):
    first, _ = two_items

    result = ledger.run('batch', f'set {first} --state running', 'set 9999 --state running')

    assert result.returncode != 0
    assert states(ledger)[first] == 'running'
    assert '0 skipped' in result.stderr


def test_batch_refuses_a_nested_batch(ledger, two_items):
    first, _ = two_items

    result = ledger.run('batch', f'set {first} --state running', 'batch "set 1 --state running"')

    assert result.returncode == 2
    assert states(ledger)[first] == 'running'
    assert 'nested' in result.stderr


def test_batch_refuses_an_empty_batch(ledger):
    result = ledger.run('batch')

    assert result.returncode == 2
    assert 'empty' in result.stderr


def test_batch_reports_bad_flags_as_that_lines_failure(ledger, two_items):
    first, second = two_items

    result = ledger.run('batch', f'set {first} --nope 1', f'set {second} --state running')

    assert result.returncode == 2
    assert states(ledger)[second] == 'queued'
    assert f'set {first} --nope 1' in result.stderr
    assert '1 skipped' in result.stderr
