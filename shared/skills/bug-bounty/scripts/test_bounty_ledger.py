"""The ledger keeps what triage rejected and how each finder is doing, across runs."""
import json
from datetime import date

import pytest

import bounty_constants as K
from bounty_finding import fingerprint
from bounty_fixtures import make_finding  # noqa: F401
from bounty_ledger import empty, load, record, save
from bounty_triage import triage
from testkit import replay_record

TODAY = date(2026, 12, 17)


@pytest.fixture
def triaged(make_finding):
    """crew-a: one confirmed. crew-b: one that did not reproduce and one with a missing capture."""
    good, bad = make_finding(controls=['x']), make_finding(controls=['y'], finder='crew-b')
    broken = make_finding(controls=['z'], finder='crew-b', capture=None)
    replays = {fingerprint(good): replay_record([True, True]), fingerprint(bad): replay_record([False, False])}
    return triage([good, bad, broken], replays, {}, [], TODAY)


def test_counters_are_kept_per_finder(triaged):
    ledger = record(empty(), triaged, run_id='run-1', today=TODAY)
    assert ledger['finders']['crew-a']['submitted'] == 1
    assert (ledger['finders']['crew-a']['filed'], ledger['finders']['crew-a']['confirmed']) == (1, 1)
    assert [ledger['finders']['crew-b'][name] for name in ('submitted', 'dropped', 'rejected', 'not_reproduced')] == [2, 1, 1, 1]


def test_every_counter_exists_for_every_finder(triaged):
    ledger = record(empty(), triaged, run_id='run-1', today=TODAY)
    assert set(ledger['finders']['crew-a']) == set(K.FINDER_COUNTERS)


def test_a_rejection_is_persisted_with_its_reasons_and_finder(triaged):
    ledger = record(empty(), triaged, run_id='run-1', today=TODAY)
    [rejection] = ledger['rejections']
    assert (rejection['finder'], rejection['reasons'], rejection['run_id']) == ('crew-b', ['missing evidence: capture'], 'run-1')
    assert rejection['date'] == '2026-12-17'


def test_the_same_run_recorded_twice_counts_once(triaged):
    once = record(empty(), triaged, run_id='run-1', today=TODAY)
    twice = record(once, triaged, run_id='run-1', today=TODAY)
    assert twice == once


def test_counts_accumulate_across_runs(triaged):
    ledger = record(record(empty(), triaged, run_id='run-1', today=TODAY), triaged, run_id='run-2', today=TODAY)
    assert (ledger['finders']['crew-a']['submitted'], len(ledger['rejections'])) == (2, 2)


def test_a_ledger_survives_a_save_and_load(tmp_path, triaged):
    path = tmp_path / 'ledger.json'
    ledger = record(empty(), triaged, run_id='run-1', today=TODAY)
    save(path, ledger)
    assert load(path) == ledger
    assert json.loads(path.read_text())['version'] == K.LEDGER_VERSION
    assert [item.name for item in tmp_path.iterdir()] == ['ledger.json']


def test_a_missing_ledger_file_loads_as_empty(tmp_path):
    assert load(tmp_path / 'none.json') == empty()
