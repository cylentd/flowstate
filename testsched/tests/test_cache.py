"""Tests for testsched.cache: results, hit, never-cached, flaky, verify and lies, the land gate (SPEC 9, 13).
Manifests here are built by hand in the keys.py shape over a scratch git repo's files.
Run: python -m pytest testsched/tests/test_cache.py"""
import datetime
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from loadgate import state  # noqa: E402
from testsched import cache, keys  # noqa: E402

UNIT = "tests/test_a.py"
NOW = 1_800_000_000.0
DAY = 86400.0


def git(*args):
    subprocess.run(["git", *args], check=True, capture_output=True)


@pytest.fixture(autouse=True)
def lg_home(tmp_path, monkeypatch):
    monkeypatch.setenv("LOADGATE_HOME", str(tmp_path / "lg"))
    for name in ("LOADGATE", "TESTSCHED", "TW_SLOTS"):
        monkeypatch.delenv(name, raising=False)
    return state.home()


@pytest.fixture
def repo(tmp_path):
    """A clone of a bare origin, with one data file a unit reads."""
    git("init", "--bare", "-q", str(tmp_path / "origin.git"))
    git("clone", "-q", str(tmp_path / "origin.git"), str(tmp_path / "work"))
    work = tmp_path / "work"
    (work / "data").mkdir()
    (work / "data" / "a.json").write_text('{"n": 1}\n')
    return work


def manifest(root, unit=UNIT, outcome="passed", flags=(), key="k1", date=None):
    return {"version": 1, "unit": unit, "key": key, "args": [unit], "config": "absent", "repo_env": [],
            "date": date or keys.pacific_date(), "interp": "i", "outcome": outcome, "flags": list(flags),
            "missing_events": [],
            "inputs": {"files": {"data/a.json": keys.blob_hash(os.path.join(root, "data", "a.json"))},
                       "dirs": {}, "pydirs": {}, "trees": {}, "env": {}}}


def events(home, kind):
    path = home / "events.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    return [r for r in rows if r["kind"] == kind]


def results(repo):
    return list(cache.repo_dir(repo).glob("*/results/*.json"))


# ---- hit ----

def test_a_stored_pass_is_a_hit_for_the_same_key_and_inputs(repo):
    assert cache.put(repo, manifest(repo), now=NOW) == "stored"
    assert cache.lookup(repo, UNIT, "k1", repo)["key"] == "k1"
    assert cache.verdict(repo, UNIT, "k1", repo, now=NOW) == "hit"


def test_another_key_is_a_miss(repo):
    cache.put(repo, manifest(repo), now=NOW)
    assert cache.lookup(repo, UNIT, "k2", repo) is None
    assert cache.verdict(repo, UNIT, "k2", repo, now=NOW) == "miss"


def test_an_edited_input_is_a_miss(repo):
    cache.put(repo, manifest(repo), now=NOW)
    (repo / "data" / "a.json").write_text('{"n": 2}\n')
    assert cache.verdict(repo, UNIT, "k1", repo, now=NOW) == "miss"


def test_a_pass_from_an_earlier_pacific_day_is_never_served_and_trim_removes_it(repo):
    cache.put(repo, manifest(repo, date="2026-10-06"), now=NOW)
    assert cache.lookup(repo, UNIT, None, repo, today="2026-10-07") is None
    cache.trim(today="2026-10-07")
    assert results(repo) == []


def test_only_the_newest_8_results_of_a_unit_are_matched(repo):
    cache.put(repo, manifest(repo), now=NOW)
    for i in range(8):
        newer = manifest(repo, key=f"other{i}")
        newer["inputs"]["files"]["data/a.json"] = "0" * 40
        cache.put(repo, newer, now=NOW + i + 1)
    assert cache.lookup(repo, UNIT, "k1", repo) is None


# ---- failures and never-cached ----

def test_a_failure_writes_no_result(repo):
    assert cache.put(repo, manifest(repo, outcome="failed"), now=NOW) == "failed"
    assert results(repo) == []
    assert cache.verdict(repo, UNIT, "k1", repo, now=NOW) == "miss"


def test_a_failure_on_the_same_manifest_drops_the_cached_pass(repo):
    cache.put(repo, manifest(repo), now=NOW)
    cache.put(repo, manifest(repo, outcome="failed"), now=NOW + 1)
    assert results(repo) == []


@pytest.mark.parametrize("flag", ["subprocess", "socket", "clock", "opaque", "marked"])
def test_a_flagged_unit_is_never_while_its_inputs_match_and_a_miss_after_an_edit(repo, flag):
    assert cache.put(repo, manifest(repo, flags=[flag]), now=NOW) == "flagged"
    assert results(repo) == []
    assert cache.verdict(repo, UNIT, "k1", repo, now=NOW) == "never"
    (repo / "data" / "a.json").write_text('{"n": 3}\n')
    assert cache.verdict(repo, UNIT, "k1", repo, now=NOW) == "miss"


