"""Evidence is typed, not just present: a string where a list belongs is rejected with the field named."""
from datetime import date

import pytest

import bounty_constants as K
from bounty_finding import evidence_errors
from bounty_fixtures import make_finding  # noqa: F401
from bounty_triage import triage

TEXT = 'must be a non-empty string'
STRINGS = 'must be a non-empty list of strings'
SIZE = 'must have a positive integer width and height'


@pytest.mark.parametrize('field,value,why', [
    ('project', '', TEXT), ('state', 5, TEXT), ('rule', None, TEXT), ('source', ['x'], TEXT), ('title', '   ', TEXT),
    ('finder', '', TEXT), ('seed', 7, TEXT), ('capture', 5, TEXT), ('context_id', '', TEXT),
    ('controls', [], STRINGS), ('controls', 'welcome-card', STRINGS), ('controls', ['a', 3], STRINGS),
    ('steps', [], STRINGS), ('steps', 'open the page', STRINGS), ('steps', [1], STRINGS),
    ('measured', {}, 'must be a non-empty object'), ('measured', '50x30', 'must be a non-empty object'),
    ('viewport', {'width': 0, 'height': 844}, SIZE), ('viewport', {'width': '390', 'height': 844}, SIZE),
    ('viewport', {'width': 390}, SIZE), ('viewport', {'width': True, 'height': 844}, SIZE),
    ('method', 'telepathy', 'must be one of'), ('needs_input', 'yes', 'must be true or false'),
    ('clip', 5, 'must be a path'),
])
def test_a_wrongly_typed_field_is_named_in_the_rejection(make_finding, field, value, why):
    errors = evidence_errors(make_finding(**{field: value}))
    assert [error for error in errors if field in error and why in error]


def test_a_missing_identity_field_is_a_rejection_not_a_crash(make_finding):
    finding = make_finding()
    del finding['controls']
    got = triage([finding], {}, {}, [], date(2026, 12, 17))['decisions'][0]
    assert (got['action'], got['fingerprint']) == (K.REJECTED, None)
    assert 'controls' in got['reasons'][0]


def test_a_finding_whose_files_are_not_on_disk_is_rejected_when_files_are_checked(make_finding, tmp_path):
    errors = evidence_errors(make_finding(capture='nope.png'), files_under=tmp_path)
    assert errors == ['capture file not found: nope.png']


def test_a_finding_whose_files_exist_passes_the_file_check(make_finding, tmp_path):
    (tmp_path / 'boxed.png').write_bytes(b'png')
    assert evidence_errors(make_finding(), files_under=tmp_path) == []


def test_a_complete_typed_finding_is_accepted(make_finding):
    assert evidence_errors(make_finding(context_id='finder-ctx', clip='clip.webm', needs_input=True)) == []
