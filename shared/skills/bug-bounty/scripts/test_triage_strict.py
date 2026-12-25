"""Triage trusts only boolean outcomes from independent fresh contexts, and advisory evidence never blocks."""
from datetime import date

import pytest

import bounty_constants as K
from bounty_finding import fingerprint
from bounty_fixtures import make_finding  # noqa: F401
from bounty_triage import replay_verdict, triage
from testkit import edit_provenance, open_issue, replay_record

TODAY = date(2026, 12, 17)
GOOD = replay_record([True, True])
OWN_CONTEXT = GOOD['per_run'][0]['provenance']['context_id']


def run(findings, record, issues=None, lead=None):
    replays = {fingerprint(findings[0]): record}
    return triage(findings, replays, issues or {}, [], TODAY, lead_decisions=lead)


def only(result):
    return result['decisions'][0]


@pytest.mark.parametrize('runs', [[1, 1], ['true', 'true'], [None, True], [1.0, 0.0]])
def test_a_non_boolean_outcome_is_invalid_not_a_verdict(runs):
    assert replay_verdict(runs) == K.INVALID


@pytest.mark.parametrize('record,why', [
    ({'runs': [True, True]}, 'no per-run'),
    ({**GOOD, 'per_run': GOOD['per_run'][:1]}, 'per-run records'),
    (edit_provenance(GOOD, 1, context_id=OWN_CONTEXT), 'same context'),
    (edit_provenance(GOOD, 0, fresh=False), 'not fresh'),
    (edit_provenance(GOOD, 0, storage_empty=False), 'storage was not empty'),
    ({**GOOD, 'runs': [True, False]}, 'disagree'),
])
def test_a_replay_without_independent_fresh_provenance_is_invalid(make_finding, record, why):
    got = only(run([make_finding()], record))
    assert (got['verdict'], got['action']) == (K.INVALID, K.REJECTED)
    assert why in got['reasons'][0]


def test_a_replay_in_the_finders_own_context_is_invalid(make_finding):
    got = only(run([make_finding(context_id=OWN_CONTEXT)], GOOD))
    assert (got['verdict'], 'finder context' in got['reasons'][0]) == (K.INVALID, True)


def test_an_invalid_replay_is_not_counted_as_a_false_positive(make_finding):
    assert run([make_finding()], {'runs': [1, 1]})['finder_stats'] == {}


def test_an_advisory_member_cannot_promote_a_merged_deterministic_finding(make_finding):
    det = make_finding(priority='P2')
    vision = make_finding(priority='P0', method=K.METHOD_VISION, source='vision-pass', finder='crew-v')
    got = only(run([det, vision], GOOD))
    assert (got['priority'], got['advisory']) == ('P2', ['vision-pass'])


def test_advisory_findings_alone_are_capped_even_when_confirmed(make_finding):
    human = make_finding(priority='P0', method='human')
    assert only(run([human], GOOD))['priority'] == K.VISION_PRIORITY_CAP


@pytest.mark.parametrize('issue,runs,action', [
    (open_issue(confidence=K.UNCONFIRMED), [True, True], K.CONFIRM),
    (open_issue(), [True, True], K.DUPLICATE),
    (open_issue(state=K.ISSUE_CLOSED), [True, True], K.REOPEN),
    (open_issue(state=K.ISSUE_CLOSED), [False, False], K.DROPPED),
    (open_issue(state=K.ISSUE_CLOSED), [True, False], K.DUPLICATE),
])
def test_an_existing_issue_is_confirmed_reopened_or_left_alone(make_finding, issue, runs, action):
    finding = make_finding()
    got = only(run([finding], replay_record(runs), issues={fingerprint(finding): issue}))
    assert got['action'] == action
    assert got.get('issue') == (None if action == K.DROPPED else issue['number'])


def decided(**over):
    return {'priority': 'P1', 'decided_by': K.LEAD, 'reason': 'blocks the first visit', **over}


def priority_of(make_finding, lead, issue_priority='P2'):
    finding = make_finding(priority='P1')
    issue = open_issue(priority=issue_priority)
    return only(run([finding], GOOD, {fingerprint(finding): issue}, {fingerprint(finding): lead} if lead else None))


def test_a_priority_change_waits_for_an_explicit_lead_decision(make_finding):
    got = priority_of(make_finding, None)
    assert (got['priority'], got['priority_pending'], 'priority_update' in got) == ('P2', {'from': 'P2', 'to': 'P1'}, False)


def test_a_lead_decision_updates_the_priority_and_records_who_and_why(make_finding):
    got = priority_of(make_finding, decided())
    assert got['priority'] == 'P1'
    assert got['priority_update'] == {'from': 'P2', 'to': 'P1', 'decided_by': K.LEAD, 'reason': 'blocks the first visit'}


@pytest.mark.parametrize('lead', [decided(decided_by='crew-a'), decided(reason=''), decided(priority='P9')])
def test_a_decision_that_is_not_the_leads_is_ignored(make_finding, lead):
    got = priority_of(make_finding, lead)
    assert (got['priority'], 'priority_update' in got) == ('P2', False)
