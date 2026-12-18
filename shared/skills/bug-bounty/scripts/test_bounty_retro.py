import pytest

import bounty_constants as K
from bounty_retro import can_close, prevention_errors, retro_errors


@pytest.fixture
def retro():
    return {
        'issue': 7, 'fingerprint': 'fingerprint-one', 'escape_reason': 'no-check-existed',
        'why': 'nothing dragged from the handle with a prompt on screen', 'link': 'docs/retro/7.md',
        'prevention': {'check': 'drag-on-handle-moves-slider', 'broken_rev': 'rev-broken', 'fixed_rev': 'rev-fixed',
                       'broken_result': K.CHECK_FAILS, 'fixed_result': K.CHECK_PASSES},
    }


def test_complete_retro_has_no_errors(retro):
    assert retro_errors(retro) == []


@pytest.mark.parametrize('field', ['issue', 'fingerprint', 'why', 'link', 'prevention'])
def test_missing_retro_field_is_named(retro, field):
    del retro[field]
    assert retro_errors(retro) == [f'missing retro field: {field}']


def test_escape_reason_must_come_from_the_list(retro):
    retro['escape_reason'] = 'bad luck'
    assert retro_errors(retro) == [f'escape_reason must be one of {list(K.ESCAPE_REASONS)}']


def test_prevention_check_must_fail_on_the_broken_revision(retro):
    retro['prevention']['broken_result'] = K.CHECK_PASSES
    assert prevention_errors(retro['prevention']) == ['the prevention check must fail on the broken revision']


def test_prevention_check_must_pass_on_the_fix(retro):
    retro['prevention']['fixed_result'] = K.CHECK_FAILS
    assert prevention_errors(retro['prevention']) == ['the prevention check must pass on the fixed revision']


def test_broken_and_fixed_revision_must_differ(retro):
    retro['prevention']['fixed_rev'] = retro['prevention']['broken_rev']
    assert prevention_errors(retro['prevention']) == ['broken_rev and fixed_rev must differ']


def test_an_issue_closes_only_with_a_valid_retro_link(retro):
    assert can_close(7, retro) == []
    assert can_close(7, None) == ['no retro: an issue closes with its retro link']


@pytest.mark.parametrize('issue', ['7', 7.0, True, None])
def test_a_retro_issue_that_is_not_an_integer_is_refused_by_type(retro, issue):
    retro['issue'] = issue
    assert can_close(7, retro) == [f'retro issue must be an integer, got {type(issue).__name__}']


def test_a_retro_for_another_issue_does_not_close_this_one(retro):
    assert can_close(8, retro) == ['retro is for issue 7, not 8']
