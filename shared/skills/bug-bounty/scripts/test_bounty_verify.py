"""Closure verification: a retro closes an issue only when the receipt, the replays and the git history back it."""
import pytest

import bounty_constants as K
from bounty_fixtures import case, repo  # noqa: F401
from bounty_verify import closure_errors
from closure_kit import BROKEN, CLEAN, FIXED_START, ISSUE, Case
from testkit import replay_record


def test_a_receipt_backed_closure_has_no_errors(case):
    assert case.errors() == []


def test_a_missing_retro_is_still_the_shape_error(case):
    assert closure_errors(ISSUE, None, case.base, case.repo['path']) == ['no retro: an issue closes with its retro link']


def test_a_prevention_without_a_receipt_path_cannot_close(case):
    del case.retro['prevention']['receipt']
    assert case.errors() == ['the prevention names no receipt: a closure needs the prevention receipt']


def test_a_receipt_file_that_is_not_there_cannot_close(case):
    case.retro['prevention']['receipt'] = 'gone.json'
    assert case.errors() == ['receipt file not found: gone.json']


@pytest.mark.parametrize('field', ['broken_rev', 'fixed_rev'])
def test_a_receipt_for_other_revisions_does_not_back_the_retro(case, field):
    receipt = case.receipt()
    receipt[field] = 'other'
    case.save_receipt(receipt)
    assert case.errors() == [f"receipt {field} 'other' differs from the retro {case.retro['prevention'][field]!r}"]


def test_a_receipt_without_an_entry_for_a_revision_is_incomplete(case):
    receipt = case.receipt()
    del receipt['revisions'][case.fixed_rev]
    case.save_receipt(receipt)
    assert case.errors() == [f'receipt has no revision entry for {case.fixed_rev}']


def test_a_replay_file_that_is_not_there_cannot_close(case):
    (case.base / case.replay_path(case.fixed_rev)).unlink()
    assert case.errors() == [f'replay file not found: {case.replay_path(case.fixed_rev)}']


def test_a_replay_file_edited_after_the_receipt_is_caught(case):
    case.write_replay(case.fixed_rev, replay_record(CLEAN, start=FIXED_START, edited=True))
    assert case.errors() == [f'replay file hash differs from the receipt: {case.replay_path(case.fixed_rev)}']


def test_a_non_boolean_replay_outcome_cannot_close(case):
    case.write_replay(case.broken_rev, {'runs': ['yes'] * K.REPLAY_RUNS, 'per_run': []})
    case.rehash(case.broken_rev)
    assert case.errors() == [f"broken replay: non-boolean replay outcome: {['yes'] * K.REPLAY_RUNS!r}"]


@pytest.mark.parametrize('side, runs, verdict, want', [
    ('broken', CLEAN, K.NOT_REPRODUCED, K.REPRODUCED),
    ('broken', [True, False, True], K.UNSTABLE, K.REPRODUCED),
    ('fixed', BROKEN, K.REPRODUCED, K.NOT_REPRODUCED),
    ('fixed', [True, False, False], K.UNSTABLE, K.NOT_REPRODUCED)])
def test_the_verdict_comes_from_the_runs_not_from_the_retro_strings(case, side, runs, verdict, want):
    rev = case.broken_rev if side == 'broken' else case.fixed_rev
    start = 0 if side == 'broken' else FIXED_START
    case.write_replay(rev, replay_record(runs, start=start))
    case.rehash(rev)
    assert case.errors() == [f'{side} replay verdict is {verdict}; expected {want}']


def test_replays_that_share_a_context_are_not_independent(tmp_path, repo):
    assert Case(tmp_path, repo, fixed_start=0).errors() == ['the broken and fixed replays share a browser context']


def test_a_resolved_sha_that_is_not_the_revision_cannot_close(case):
    receipt = case.receipt()
    receipt['revisions'][case.fixed_rev]['resolved_sha'] = 'f' * 40
    case.save_receipt(receipt)
    assert case.errors() == [f'fixed resolved_sha does not match {case.fixed_rev} in the repository']


def test_two_names_for_one_commit_are_not_a_fix(tmp_path, repo):
    assert Case(tmp_path, repo, fixed='alias').errors() == ['the broken and fixed revisions are the same commit']


def test_no_commit_that_says_fixes_the_issue_cannot_close(tmp_path, repo):
    other = 77
    assert Case(tmp_path, repo, issue=other).errors(issue=other) == [
        f'no commit between {repo["broken"]} and {repo["fixed"]} says Fixes #{other}']
