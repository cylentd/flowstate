"""Tests for testsched.plugin: each runs a fixture unit in a fresh `python -m pytest -p testsched.plugin`
process and checks the manifest it writes (SPEC 9). Run: python -m pytest testsched/tests/test_plugin.py"""
import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)
from testsched import keys  # noqa: E402

PROJ = os.path.join(HERE, "fixtures", "plugin", "proj")


@pytest.fixture
def proj(tmp_path):
    dst = tmp_path / "proj"
    shutil.copytree(PROJ, dst, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    return dst


@pytest.fixture
def child_env(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "TS_FIXTURE"))}
    env.update(PYTHONPATH=CODE, LOADGATE_HOME=str(tmp_path / "lg"), PYTHONDONTWRITEBYTECODE="1")
    return env


def run_unit(proj, fx, env, code=0, extra=()):
    out = proj.parent / f"{fx}.manifest.json"
    cmd = [sys.executable, "-m", "pytest", "-p", "testsched.plugin", "-p", "no:cacheprovider", "-q",
           f"{fx}.py", "--testsched-manifest", str(out), *extra]
    done = subprocess.run(cmd, cwd=proj, env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == code, done.stdout + done.stderr
    return json.loads(out.read_text())


def files_of(m):
    return m["inputs"]["files"]


# ---- (1) data files ----

def test_editing_a_read_data_file_breaks_the_match_and_an_unrelated_edit_does_not(proj, child_env):
    m = run_unit(proj, "fx_reads_file", child_env)
    assert keys.cacheable(m) is True
    assert {"fx_reads_file.py", "conftest.py", "pytest.ini", "data/read.json"} <= set(files_of(m))
    (proj / "data" / "unrelated.txt").write_text("edited")
    assert keys.matches(m, proj, environ=child_env) is True
    (proj / "data" / "read.json").write_text('{"n": 2}\n')
    assert keys.matches(m, proj, environ=child_env) is False


def test_editing_the_test_file_itself_breaks_the_match(proj, child_env):
    m = run_unit(proj, "fx_reads_file", child_env)
    (proj / "fx_reads_file.py").write_text((proj / "fx_reads_file.py").read_text() + "\n# edit\n")
    assert keys.matches(m, proj, environ=child_env) is False


# ---- (2) module-level cache at import ----

def test_a_file_read_only_through_an_import_time_cache_is_recorded(proj, child_env):
    m = run_unit(proj, "fx_module_cache", child_env)
    assert {"helper.py", "data/cached.json"} <= set(files_of(m))
    (proj / "data" / "cached.json").write_text("[1, 2, 3, 4]\n")
    assert keys.matches(m, proj, environ=child_env) is False


# ---- (3) a path opened while missing ----

def test_creating_a_file_at_a_path_opened_while_missing_breaks_the_match(proj, child_env):
    m = run_unit(proj, "fx_missing", child_env)
    assert files_of(m)["data/later.json"] == "absent"
    assert keys.matches(m, proj, environ=child_env) is True
    (proj / "data" / "later.json").write_text("{}")
    assert keys.matches(m, proj, environ=child_env) is False


# ---- (4) a globbed dir ----

def test_adding_a_file_to_a_globbed_dir_breaks_the_match(proj, child_env):
    m = run_unit(proj, "fx_glob", child_env)
    assert "data/items" in m["inputs"]["dirs"]
    (proj / "other" / "new.txt").write_text("not listed")
    assert keys.matches(m, proj, environ=child_env) is True
    (proj / "data" / "items" / "c.json").write_text("{}")
    assert keys.matches(m, proj, environ=child_env) is False


# ---- (5) env vars ----

def test_changing_a_read_env_var_breaks_the_match_and_an_unread_one_does_not(proj, child_env):
    child_env["TS_FIXTURE_MODE"] = "fast"
    m = run_unit(proj, "fx_env", child_env)
    assert m["inputs"]["env"]["TS_FIXTURE_MODE"] == "fast"
    assert keys.matches(m, proj, environ={**child_env, "TS_FIXTURE_UNREAD": "1"}) is True
    assert keys.matches(m, proj, environ={**child_env, "TS_FIXTURE_MODE": "plain"}) is False


# ---- (6) never cached ----

@pytest.mark.parametrize("fx, flags", [
    ("fx_subprocess", ["subprocess"]),
    ("fx_socket", ["socket"]),
    ("fx_clock", ["clock"]),
    ("fx_ctypes", ["opaque"]),
    ("fx_clean", []),
])
def test_each_never_cache_source_sets_exactly_its_flag(proj, child_env, fx, flags):
    m = run_unit(proj, fx, child_env)
    assert m["outcome"] == "passed"
    assert m["flags"] == flags
    assert keys.cacheable(m) is (flags == [])


def test_a_file_the_test_writes_under_tmp_path_is_not_an_input(proj, child_env):
    m = run_unit(proj, "fx_clean", child_env)
    assert [p for p in files_of(m) if "scratch.txt" in p] == []
    assert [p for p in m["inputs"]["dirs"] if "pytest-of" in p] == []


def test_a_failing_unit_writes_a_failed_manifest_that_is_not_cacheable(proj, child_env):
    (proj / "fx_fails.py").write_text("def test_fails():\n    assert 1 == 2\n")
    m = run_unit(proj, "fx_fails", child_env, code=1)
    assert m["outcome"] == "failed"
    assert keys.cacheable(m) is False


@pytest.mark.parametrize("marker", ["browser", "e2e", "network", "live", "flaky", "no_cache"])
def test_a_never_cache_marker_sets_marked(proj, child_env, marker):
    (proj / "fx_marked.py").write_text(f"import pytest\n\n\n@pytest.mark.{marker}\ndef test_m():\n    pass\n")
    m = run_unit(proj, "fx_marked", child_env)
    assert m["flags"] == ["marked"]


def test_a_never_cache_glob_in_the_repo_config_sets_marked(proj, child_env):
    (proj / ".testsched.json").write_text(json.dumps({"never_cache": ["fx_clean*"]}))
    m = run_unit(proj, "fx_clean", child_env)
    assert m["flags"] == ["marked"]


def test_a_declared_glob_lifts_subprocess_and_keys_on_the_declared_tree(proj, child_env):
    (proj / ".testsched.json").write_text(json.dumps({"declared": {"fx_subprocess.py": ["other"]}}))
    m = run_unit(proj, "fx_subprocess", child_env)
    assert m["flags"] == []
    assert list(m["inputs"]["trees"]) == ["other"]
    assert keys.matches(m, proj, environ=child_env) is True
    (proj / "other" / "note.txt").write_text("the child reads this")
    assert keys.matches(m, proj, environ=child_env) is False


def test_a_unit_run_under_xdist_records_a_missing_event_and_is_never_cacheable(proj, child_env):
    m = run_unit(proj, "fx_reads_file", child_env, extra=["-n", "2"])
    assert "xdist" in m["missing_events"]
    assert keys.cacheable(m) is False


# ---- (7) the key ----

def test_the_manifest_key_is_todays_pacific_date_and_this_interpreter(proj, child_env):
    before = keys.pacific_date()
    m = run_unit(proj, "fx_reads_file", child_env)
    assert m["date"] in {before, keys.pacific_date()}
    assert m["interp"] == keys.interpreter_fingerprint()
    assert m["unit"] == "fx_reads_file.py"
    assert m["missing_events"] == []
    same = keys.unit_key(unit=m["unit"], args=m["args"], environ=child_env, repo_env=[], config=m["config"],
                         date=m["date"], interp=m["interp"])
    assert m["key"] == same
    assert keys.unit_key(unit=m["unit"], args=m["args"], environ=child_env, repo_env=[], config=m["config"],
                         date="2099-01-01", interp=m["interp"]) != m["key"]
    assert keys.unit_key(unit=m["unit"], args=m["args"], environ=child_env, repo_env=[], config=m["config"],
                         date=m["date"], interp="another-python") != m["key"]
