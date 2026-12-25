from datetime import date

import pytest

import bounty_constants as K
from bounty_evidence import TEXT_RULE
from bounty_finding import fingerprint
from bounty_fixtures import make_finding  # noqa: F401
from bounty_triage import replay_verdict, triage
from testkit import replay_record

TODAY = date(2026, 12, 17)


def run(findings, runs=None, open_issues=None, suppressions=None):
    replays = {fingerprint(f): replay_record(runs) for f in findings} if runs is not None else {}
    return triage(findings, replays, open_issues or {}, suppressions or [], TODAY)


def only(result):
    return result['decisions'][0]


@pytest.mark.parametrize('runs,verdict', [
    ([True, True], K.REPRODUCED), ([False, False], K.NOT_REPRODUCED), ([True, False], K.UNSTABLE),
    ([True], K.UNSTABLE), ([], K.UNREPLAYED), (None, K.UNREPLAYED),
])
def test_replay_verdict(runs, verdict):
    assert replay_verdict(runs) == verdict


def test_reproduced_deterministic_finding_is_filed_confirmed(make_finding):
    got = only(run([make_finding()], [True, True]))
    assert (got['action'], got['confidence'], got['priority']) == (K.FILE, K.CONFIRMED, 'P1')
    assert got['labels'] == [K.LABEL_BASE, 'P1', 'source:layout-finder']


def test_deterministic_finding_with_no_replay_is_not_filed(make_finding):
    got = only(run([make_finding()]))
    assert got['action'] == K.REJECTED
    assert 'not replayed' in got['reasons'][0]


def test_not_reproduced_is_dropped_and_counted_against_its_finder(make_finding):
    result = run([make_finding()], [False, False])
    assert only(result)['action'] == K.DROPPED
    assert result['finder_stats']['crew-a'] == {'replayed': 1, 'not_reproduced': 1, 'false_positive_rate': 1.0}


def test_false_positive_rate_is_per_finder(make_finding):
    good, bad = make_finding(controls=['x']), make_finding(controls=['y'], finder='crew-b')
    replays = {fingerprint(good): replay_record([True, True]), fingerprint(bad): replay_record([False, False])}
    stats = triage([good, bad], replays, {}, [], TODAY)['finder_stats']
    assert stats['crew-a']['false_positive_rate'] == 0.0
    assert stats['crew-b']['false_positive_rate'] == 1.0


def test_unstable_replay_is_filed_unconfirmed_and_capped(make_finding):
    got = only(run([make_finding(priority='P0')], [True, False]))
    assert (got['action'], got['confidence'], got['priority']) == (K.FILE, K.UNCONFIRMED, K.VISION_PRIORITY_CAP)


def test_vision_finding_unreplayed_without_confirmation_is_not_filed(make_finding):
    got = only(run([make_finding(method=K.METHOD_VISION, priority='P1')]))
    assert (got['action'], got['reasons']) == (K.REJECTED, [K.VISION_NEEDS_CONFIRMATION])


CHECK = {'kind': K.CONFIRM_CHECK, 'check': 'partial-cover at first-visit', 'ok': True}


def test_vision_finding_unreplayed_with_a_deterministic_check_is_filed_unconfirmed_at_p2(make_finding):
    got = only(run([make_finding(method=K.METHOD_VISION, priority='P1', confirmation=CHECK)]))
    assert (got['action'], got['confidence'], got['priority']) == (K.FILE, K.UNCONFIRMED, 'P2')


@pytest.mark.parametrize('confirmation', [
    {**CHECK, 'ok': False}, {**CHECK, 'check': ''}, {**CHECK, 'kind': 'my own opinion'}, 'yes', {},
])
def test_a_confirmation_that_is_not_a_passing_deterministic_check_does_not_count(make_finding, confirmation):
    got = only(run([make_finding(method=K.METHOD_VISION, confirmation=confirmation)]))
    assert (got['action'], got['reasons']) == (K.REJECTED, [K.VISION_NEEDS_CONFIRMATION])


@pytest.mark.parametrize('missing', ['standard', 'effect'])
def test_a_vision_finding_names_the_violated_standard_and_the_user_effect(make_finding, missing):
    got = only(run([make_finding(method=K.METHOD_VISION, **{missing: ' '})], [True, True]))
    assert (got['action'], got['reasons']) == (K.REJECTED, [f'{missing} {TEXT_RULE}'])


def test_the_issue_body_states_the_standard_and_the_user_effect(make_finding):
    body = only(run([make_finding(standard='no cover over controls', effect='cannot build')], [True, True]))['body']
    assert 'Standard violated: no cover over controls' in body
    assert 'User effect: cannot build' in body


def test_vision_finding_that_reproduces_is_confirmed_but_stays_advisory_at_p2(make_finding):
    got = only(run([make_finding(method=K.METHOD_VISION, priority='P1')], [True, True]))
    assert (got['confidence'], got['priority']) == (K.CONFIRMED, K.VISION_PRIORITY_CAP)


def test_open_issue_with_the_same_fingerprint_is_a_duplicate(make_finding):
    finding = make_finding()
    issue = {'number': 23, 'state': K.ISSUE_OPEN, 'priority': 'P1', 'confidence': K.CONFIRMED}
    got = only(run([finding], [True, True], open_issues={fingerprint(finding): issue}))
    assert (got['action'], got['issue']) == (K.DUPLICATE, 23)


def test_same_fingerprint_in_one_batch_merges_and_keeps_the_highest_priority(make_finding):
    a = make_finding(priority='P2', viewport={'width': 390, 'height': 844}, finder='crew-a')
    b = make_finding(priority='P1', viewport={'width': 1500, 'height': 920}, finder='crew-b', source='vision-pass')
    result = run([a, b], [True, True])
    assert len(result['decisions']) == 1
    assert only(result)['priority'] == 'P1'
    assert only(result)['sources'] == ['layout-finder', 'vision-pass']
    assert only(result)['viewports'] == ['390x844', '1500x920']


def test_every_viewport_an_aggregated_finding_was_seen_at_reaches_the_decision(make_finding):
    phone, desktop = {'width': 390, 'height': 844}, {'width': 1500, 'height': 920}
    finding = make_finding(viewport=phone, viewports=[phone, desktop])
    assert only(run([finding], [True, True]))['viewports'] == ['390x844', '1500x920']


def test_finding_with_incomplete_evidence_is_rejected(make_finding):
    got = only(run([make_finding(capture=None)], [True, True]))
    assert (got['action'], got['reasons']) == (K.REJECTED, ['missing evidence: capture'])


def suppression(finding, **over):
    base = {'fingerprint': fingerprint(finding), 'reason': 'accepted layout', 'owner': 'ana',
            'expires': '2027-01-15', 'reviewed_by': 'ben'}
    return {**base, **over}


def test_valid_suppression_suppresses_the_finding(make_finding):
    finding = make_finding()
    result = run([finding], [True, True], suppressions=[suppression(finding)])
    assert only(result)['action'] == K.SUPPRESSED


@pytest.mark.parametrize('over,why', [
    ({'expires': '2026-12-16'}, 'expired'), ({'reason': ''}, 'missing reason'),
    ({'reviewed_by': 'ana'}, 'reviewer is the owner'), ({'expires': '2027-06-30'}, 'expiry more than'),
])
def test_bad_suppression_does_not_suppress_and_is_reported(make_finding, over, why):
    finding = make_finding()
    result = run([finding], [True, True], suppressions=[suppression(finding, **over)])
    assert only(result)['action'] == K.FILE
    assert why in result['suppression_errors'][0]
