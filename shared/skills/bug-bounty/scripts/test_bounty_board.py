"""The cross-repo board is a generated contract; it is never executed here, and it names the scope it needs."""
import pytest

import bounty_constants as K
from bounty_board import BoardGateError, board_contract, item_commands, scope_status

REPOS = ['acme/app', 'acme/tools']
CONTRACT = board_contract('acme', 7, REPOS, 'Quality Board')
RUNS = [{'reproduced': True, 'provenance': {'context_id': f'c{i}', 'fresh': True, 'storage_empty': True}} for i in (1, 2)]
RECEIPT = {'runs': [True, True], 'per_run': RUNS}
GH_AUTH = """github.com
  ✓ Logged in to github.com account someone (keyring)
  - Token scopes: {scopes}
"""
DECISION = {'priority': 'P1', 'confidence': K.CONFIRMED, 'sources': ['layout-finder'], 'fingerprint': 'fingerprint-one'}


def test_the_board_has_the_agreed_fields_with_their_options():
    fields = {field['name']: field for field in CONTRACT['fields']}
    assert list(fields) == list(K.BOARD_FIELDS)
    assert fields['Status']['options'] == list(K.BOARD_STATUSES)
    assert fields['Priority']['options'] == list(K.PRIORITIES)


def test_every_repo_has_an_add_rule_and_a_close_rule():
    rules = [(rule['repo'], rule['on']) for rule in CONTRACT['rules']]
    assert sorted(rules) == sorted((repo, event) for repo in REPOS for event in ('labeled', 'closed'))


def test_the_contract_says_it_was_not_run_and_which_scope_it_needs():
    assert (CONTRACT['executed'], CONTRACT['requires_scope']) == (False, K.BOARD_SCOPE)


def test_setup_creates_one_field_per_board_field_as_argument_lists():
    setup = CONTRACT['setup_commands']
    assert [command[3] for command in setup] == ['7'] * len(K.BOARD_FIELDS)
    assert all(command[:3] == ['gh', 'project', 'field-create'] for command in setup)


def test_a_new_issue_is_added_then_each_field_is_set_from_the_decision():
    commands = item_commands(DECISION, 'https://github.com/acme/app/issues/7', 'acme', 7, RECEIPT)
    assert commands[0][:3] == ['gh', 'project', 'item-add']
    flat = [' '.join(command) for command in commands[1:]]
    assert any('{option_id:Priority:P1}' in line for line in flat)
    assert any('--text fingerprint-one' in line for line in flat)
    assert any('{option_id:Status:Triaged}' in line for line in flat)


@pytest.mark.parametrize('scopes,ok,missing', [
    ("'gist', 'read:org', 'repo', 'workflow'", False, ['project']),
    ("'gist', 'project', 'repo'", True, []),
])
def test_scope_status_reads_gh_auth_status(scopes, ok, missing):
    got = scope_status(GH_AUTH.format(scopes=scopes))
    assert (got['ok'], got['missing']) == (ok, missing)


def test_a_status_text_with_no_scope_line_is_reported_not_guessed():
    assert scope_status('You are not logged in')['ok'] is False


def test_the_project_name_comes_from_the_caller_not_the_skill():
    assert CONTRACT['project'] == {'owner': 'acme', 'number': 7, 'name': 'Quality Board'}


@pytest.mark.parametrize('name', ['', '  ', None])
def test_a_board_without_a_project_name_is_refused(name):
    with pytest.raises(ValueError, match='project name'):
        board_contract('acme', 7, REPOS, name)


def test_the_status_options_are_the_ones_github_uses():
    assert K.BOARD_STATUSES == ('Triaged', 'Fixing', 'Retro due', 'Closed')


def test_the_labelled_rule_requires_a_replay_receipt_before_triaged():
    labelled = [rule for rule in CONTRACT['rules'] if rule['on'] == 'labeled']
    assert all(rule['when']['replay_receipt'] is True for rule in labelled)


@pytest.mark.parametrize('record', [{}, {'runs': []}, {'runs': [True, True]}, {'runs': [1, 1], 'per_run': RUNS}])
def test_an_issue_moves_to_triaged_only_with_a_replay_receipt(record):
    with pytest.raises(BoardGateError):
        item_commands(DECISION, 'https://github.com/acme/app/issues/1', 'acme', 7, record)
