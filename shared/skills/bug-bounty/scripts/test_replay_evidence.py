"""What a replay keeps: every run's own measurements, where it ran, and only boolean outcomes."""
import json

import pytest

import bounty_constants as K
from replay import replay
from test_replay import CARD_PAGE, overlap_spec, page_url

RANDOM_FACT = {'id': 'noise', 'js': '() => ({ok: false, facts: {draw: Math.random()}})'}


@pytest.fixture
def broken_url(tmp_path):
    return page_url(tmp_path, 'broken', CARD_PAGE.format(card_top=90))


def test_each_run_keeps_its_own_measurements_not_just_the_first(tmp_path, broken_url):
    got = replay(overlap_spec(checks=[RANDOM_FACT]), broken_url, tmp_path / 'out')
    draws = [run['facts']['noise']['draw'] for run in got['per_run']]
    assert (len(draws), len(set(draws))) == (K.REPLAY_RUNS, K.REPLAY_RUNS)
    assert [run['reproduced'] for run in got['per_run']] == got['runs']


def test_each_run_records_how_long_it_took(tmp_path, broken_url):
    got = replay(overlap_spec(), broken_url, tmp_path / 'out')
    assert all(run['duration_s'] > 0 for run in got['per_run'])


def test_every_run_is_a_distinct_context_that_started_with_empty_storage(tmp_path, broken_url):
    got = replay(overlap_spec(), broken_url, tmp_path / 'out')
    seen = [run['provenance'] for run in got['per_run']]
    assert len({item['context_id'] for item in seen}) == K.REPLAY_RUNS
    assert [(item['fresh'], item['storage_empty']) for item in seen] == [(True, True)] * K.REPLAY_RUNS


def seed_cookie(context):
    context.add_cookies([{'name': 'seen', 'value': '1', 'url': 'http://127.0.0.1/'}])


def test_a_context_that_was_prepared_with_state_is_not_called_empty(tmp_path, broken_url):
    got = replay(overlap_spec(), broken_url, tmp_path / 'out', prepare=seed_cookie)
    assert [run['provenance']['storage_empty'] for run in got['per_run']] == [False] * K.REPLAY_RUNS


@pytest.mark.parametrize('ok', ['1', '"true"', 'null', 'undefined'])
def test_a_check_that_answers_with_a_non_boolean_is_an_error_not_a_verdict(tmp_path, broken_url, ok):
    check = {'id': 'loose', 'js': f'() => ({{ok: {ok}, facts: {{}}}})'}
    with pytest.raises(ValueError, match='non-boolean'):
        replay(overlap_spec(checks=[check]), broken_url, tmp_path / 'out')


def test_the_receipt_on_disk_carries_the_per_run_measurements(tmp_path, broken_url):
    replay(overlap_spec(), broken_url, tmp_path / 'out')
    saved = json.loads((tmp_path / 'out' / 'card-over-build.json').read_text())
    assert len(saved['per_run']) == K.REPLAY_RUNS
