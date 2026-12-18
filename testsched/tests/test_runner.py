"""Tests for testsched.runner: real pytest units in a scratch git repo, a fake machine for loadgate (SPEC 4, 9, 13).
Run: python -m pytest testsched/tests/test_runner.py"""
import datetime
import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from loadgate import ledger, state  # noqa: E402
from testsched import cache, runner  # noqa: E402

TODAY = datetime.date(2026, 10, 7)
CAP = {"cores": 14, "threads": 20, "ram_gb": 32.0, "commit_gb": 48.0, "gpu": None}
CACHEABLE = ["test_a.py", "test_b.py"]

FILES = {
    "pytest.ini": "[pytest]\n",
    "data/a.json": '{"n": 1}\n',
    "test_a.py": "import json\n\n\ndef test_reads_data():\n"
                 "    with open('data/a.json') as fh:\n        assert json.load(fh) == {'n': 1}\n",
    "test_b.py": "def test_adds():\n    assert 1 + 1 == 2\n",
    "test_fail.py": "def test_fails():\n    assert 1 + 1 == 3\n",
    "test_clock.py": "import datetime\n\n\ndef test_reads_the_clock():\n"
                     "    assert datetime.datetime.now().year >= 2026\n",
}


class Fake:
    """loadgate's live readers: no load, `ram_free` GB of free RAM."""

    def __init__(self, ram_free=30.0):
        self.ram_free = ram_free

    def procs(self):
        return []

    def cpu_busy(self, window):
        return 0.0

    def memory(self):
        return {"ram_free_gb": self.ram_free, "commit_free_gb": 40.0}

    def gpu(self):
        return None

    def comfy(self):
        return False

    def sessions(self):
        return {}

    def sleep(self, s):
        pass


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
    """A clone of a bare origin holding the fixture project."""
    git("init", "--bare", "-q", str(tmp_path / "origin.git"))
    git("clone", "-q", str(tmp_path / "origin.git"), str(tmp_path / "work"))
    work = tmp_path / "work"
    for rel, text in FILES.items():
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        (work / rel).write_text(text)
    return work


