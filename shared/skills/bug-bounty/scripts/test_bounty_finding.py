import pytest

import bounty_constants as K
from bounty_finding import blocks, effective_priority, evidence_errors, fingerprint, issue_body, issue_title, labels
from bounty_fixtures import make_finding  # noqa: F401


def test_fingerprint_ignores_control_order_and_viewport(make_finding):
    a = make_finding(controls=['a', 'b'])
    b = make_finding(controls=['b', 'a'], viewport={'width': 1500, 'height': 920})
    assert fingerprint(a) == fingerprint(b)
    assert len(fingerprint(a)) == K.FINGERPRINT_LEN


@pytest.mark.parametrize('field,value', [
    ('project', 'other'), ('state', 'return-visit'), ('rule', 'offscreen'), ('controls', ['welcome-card']),
])
def test_fingerprint_changes_with_each_identity_field(make_finding, field, value):
    assert fingerprint(make_finding()) != fingerprint(make_finding(**{field: value}))


def test_complete_finding_has_no_evidence_errors(make_finding):
    assert evidence_errors(make_finding()) == []


@pytest.mark.parametrize('field', K.EVIDENCE_FIELDS)
def test_missing_evidence_field_is_named(make_finding, field):
    errors = evidence_errors(make_finding(**{field: None}))
    assert errors == [f'missing evidence: {field}']


def test_input_bug_without_clip_is_rejected(make_finding):
    errors = evidence_errors(make_finding(needs_input=True, clip=None))
    assert errors == [f'missing evidence: {K.CLIP_FIELD} (the bug needs input or motion)']


def test_input_bug_with_clip_passes(make_finding):
    assert evidence_errors(make_finding(needs_input=True, clip='drag.webm')) == []


@pytest.mark.parametrize('priority', ['P7', 'high', None])
def test_unknown_priority_is_an_error(make_finding, priority):
    assert evidence_errors(make_finding(priority=priority)) == [f'unknown priority: {priority}']


def test_vision_finding_is_capped_at_p2(make_finding):
    vision = make_finding(method=K.METHOD_VISION, priority='P0')
    assert effective_priority(vision) == K.VISION_PRIORITY_CAP


def test_vision_finding_below_the_cap_keeps_its_priority(make_finding):
    assert effective_priority(make_finding(method=K.METHOD_VISION, priority='P3')) == 'P3'


def test_deterministic_finding_keeps_its_priority(make_finding):
    assert effective_priority(make_finding(priority='P0')) == 'P0'


def test_only_a_confirmed_deterministic_finding_blocks(make_finding):
    assert blocks(make_finding(), K.CONFIRMED) is True
    assert blocks(make_finding(), K.UNCONFIRMED) is False
    assert blocks(make_finding(method=K.METHOD_VISION), K.CONFIRMED) is False


def test_labels_carry_base_priority_and_source(make_finding):
    assert labels(make_finding(), 'P1') == [K.LABEL_BASE, 'P1', f'{K.SOURCE_LABEL_PREFIX}layout-finder']


def test_issue_title_names_the_priority(make_finding):
    assert issue_title(make_finding(), 'P1') == f'[{K.LABEL_BASE}][P1] welcome card covers Build'


def test_issue_body_holds_the_evidence_and_repro(make_finding):
    body = issue_body(make_finding(), K.CONFIRMED, 'P1')
    for part in ('sharedPx', 'empty-storage', '390x844', 'boxed.png', 'open /', K.CONFIRMED):
        assert part in body
