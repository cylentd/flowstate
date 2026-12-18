"""Tests for testsched.keys: hashes, the unit key, re-hash and match (SPEC 9).
Run: python -m pytest testsched/tests/test_keys.py"""
import datetime
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from testsched import keys  # noqa: E402

UTC = datetime.timezone.utc


# ---- hashes ----

def test_blob_hash_is_gits_hash_of_the_content(tmp_path):
    f = tmp_path / "hello.txt"
    f.write_bytes(b"hello\n")
    assert keys.blob_hash(f) == "ce013625030ba8dba906f756967f9e9ca394464a"   # git hash-object of "hello\n"


def test_a_missing_path_hashes_as_absent(tmp_path):
    assert keys.blob_hash(tmp_path / "nope.json") == "absent"
    assert keys.dir_hash(tmp_path / "nodir") == "absent"


def test_dir_hash_changes_with_a_new_name_but_not_a_content_edit(tmp_path):
    (tmp_path / "a.json").write_text("1")
    before = keys.dir_hash(tmp_path)
    (tmp_path / "a.json").write_text("2")
    assert keys.dir_hash(tmp_path) == before
    (tmp_path / "b.json").write_text("1")
    assert keys.dir_hash(tmp_path) != before


def test_an_import_dir_hash_ignores_names_python_cannot_import(tmp_path):
    (tmp_path / "mod.py").write_text("")
    before = keys.dir_hash(tmp_path, importable=True)
    (tmp_path / "notes.txt").write_text("x")
    assert keys.dir_hash(tmp_path, importable=True) == before
    (tmp_path / "other.py").write_text("")
    assert keys.dir_hash(tmp_path, importable=True) != before


# ---- Pacific date ----

@pytest.mark.parametrize("utc, pacific", [
    (datetime.datetime(2026, 10, 8, 6, 59, tzinfo=UTC), "2026-10-07"),    # PDT, UTC-7: 23:59
    (datetime.datetime(2026, 10, 8, 7, 0, tzinfo=UTC), "2026-10-08"),     # PDT: midnight
    (datetime.datetime(2026, 1, 15, 7, 59, tzinfo=UTC), "2026-01-14"),    # PST, UTC-8: 23:59
    (datetime.datetime(2026, 1, 15, 8, 0, tzinfo=UTC), "2026-01-15"),     # PST: midnight
    (datetime.datetime(2026, 3, 8, 9, 59, tzinfo=UTC), "2026-03-08"),     # 01:59 PST, DST starts at 2:00
    (datetime.datetime(2026, 11, 1, 7, 30, tzinfo=UTC), "2026-11-01"),    # 00:30 PDT, DST ends at 2:00
])
def test_pacific_date_follows_us_daylight_time(utc, pacific):
    assert keys.pacific_date(utc) == pacific


# ---- the unit key ----

BASE = dict(unit="tests/test_a.py", args=["tests/test_a.py", "-m", "not slow"], environ={"TZ": "UTC"},
            repo_env=["TW_RUN_KIND"], config="cfg1", date="2026-10-07", interp="py1")


def test_the_same_inputs_give_the_same_key():
    assert keys.unit_key(**BASE) == keys.unit_key(**dict(BASE))


@pytest.mark.parametrize("change", [
    {"date": "2026-10-08"},
    {"interp": "py2"},
    {"unit": "tests/test_b.py"},
    {"args": ["tests/test_a.py", "-m", "slow"]},
    {"config": "cfg2"},
    {"environ": {"TZ": "UTC", "PYTHONHASHSEED": "0"}},
    {"environ": {"TZ": "UTC", "TW_RUN_KIND": "land"}},
])
def test_a_new_date_interpreter_selection_config_or_fixed_env_changes_the_key(change):
    assert keys.unit_key(**{**BASE, **change}) != keys.unit_key(**BASE)


def test_an_env_var_outside_the_fixed_list_does_not_change_the_key():
    other = {**BASE, "environ": {"TZ": "UTC", "SOME_UNREAD": "1"}}
    assert keys.unit_key(**other) == keys.unit_key(**BASE)


def test_the_key_defaults_to_todays_pacific_date_and_this_interpreter():
    base = {k: v for k, v in BASE.items() if k not in ("date", "interp")}
    now = keys.unit_key(**base)
    assert now == keys.unit_key(**base, date=keys.pacific_date(), interp=keys.interpreter_fingerprint())


def test_interpreter_fingerprint_names_this_python_and_is_stable():
    fp = keys.interpreter_fingerprint()
    assert fp == keys.interpreter_fingerprint()
    assert len(fp) == 40


# ---- re-hash and match ----

def manifest_for(root, **inputs):
    base = {"files": {}, "dirs": {}, "pydirs": {}, "env": {}}
    base.update(inputs)
    return {"version": 1, "outcome": "passed", "flags": [], "missing_events": [], "inputs": base}


def test_a_manifest_matches_until_a_listed_file_changes(tmp_path):
    (tmp_path / "data.json").write_text("1")
    m = manifest_for(tmp_path, files={"data.json": keys.blob_hash(tmp_path / "data.json")})
    assert keys.matches(m, tmp_path, environ={}) is True
    (tmp_path / "data.json").write_text("2")
    assert keys.matches(m, tmp_path, environ={}) is False


def test_an_absent_input_breaks_the_match_once_created(tmp_path):
    m = manifest_for(tmp_path, files={"later.json": "absent"})
    assert keys.matches(m, tmp_path, environ={}) is True
    (tmp_path / "later.json").write_text("{}")
    assert keys.matches(m, tmp_path, environ={}) is False


def test_relative_inputs_resolve_against_the_root_given(tmp_path):
    for wt in ("wt1", "wt2"):
        (tmp_path / wt).mkdir()
        (tmp_path / wt / "d.txt").write_text("same")
    m = manifest_for(tmp_path, files={"d.txt": keys.blob_hash(tmp_path / "wt1" / "d.txt")})
    assert keys.matches(m, tmp_path / "wt2", environ={}) is True


def test_a_changed_read_env_var_breaks_the_match():
    m = manifest_for(None, env={"MODE": "fast", "GONE": None})
    assert keys.matches(m, ".", environ={"MODE": "fast"}) is True
    assert keys.matches(m, ".", environ={"MODE": "slow"}) is False
    assert keys.matches(m, ".", environ={"MODE": "fast", "GONE": "1"}) is False


def test_a_listed_dir_breaks_the_match_on_a_new_entry(tmp_path):
    (tmp_path / "items").mkdir()
    m = manifest_for(tmp_path, dirs={"items": keys.dir_hash(tmp_path / "items")})
    assert keys.matches(m, tmp_path, environ={}) is True
    (tmp_path / "items" / "c.json").write_text("{}")
    assert keys.matches(m, tmp_path, environ={}) is False


@pytest.mark.parametrize("manifest, ok", [
    ({"outcome": "passed", "flags": [], "missing_events": []}, True),
    ({"outcome": "failed", "flags": [], "missing_events": []}, False),
    ({"outcome": "passed", "flags": ["clock"], "missing_events": []}, False),
    ({"outcome": "passed", "flags": [], "missing_events": ["sqlite3.connect"]}, False),
    ({"outcome": "passed"}, False),
])
def test_only_a_clean_pass_with_every_audit_event_present_is_cacheable(manifest, ok):
    assert keys.cacheable(manifest) is ok
