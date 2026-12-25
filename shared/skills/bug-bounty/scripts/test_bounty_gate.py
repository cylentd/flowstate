"""The gate blocks only on a confirmed, deterministic P0 or P1 that is still present. Advisory evidence never blocks."""
from datetime import date

import pytest

import bounty_constants as K
from bounty_finding import blocks, fingerprint
from bounty_fixtures import make_finding  # noqa: F401
from bounty_gate import gate
from bounty_triage import triage
from testkit import open_issue, replay_record

TODAY = date(2026, 12, 17)


def gated(findings, runs=(True, True), issues=None, suppressions=None):
    replays = {fingerprint(findings[0]): replay_record(list(runs))}
    return gate(triage(findings, replays, issues or {}, suppressions or [], TODAY))


def test_a_confirmed_deterministic_p1_blocks_and_names_itself(make_finding):
    got = gated([make_finding()])
    assert got['blocked'] is True
    assert [(item['priority'], item['title']) for item in got['blockers']] == [('P1', 'welcome card covers Build')]


@pytest.mark.parametrize('over,runs', [
    ({'priority': 'P2'}, (True, True)),
    ({'priority': 'P0'}, (True, False)),
    ({'priority': 'P0'}, (False, False)),
    ({'priority': 'P0', 'method': K.METHOD_VISION}, (True, True)),
    ({'priority': 'P0', 'method': 'human'}, (True, True)),
])
def test_what_is_not_confirmed_deterministic_and_severe_does_not_block(make_finding, over, runs):
    assert gated([make_finding(**over)], runs)['blocked'] is False


def test_a_vision_p0_merged_with_a_deterministic_p2_does_not_block(make_finding):
    det = make_finding(priority='P2')
    vision = make_finding(priority='P0', method=K.METHOD_VISION, source='vision-pass', finder='crew-v')
    assert gated([det, vision])['blocked'] is False


def test_a_confirmed_p1_that_already_has_an_open_issue_still_blocks(make_finding):
    finding = make_finding()
    assert gated([finding], issues={fingerprint(finding): open_issue()})['blocked'] is True


def test_a_suppressed_finding_does_not_block(make_finding):
    finding = make_finding()
    held = {'fingerprint': fingerprint(finding), 'reason': 'accepted', 'owner': 'ana', 'expires': '2027-01-15', 'reviewed_by': 'ben'}
    assert gated([finding], suppressions=[held])['blocked'] is False


@pytest.mark.parametrize('priority,expected', [('P0', True), ('P1', True), ('P2', False), ('P3', False)])
def test_only_blocking_priorities_block(make_finding, priority, expected):
    assert blocks(make_finding(priority=priority), K.CONFIRMED) is expected
