"""Triage decisions become gh commands and an issue body. Nothing here runs gh."""
from datetime import date

import pytest

import bounty_constants as K
from bounty_finding import fingerprint
from bounty_fixtures import make_finding  # noqa: F401
from bounty_issues import issue_commands
from bounty_triage import triage
from testkit import open_issue, replay_record

TODAY = date(2026, 12, 17)
REPO = 'acme/myapp'
LEAD = {'priority': 'P1', 'decided_by': K.LEAD, 'reason': 'blocks the first visit'}


def decision_for(finding, runs=(True, True), issue=None, lead=None, extra=()):
    key = fingerprint(finding)
    result = triage([finding, *extra], {key: replay_record(list(runs))}, {key: issue} if issue else {}, [], TODAY,
                    lead_decisions={key: lead} if lead else None)
    return result['decisions'][0]


def test_a_new_finding_becomes_one_gh_create_with_its_labels(make_finding):
    [create] = issue_commands(decision_for(make_finding()), REPO)
    assert create[:5] == ['gh', 'issue', 'create', '-R', REPO]
    assert create[create.index('--label') + 1] == ','.join([K.LABEL_BASE, 'P1', 'source:layout-finder'])
    assert create[create.index('--title') + 1] == '[bug-bounty][P1] welcome card covers Build'


def test_the_body_carries_the_evidence_the_replay_and_the_fix_trailer(make_finding):
    body = decision_for(make_finding())['body']
    assert fingerprint(make_finding()) in body
    assert '- run 0: reproduced, 1.5 s' in body
    assert 'Replay: reproduced in 2 of 2 fresh contexts' in body
    assert K.FIX_TRAILER.format(n='N') in body


def test_advisory_evidence_is_listed_as_advisory_in_the_body(make_finding):
    vision = make_finding(priority='P0', method=K.METHOD_VISION, source='vision-pass', finder='crew-v')
    body = decision_for(make_finding(priority='P2'), extra=[vision])['body']
    assert 'Advisory only (cannot raise severity): vision-pass' in body


def test_confirming_an_unconfirmed_issue_drops_the_label_and_says_why(make_finding):
    finding = make_finding()
    edit, comment = issue_commands(decision_for(finding, issue=open_issue(confidence=K.UNCONFIRMED)), REPO)
    assert edit[:4] == ['gh', 'issue', 'edit', '23']
    assert edit[edit.index('--remove-label') + 1] == K.UNCONFIRMED_LABEL
    assert comment[:4] == ['gh', 'issue', 'comment', '23']


def test_a_closed_issue_that_reproduces_is_reopened_with_a_comment(make_finding):
    reopen, comment = issue_commands(decision_for(make_finding(), issue=open_issue(state=K.ISSUE_CLOSED)), REPO)
    assert (reopen[:4], comment[:4]) == (['gh', 'issue', 'reopen', '23'], ['gh', 'issue', 'comment', '23'])


def test_a_priority_change_without_a_lead_decision_only_asks_for_one(make_finding):
    [comment] = issue_commands(decision_for(make_finding(), issue=open_issue(priority='P2')), REPO)
    assert comment[:4] == ['gh', 'issue', 'comment', '23']
    assert 'Lead decision needed: P2 to P1' in comment[comment.index('--body') + 1]


def test_a_lead_decision_swaps_the_priority_label_and_names_who_decided(make_finding):
    edit, comment = issue_commands(decision_for(make_finding(), issue=open_issue(priority='P2'), lead=LEAD), REPO)
    assert (edit[edit.index('--remove-label') + 1], edit[edit.index('--add-label') + 1]) == ('P2', 'P1')
    assert 'lead: blocks the first visit' in comment[comment.index('--body') + 1]


def test_a_repeat_of_a_settled_duplicate_says_nothing(make_finding):
    assert issue_commands(decision_for(make_finding(), issue=open_issue()), REPO) == []


@pytest.mark.parametrize('runs', [(False, False), (True, False)])
def test_a_finding_that_is_dropped_or_unstable_without_an_issue(make_finding, runs):
    commands = issue_commands(decision_for(make_finding(), runs=runs), REPO)
    assert [command[2] for command in commands] == ([] if runs == (False, False) else ['create'])


def test_every_command_is_an_argument_list_not_a_shell_string(make_finding):
    commands = issue_commands(decision_for(make_finding()), REPO)
    assert all(isinstance(part, str) for command in commands for part in command)