@pytest.fixture
def environ(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env.update(LOADGATE_HOME=str(tmp_path / "lg"), PYTHONDONTWRITEBYTECODE="1")
    return env


def go(repo, environ, units, kind="dev", ram_free=30.0):
    return runner.run(repo, units, kind=kind, environ=environ, out=lambda line: None,
                      lg={"cap": CAP, "readers": Fake(ram_free), "today": TODAY})


def events(home, kind):
    path = home / "events.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    return [r for r in rows if r["kind"] == kind]


# ---- dev reads and writes ----

def test_a_second_identical_dev_run_executes_no_cacheable_unit(repo, environ):
    first = go(repo, environ, CACHEABLE)
    assert (sorted(first["ran"]), first["exit"]) == (CACHEABLE, 0)
    second = go(repo, environ, CACHEABLE)
    assert (second["ran"], sorted(second["hits"]), second["exit"]) == ([], CACHEABLE, 0)


def test_editing_a_data_file_reruns_only_the_unit_that_read_it(repo, environ):
    go(repo, environ, CACHEABLE)
    (repo / "data" / "a.json").write_text('{"n": 1}\n\n')
    again = go(repo, environ, CACHEABLE)
    assert (again["ran"], again["hits"]) == (["test_a.py"], ["test_b.py"])


# ---- land writes only until the gate opens ----

def test_a_land_run_executes_every_unit_while_the_gate_is_closed(repo, environ):
    go(repo, environ, CACHEABLE)
    land = go(repo, environ, CACHEABLE, kind="land")
    assert (sorted(land["ran"]), land["hits"]) == (CACHEABLE, [])


def test_a_land_run_reads_the_cache_once_the_gate_is_open(repo, environ, lg_home):
    (lg_home / "config.json").write_text(json.dumps({"cache_land_after": 2}))
    go(repo, environ, CACHEABLE)
    cache.verify(repo, {u: "passed" for u in CACHEABLE}, sha="s1")
    land = go(repo, environ, CACHEABLE, kind="land")
    assert (land["ran"], sorted(land["hits"])) == ([], CACHEABLE)


def test_a_land_run_writes_results_a_dev_run_then_hits(repo, environ):
    go(repo, environ, CACHEABLE, kind="land")
    dev = go(repo, environ, CACHEABLE)
    assert (dev["ran"], sorted(dev["hits"])) == ([], CACHEABLE)


def test_postland_never_reads_the_cache(repo, environ):
    go(repo, environ, CACHEABLE)
    post = go(repo, environ, CACHEABLE, kind="postland")
    assert (sorted(post["ran"]), post["hits"], post["exit"]) == (CACHEABLE, [], 0)


# ---- failures, never-cached, flaky ----

def test_a_failing_unit_writes_no_result_and_runs_again(repo, environ):
    first = go(repo, environ, ["test_fail.py"])
    assert (first["failed"], first["exit"]) == (["test_fail.py"], 1)
    assert list(cache.repo_dir(repo).glob("*/results/*.json")) == []
    assert go(repo, environ, ["test_fail.py"])["ran"] == ["test_fail.py"]


def test_a_clock_reading_unit_is_never_served_and_runs_with_the_never_cached_batch(repo, environ):
    go(repo, environ, ["test_clock.py"])
    hits, misses, never = runner.plan(repo, ["test_clock.py"], environ=environ)
    assert (hits, misses, never) == ([], [], ["test_clock.py"])
    again = go(repo, environ, ["test_clock.py"])
    assert (again["hits"], again["never"], again["ran"], again["exit"]) == ([], ["test_clock.py"], ["test_clock.py"], 0)


def test_a_flaky_unit_is_never_served(repo, environ):
    m = runner.run_unit(repo, runner.as_unit("test_b.py"), [], environ)
    cache.put(repo, {**m, "outcome": "failed"})
    go(repo, environ, ["test_b.py"])
    assert runner.plan(repo, ["test_b.py"], environ=environ) == ([], [], ["test_b.py"])


# ---- verify: a planted lie ----

def test_a_planted_pass_for_a_failing_unit_is_caught_by_verify_and_turns_the_cache_off(repo, environ, lg_home):
    go(repo, environ, CACHEABLE)
    m = runner.run_unit(repo, runner.as_unit("test_fail.py"), [], environ)
    assert m["outcome"] == "failed"
    cache.put(repo, {**m, "outcome": "passed"})
    units = [*CACHEABLE, "test_fail.py"]
    assert "test_fail.py" in runner.plan(repo, units, environ=environ)[0]
    out = cache.verify(repo, {"test_fail.py": "failed", "test_a.py": "passed", "test_b.py": "passed"}, sha="abc")
    assert out["lies"] == ["test_fail.py"]
    assert (lg_home / "tests" / "cache.off").exists() and len(events(lg_home, "lie")) == 1
    hits, misses, never = runner.plan(repo, units, environ=environ)
    assert (hits, sorted(misses), never) == ([], sorted(units), [])


# ---- xdist: an own-process unit runs in one process, so its manifest holds every read ----

PLUGIN_PROJ = os.path.join(HERE, "fixtures", "plugin", "proj")


@pytest.mark.parametrize("ini, args", [("[pytest]\n", ["-n", "2"]),
                                       ("[pytest]\naddopts = -n 2\n", [])])
def test_an_own_process_unit_under_n_2_runs_without_xdist_and_records_every_read(tmp_path, environ, ini, args):
    proj = tmp_path / "proj"
    shutil.copytree(PLUGIN_PROJ, proj, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    (proj / "pytest.ini").write_text(ini)

    m = runner.run_unit(proj, "fx_reads_file.py", args, environ)

    assert {"fx_reads_file.py", "data/read.json"} <= set(m["inputs"]["files"])
    assert (m["outcome"], m["flags"], m["missing_events"]) == ("passed", [], [])


# ---- claims through loadgate floor mode ----

@pytest.mark.parametrize("kind", ["dev", "land"])
def test_a_run_claims_its_class_in_floor_mode_with_ram_per_worker(repo, environ, lg_home, kind):
    # 10 GB free - 8 GB reserve (25% of 32) = 2 GB: three workers at 0.6 GB each.
    out = go(repo, environ, CACHEABLE, kind=kind, ram_free=10.0)
    claim = events(lg_home, "claim")[-1]
    assert (claim["cls"], claim["cpu"], claim["ram_gb"], out["workers"]) == (kind, 3, 1.8, 3)
    assert ledger.claims() == []


def test_a_run_short_on_ram_still_gets_one_worker(repo, environ, lg_home):
    out = go(repo, environ, ["test_b.py"], ram_free=8.0)
    assert out["workers"] == 1 and events(lg_home, "claim")[-1]["cpu"] == 1


def test_loadgate_off_runs_every_unit_plainly_and_caches_nothing(repo, environ, monkeypatch):
    monkeypatch.setenv("LOADGATE", "off")
    environ["LOADGATE"] = "off"
    go(repo, environ, CACHEABLE)
    again = go(repo, environ, CACHEABLE)
    assert (sorted(again["ran"]), again["hits"]) == (CACHEABLE, [])


def test_dry_run_plans_and_executes_nothing(repo, environ, lg_home):
    lines = []
    out = runner.run(repo, CACHEABLE, environ=environ, dry_run=True, out=lines.append,
                     lg={"cap": CAP, "readers": Fake(), "today": TODAY})
    assert (out["ran"], sorted(out["misses"])) == ([], CACHEABLE)
    assert len(lines) == 2 and events(lg_home, "claim") == []