def test_failed_then_passed_on_the_same_manifest_is_flaky_and_never_served(repo):
    cache.put(repo, manifest(repo, outcome="failed"), now=NOW)
    assert cache.put(repo, manifest(repo), now=NOW + 60) == "flaky"
    assert results(repo) == []
    assert cache.verdict(repo, UNIT, "k1", repo, now=NOW + 120) == "never"


def test_a_flake_older_than_14_days_no_longer_blocks_the_unit(repo):
    cache.put(repo, manifest(repo, outcome="failed"), now=NOW)
    cache.put(repo, manifest(repo), now=NOW + 60)
    later = NOW + 15 * DAY
    assert cache.put(repo, manifest(repo), now=later) == "stored"
    assert cache.verdict(repo, UNIT, "k1", repo, now=later) == "hit"


# ---- kill switch ----

def test_cache_off_makes_every_unit_a_miss_until_on(repo, lg_home):
    cache.put(repo, manifest(repo), now=NOW)
    cache.off("by hand")
    assert (lg_home / "tests" / "cache.off").exists()
    assert cache.off_reason() == "by hand"
    assert cache.verdict(repo, UNIT, "k1", repo, now=NOW) == "miss"
    cache.on()
    assert cache.verdict(repo, UNIT, "k1", repo, now=NOW) == "hit"


# ---- verify and lies ----

def test_a_failing_unit_with_a_cached_pass_is_a_lie_that_turns_the_cache_off(repo, lg_home):
    cache.put(repo, manifest(repo), now=NOW)
    out = cache.verify(repo, {UNIT: "failed"}, sha="abc123")
    assert out["lies"] == [UNIT]
    assert "abc123" in cache.off_reason() and UNIT in cache.off_reason()
    assert [e["units"] for e in events(lg_home, "lie")] == [[UNIT]]
    assert cache.stats(repo)["lies"] == 1


def test_a_failing_unit_with_no_cached_pass_is_not_a_lie(repo):
    out = cache.verify(repo, {UNIT: "failed"}, sha="abc123")
    assert out["lies"] == [] and cache.off_reason() is None


def test_a_passing_unit_with_a_cached_pass_counts_one_verified_hit_per_sha(repo):
    cache.put(repo, manifest(repo), now=NOW)
    cache.verify(repo, {UNIT: "passed"}, sha="s1")
    cache.verify(repo, {UNIT: "passed"}, sha="s1")
    cache.verify(repo, {UNIT: "passed"}, sha="s2")
    assert cache.stats(repo)["verified_hits"] == 2


def test_a_chunk_unit_answers_for_its_file(repo):
    cache.put(repo, manifest(repo, unit=UNIT + "#2"), now=NOW)
    assert cache.verify(repo, {UNIT: "failed"}, sha="s1")["lies"] == [UNIT + "#2"]


# ---- the land gate ----

def test_land_reads_the_cache_only_after_500_verified_hits():
    assert cache.LAND_AFTER == 500


def test_land_reads_opens_at_the_threshold_with_no_lies(repo):
    cache.put(repo, manifest(repo), now=NOW)
    cache.verify(repo, {UNIT: "passed"}, sha="s1")
    assert cache.land_reads(repo, after=2) is False
    cache.verify(repo, {UNIT: "passed"}, sha="s2")
    assert cache.land_reads(repo, after=2) is True


def test_one_lie_keeps_land_off_the_cache_whatever_the_hits(repo):
    cache.put(repo, manifest(repo), now=NOW)
    cache.verify(repo, {UNIT: "passed"}, sha="s1")
    cache.verify(repo, {UNIT: "failed"}, sha="s2")
    cache.on()
    assert cache.land_reads(repo, after=1) is False


def test_the_land_threshold_comes_from_loadgate_config(repo, lg_home):
    (lg_home / "config.json").write_text(json.dumps({"cache_land_after": 1}))
    cache.put(repo, manifest(repo), now=NOW)
    cache.verify(repo, {UNIT: "passed"}, sha="s1")
    assert cache.land_reads(repo) is True


# ---- junit, stats, purge ----

JUNIT = """<?xml version="1.0"?>
<testsuites><testsuite name="pytest">
 <testcase classname="tests.test_a" name="test_one" file="tests/test_a.py"/>
 <testcase classname="tests.test_b" name="test_two"><failure message="boom"/></testcase>
 <testcase classname="tests.test_b" name="test_three"/>
 <testcase classname="tests.test_c" name="test_four"><error message="setup"/></testcase>
</testsuite></testsuites>"""


def test_parse_junit_maps_each_file_to_failed_when_any_case_failed_or_errored(tmp_path):
    path = tmp_path / "junit.xml"
    path.write_text(JUNIT)
    assert cache.parse_junit(path) == {"tests/test_a.py": "passed", "tests/test_b.py": "failed",
                                       "tests/test_c.py": "failed"}


def test_stats_counts_hits_misses_and_results_and_purge_empties_the_repo(repo):
    cache.put(repo, manifest(repo), now=NOW)
    cache.count(repo, hits=3, misses=2)
    s = cache.stats(repo)
    assert (s["hits"], s["misses"], s["results"], s["off"]) == (3, 2, 1, None)
    cache.purge(repo)
    assert cache.stats(repo)["results"] == 0
