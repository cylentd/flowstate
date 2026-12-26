"""run_suites runs suites side by side, keeps output in suite order, and takes its workers from the budget.
Run: python -m pytest scripts/test_run_suites_parallel.py"""
import json
import pathlib
import subprocess
import sys
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import run_suites  # noqa: E402
import timelog  # noqa: E402

PY = sys.executable
PASS = [PY, "-c", "pass"]
FAIL = [PY, "-c", "import sys; sys.stdout.write('boom'); sys.exit(1)"]


def waits_for_the_other(mine, other):
    """Passes only when `other` appears while this one runs, which needs both running at once."""
    code = ("import pathlib, sys, time\n"
            f"pathlib.Path({str(mine)!r}).touch()\n"
            "end = time.time() + 20\n"
            f"while not pathlib.Path({str(other)!r}).exists():\n"
            "    time.sleep(0.01)\n"
            "    if time.time() > end:\n"
            "        sys.exit(1)\n")
    return [PY, "-c", code]


class FakeClaim:
    released = False

    def release(self):
        self.released = True


def granting(monkeypatch, claim, workers):
    """`claim_workers` answers (claim, workers); returns the list of its calls."""
    calls = []
    monkeypatch.setattr(run_suites.runner, "claim_workers",
                        lambda kind, label, **sizes: calls.append((kind, sizes)) or (claim, workers))
    return calls


def test_these_tests_never_claim_on_the_real_ledger():
    assert run_suites.runner.state.enabled() is False


def test_two_suites_run_at_once(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"

    failed = run_suites.run_all([("a", waits_for_the_other(a, b)), ("b", waits_for_the_other(b, a))], workers=2)

    assert failed == []


@pytest.fixture
def batch_events(monkeypatch):
    events = []
    run_batch = run_suites.run_batch

    def record(batch, timing):
        names = tuple(name for name, _ in batch)
        events.append(("start", names))
        try:
            return run_batch(batch, timing)
        finally:
            events.append(("end", names))

    monkeypatch.setattr(run_suites, "run_batch", record)
    return events


def test_land_subprocess_suites_run_alone_after_parallel_batches(batch_events, tmp_path):
    isolated = [f"scripts/test_{name}.py" for name in ("git_land", "land", "land_safety")]
    if sys.platform == "win32":
        isolated.extend(f"scripts/test_{name}.py" for name in ("devserver", "install_jobs", "install_removal"))
    a, b = tmp_path / "a", tmp_path / "b"
    commands = [(name, PASS) for name in isolated]
    dispatch = "scripts/test_dispatch_install.py"
    commands += [(dispatch, waits_for_the_other(a, b)), ("b", waits_for_the_other(b, a))]

    assert run_suites.run_land_batches(commands, workers=2) == []
    parallel = [(phase, (name,)) for phase in ("start", "end") for name in (dispatch, "b")]
    assert sorted(batch_events[:len(parallel)]) == sorted(parallel)
    assert batch_events[len(parallel):] == [(phase, (name,)) for name in isolated for phase in ("start", "end")]


def test_every_failure_is_reported_in_suite_order(capsys):
    failed = run_suites.run_all([("x", FAIL), ("y", PASS), ("z", FAIL)], workers=2)

    assert failed == ["x", "z"]
    assert capsys.readouterr().out.splitlines() == ["FAIL x", "boom", "ok   y", "FAIL z", "boom"]


@pytest.mark.parametrize("claim, workers", [(FakeClaim(), 2), (None, 1)], ids=["granted", "budget-off"])
def test_the_run_uses_the_workers_it_was_granted(monkeypatch, claim, workers):
    seen = []
    granting(monkeypatch, claim, workers)
    monkeypatch.setattr(run_suites, "suites", lambda: [])
    monkeypatch.setattr(run_suites, "run_all", lambda commands, used: seen.append(used) or [])

    assert run_suites.main() == 0

    assert seen == [workers]


def test_the_claim_is_a_land_claim_for_the_cap_at_the_measured_ram(monkeypatch):
    calls = granting(monkeypatch, None, 1)
    monkeypatch.setattr(run_suites, "suites", lambda: [])

    run_suites.main()

    assert calls == [("land", {"cpu": run_suites.MAX_WORKERS, "ram_per_worker": run_suites.RAM_PER_WORKER})]


def test_the_run_prints_its_suite_and_worker_counts(monkeypatch, capsys):
    monkeypatch.setattr(run_suites, "suites", lambda: [("a", PASS), ("b", PASS), ("c", PASS)])
    granting(monkeypatch, None, 2)

    run_suites.main()

    assert capsys.readouterr().out.splitlines()[0] == "3 suites on 2 workers"


COMMANDS = [("scripts/test_run_suites.py", PASS), ("scripts/test_impact.py", PASS), ("shared/hooks/test_x.py", PASS)]


def diff_is(monkeypatch, paths):
    """A normal land whose diff is `paths`, against the real map."""
    monkeypatch.setattr(run_suites.impact, "changed", lambda base: paths)
    monkeypatch.setattr(run_suites.impact, "base_map", lambda base: run_suites.impact.load())
    monkeypatch.delenv(run_suites.FULL_ENV, raising=False)


def recording(monkeypatch):
    """COMMANDS are on disk. Returns the list of names `run_all` was handed."""
    seen = []
    monkeypatch.setattr(run_suites, "suites", lambda: COMMANDS)
    monkeypatch.setattr(run_suites, "run_all", lambda commands, used: seen.extend(n for n, _ in commands) or [])
    granting(monkeypatch, None, 1)
    return seen


def test_a_land_runs_only_the_suites_its_diff_selects(monkeypatch):
    diff_is(monkeypatch, ["claude/agents/reviewer.md"])
    seen = recording(monkeypatch)

    run_suites.main(["--base", "origin/main"])

    assert seen == ["scripts/test_run_suites.py", "scripts/test_impact.py"]


def test_an_unmapped_path_runs_every_suite(monkeypatch):
    diff_is(monkeypatch, ["brand-new/file.txt"])

    assert run_suites.narrow(COMMANDS, "origin/main") == COMMANDS


def test_the_selection_follows_the_base_map_not_the_branchs(monkeypatch):
    diff_is(monkeypatch, ["brand-new"])
    monkeypatch.setattr(run_suites.impact, "base_map", lambda base: {
        "core": [], "everything": [], "areas": {"new": {"paths": ["brand-new"], "suites": ["scripts/test_impact.py"]}}})

    assert run_suites.narrow(COMMANDS, "origin/main") == [("scripts/test_impact.py", PASS)]


def test_a_selection_matching_no_suite_on_disk_runs_every_suite(monkeypatch):
    diff_is(monkeypatch, ["claude/agents/reviewer.md"])
    on_disk = [("shared/hooks/test_x.py", PASS)]

    assert run_suites.narrow(on_disk, "origin/main") == on_disk


def test_no_base_runs_every_suite(monkeypatch):
    diff_is(monkeypatch, ["claude/agents/reviewer.md"])

    assert run_suites.narrow(COMMANDS, None) == COMMANDS


def test_a_full_land_ignores_the_selection(monkeypatch):
    diff_is(monkeypatch, ["claude/agents/reviewer.md"])
    monkeypatch.setenv(run_suites.FULL_ENV, "1")

    assert run_suites.narrow(COMMANDS, "origin/main") == COMMANDS


def test_the_run_prints_what_it_selected_and_why(monkeypatch, capsys):
    diff_is(monkeypatch, ["claude/agents/reviewer.md"])

    run_suites.narrow(COMMANDS, "origin/main")

    assert capsys.readouterr().out.splitlines() == ["selected 2 of 3 suites", "  claude/agents/reviewer.md: agents"]


def test_an_unmapped_path_prints_why_it_ran_everything(monkeypatch, capsys):
    diff_is(monkeypatch, ["brand-new/file.txt"])

    run_suites.narrow(COMMANDS, "origin/main")

    assert capsys.readouterr().out.splitlines() == ["selected 3 of 3 suites", "  no area owns brand-new/file.txt"]


def test_full_adds_the_testsched_suite(monkeypatch):
    seen = recording(monkeypatch)

    run_suites.main(["--full"])

    assert seen[-1] == run_suites.impact.TESTSCHED


def test_the_claim_is_released_after_a_run(monkeypatch):
    claim = FakeClaim()
    monkeypatch.setattr(run_suites, "suites", lambda: [])
    granting(monkeypatch, claim, 2)

    run_suites.main()

    assert claim.released is True


def test_the_claim_is_released_when_a_suite_run_blows_up(monkeypatch):
    claim = FakeClaim()
    monkeypatch.setattr(run_suites, "suites", lambda: 1 / 0)
    granting(monkeypatch, claim, 2)

    with pytest.raises(ZeroDivisionError):
        run_suites.main()

    assert claim.released is True


@pytest.fixture
def timed_land(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(run_suites.ROOT / "shared/skills/testing/scripts"))
    import land_run

    log = tmp_path / "lands.jsonl"
    monkeypatch.setenv("AGENT_TIMELOG", str(log))
    state = land_run.begin(run_suites.ROOT)
    monkeypatch.setenv("AGENT_LAND_RUN", str(state))
    yield land_run, state, log
    land_run.finish(state, land_run.OK)


def test_ac1_land_records_rounded_wall_seconds_for_passed_and_failed_suites(timed_land, monkeypatch):
    timer, state, log = timed_land
    monkeypatch.setattr("time.perf_counter", Mock(side_effect=[1.0, 3.456, 10.0, 13.274]))

    assert run_suites.run_all([("good", PASS), ("bad", FAIL)]) == ["bad"]
    timer.append(state, {"repo": "agent-config"}, timer.LANDED, timer.read_state(state)["started"])

    assert json.loads(log.read_bytes()).get("suites") == {"good": {"wall_s": 2.456}, "bad": {"wall_s": 3.274}}


def test_ac2_land_records_at_most_ten_pytest_durations(timed_land, monkeypatch):
    timer, state, log = timed_land
    pytest_argv = [PY, "-m", "pytest", "test_example.py"]
    output = "\n".join(f"{n}.00s call test_example.py::test_{n}" for n in range(1, 12))
    child = Mock(return_value=subprocess.CompletedProcess(pytest_argv, 0, output, ""))
    monkeypatch.setattr(run_suites, "subprocess", Mock(wraps=subprocess, run=child))

    run_suites.run_all([("test_example.py", pytest_argv)])
    timer.append(state, {"repo": "agent-config"}, timer.LANDED, timer.read_state(state)["started"])

    assert "--durations=10" in child.call_args.args[0]
    assert json.loads(log.read_bytes())["suites"]["test_example.py"]["slowest"] == [
        [float(n), f"call test_example.py::test_{n}"] for n in range(11, 1, -1)]


@pytest.mark.parametrize("summary", ["=== short test summary info ===\nFAILED test_example.py::test_failure\n", ""])
def test_timed_pytest_failure_keeps_the_same_tail_as_untimed(timed_land, monkeypatch, capsys, summary):
    timer, state, log = timed_land
    argv = [PY, "-m", "pytest", "test_example.py"]
    traceback = "=== FAILURES ===\n" + "E   assertion context\n" * 65
    entry = "0.01s call     test_example.py::test_case"
    durations = "=== slowest 10 durations ===\n" + (entry + "[" + "a" * 90 + "]\n") * 10
    end = summary + "1 failed in 0.20s\n"
    done = subprocess.CompletedProcess(argv, 1, traceback + durations + end, "child stderr\n")
    monkeypatch.setattr(run_suites, "subprocess", Mock(wraps=subprocess, run=Mock(return_value=done)))

    run_suites.run_all([("test_example.py", argv)])
    timer.finish(state, timer.FAILED)
    tail = (traceback + end + done.stderr)[-run_suites.OUTPUT_TAIL:]
    assert capsys.readouterr().out == f"FAIL test_example.py\n{tail}\n"
    assert len(json.loads(log.read_bytes())["suites"]["test_example.py"]["slowest"]) == 10


def test_failed_land_row_from_a_real_pytest_run_has_durations_and_no_test_ids(timed_land, tmp_path):
    timer, state, log = timed_land
    # Without a config file here, pytest collects from a higher folder and fails on other programs' temp files.
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    suite = tmp_path / "test_example.py"
    suite.write_text("import pytest\n@pytest.mark.parametrize('v', ['synthetic-value'])\n"
                     "def test_case(v): assert False\n", encoding="utf-8")

    assert run_suites.run_all([("example", run_suites.python_argv(suite))]) == ["example"]
    timer.finish(state, timer.FAILED)

    line = log.read_text(encoding="utf-8")
    assert "synthetic-value" not in line and "test_case" not in line
    slowest = json.loads(line)["suites"]["example"]["slowest"]
    assert slowest and all(len(entry) == 1 and isinstance(entry[0], float) for entry in slowest)


def test_ac3_timelog_loads_legacy_and_suite_timed_rows_together(timed_land):
    timer, state, log = timed_land
    legacy = {"repo": "agent-config", "kind": "docs", "minutes": 2, "landed": "2026-12-01T00:00:00Z"}
    log.write_text(json.dumps(legacy) + "\n", encoding="utf-8")

    run_suites.run_all([("script", PASS)])
    timer.append(state, {"repo": "agent-config"}, timer.LANDED, timer.read_state(state)["started"])
    rows, skipped = timelog.load(log)

    assert skipped == 0
    assert rows[0] == legacy
    assert set(rows[1].get("suites", {})) == {"script"}


@pytest.fixture
def sharded_suite(tmp_path, monkeypatch):
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    monkeypatch.delenv("PYTEST_PLUGINS", raising=False)
    monkeypatch.delenv(run_suites.evidence.REPORT_DIR, raising=False)
    monkeypatch.setattr(run_suites, "ROOT", tmp_path)
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")  # pin rootdir inside tmp_path

    def make(name, source):
        suite = tmp_path / name
        suite.write_text(source, encoding="utf-8")
        monkeypatch.setattr(run_suites, "SHARDED_SUITES", frozenset({name}))
        return name, run_suites.python_argv(suite)

    return make


def test_sharded_suites_include_slow_landing_suites():
    assert {"scripts/test_land.py", "scripts/test_land_safety.py"} <= set(run_suites.SHARDED_SUITES)


def test_sharded_suite_runs_items_in_parallel_across_worker_pool(tmp_path, sharded_suite):
    a, b = tmp_path / "a.flag", tmp_path / "b.flag"
    src = (
        "import pathlib, time\n"
        "def _wait(m, o):\n"
        "    pathlib.Path(m).touch(); end = time.time() + 15\n"
        "    while not pathlib.Path(o).exists():\n"
        "        time.sleep(0.01); assert time.time() <= end\n"
        f"def test_one(): _wait({str(a)!r}, {str(b)!r})\n"
        f"def test_two(): _wait({str(b)!r}, {str(a)!r})\n"
    )
    assert run_suites.run_all([sharded_suite("test_parallel_land.py", src)], workers=2) == []


def test_sharded_suite_propagates_failure_and_keeps_suite_order(sharded_suite, capsys):
    src = "def test_a(): pass\ndef test_b(): assert False, 'shard-boom'\ndef test_c(): pass\ndef test_d(): pass\n"
    cmd = sharded_suite("test_sharded_fail.py", src)

    failed = run_suites.run_all([("first", PASS), cmd, ("last", PASS)], workers=2)

    assert failed == ["test_sharded_fail.py"]
    out = capsys.readouterr().out
    assert out.index("ok   first") < out.index("FAIL test_sharded_fail.py") < out.index("shard-boom") < out.index("ok   last")


def test_sharded_suite_preserves_skips_and_records_timing(timed_land, sharded_suite, monkeypatch, capsys):
    timer, state, log = timed_land
    monkeypatch.setattr(run_suites.land_run, "suite_run", lambda _: state)
    src = "import pytest\ndef test_a(): pass\ndef test_b(): pytest.skip('need fixture')\ndef test_c(): pass\n"

    assert run_suites.run_all([sharded_suite("test_sharded_mixed.py", src)], workers=2) == []
    timer.append(state, {"repo": "agent-config"}, timer.LANDED, timer.read_state(state)["started"])
    out = capsys.readouterr().out
    assert "ok   test_sharded_mixed.py" in out and "SKIPPED [1]" in out and "2 passed" in out and "1 skipped" in out
    record = json.loads(log.read_bytes())["suites"]["test_sharded_mixed.py"]
    assert {entry[1].split()[-1] for entry in record["slowest"]} == {
        f"test_sharded_mixed.py::test_{x}" for x in ("a", "b", "c")}


def test_sharded_suite_falls_back_cleanly_on_collection_error(sharded_suite, capsys):
    cmd = sharded_suite("test_sharded_broken.py", "def test_bad(:\n")

    assert run_suites.run_all([cmd], workers=2) == ["test_sharded_broken.py"]
    assert "SyntaxError" in capsys.readouterr().out


class TrackingExecutor(run_suites.concurrent.futures.ThreadPoolExecutor):
    trace = None

    def __init__(self, max_workers=None, *args, **kwargs):
        self.trace["max_workers"].append(max_workers)
        super().__init__(max_workers=max_workers, *args, **kwargs)

    def submit(self, fn, *args, **kwargs):
        self.trace["submitted"].append(fn)
        return super().submit(fn, *args, **kwargs)


@pytest.fixture
def bounded_collection_executor(sharded_suite, monkeypatch):
    import threading
    trace = {"max_workers": [], "submitted": [], "collect_threads": []}
    monkeypatch.setattr(TrackingExecutor, "trace", trace)
    def fake_child(argv):
        if "--collect-only" in argv:
            trace["collect_threads"].append(threading.current_thread())
        t = argv[run_suites.PYTEST_TARGET]
        out = f"{t}::a\n{t}::b\n" if "--collect-only" in argv else "1 passed in 0.01s\n"
        return subprocess.CompletedProcess(argv, 0, out, "")
    monkeypatch.setattr(run_suites.concurrent.futures, "ThreadPoolExecutor", TrackingExecutor)
    monkeypatch.setattr(run_suites, "run_child", fake_child)
    return trace


def test_both_landing_suites_respect_worker_budget_during_collection(bounded_collection_executor):
    import threading
    both = [
        ("scripts/test_land.py", [PY, "-m", "pytest", "scripts/test_land.py"]),
        ("scripts/test_land_safety.py", [PY, "-m", "pytest", "scripts/test_land_safety.py"]),
    ]

    assert run_suites.run_all(both, workers=2) == []
    assert bounded_collection_executor["max_workers"] == [2]
    assert bounded_collection_executor["submitted"].count(run_suites.collect_nodeids) == 2
    assert len(bounded_collection_executor["collect_threads"]) == 2
    assert threading.current_thread() not in bounded_collection_executor["collect_threads"]


def test_sharded_suite_preserves_sibling_skips_when_another_shard_fails(sharded_suite, capsys):
    src = "import pytest\ndef test_a(): pytest.skip('sibling-skip-reason')\ndef test_b(): assert False, 'boom'\n"
    cmd = sharded_suite("test_sharded_skip_fail.py", src)

    assert run_suites.run_all([cmd], workers=2) == ["test_sharded_skip_fail.py"]
    out = capsys.readouterr().out
    assert "SKIPPED [1]" in out and "sibling-skip-reason" in out and "boom" in out


def test_sharded_suite_preserves_sibling_skips_with_long_failure_output(sharded_suite, capsys):
    src = (
        "import pytest\n"
        "def test_a(): pytest.skip('sibling-skip-reason')\n"
        "def test_b(): assert False, 'x' * 3000 + 'tail-marker'\n"
    )
    cmd = sharded_suite("test_sharded_long_fail.py", src)

    assert run_suites.run_all([cmd], workers=2) == ["test_sharded_long_fail.py"]
    out = capsys.readouterr().out
    assert "SKIPPED [1]" in out and "sibling-skip-reason" in out and "tail-marker" in out


@pytest.fixture(autouse=True)
def _isolate_test_telemetry(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_TEST_TELEMETRY", str(tmp_path / "test-runs.jsonl"))


@pytest.fixture
def telemetry_log(tmp_path, monkeypatch):
    path = tmp_path / "telemetry.jsonl"
    monkeypatch.setenv("AGENT_TEST_TELEMETRY", str(path))
    granting(monkeypatch, None, 1)
    return path


def _read_telemetry(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _make_orphan_dir(tmp_path, monkeypatch):
    import os
    import time

    monkeypatch.setenv("AGENT_TIMELOG", str(tmp_path / "lands.jsonl"))
    old_ts = time.time() - 7200
    stale = tmp_path / "land-old.run.suite-abc"
    recent = tmp_path / "land-new.run.suite-def"
    unrelated = tmp_path / "keep.txt"
    for path in (stale, recent, unrelated):
        path.write_text("x", encoding="utf-8")
    os.utime(stale, (old_ts, old_ts))
    os.utime(unrelated, (old_ts, old_ts))
    return stale, recent, unrelated, old_ts


@pytest.fixture
def flake_batch_run(telemetry_log, tmp_path, monkeypatch):
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")  # pin rootdir inside tmp_path
    for name in ("test_a.py", "test_b.py"):
        (tmp_path / name).write_text("def test_ok(): pass\n", encoding="utf-8")
    cmds = [(name, run_suites.python_argv(tmp_path / name)) for name in ("test_a.py", "test_b.py")]
    batch_done = subprocess.CompletedProcess(["pytest"], 1, "transient batch error\n", "")
    monkeypatch.setattr(run_suites, "command_batches", lambda commands, workers: [list(commands)])
    monkeypatch.setattr(run_suites, "pytest_batch", lambda commands, timing: (None, (batch_done, set(), True)))
    monkeypatch.setattr(run_suites, "batch_failure_covered", lambda *args: True)
    return telemetry_log, cmds


def test_telemetry_records_impacted_run_fields(telemetry_log, monkeypatch):
    diff_is(monkeypatch, ["claude/agents/reviewer.md"])
    monkeypatch.setattr(run_suites, "suites", lambda: COMMANDS)
    assert run_suites.main(["--base", "origin/main"]) == 0
    (row,) = _read_telemetry(telemetry_log)
    assert row["ts"].endswith("Z") and row["repo"] and row["branch"] and row["total_wall_s"] >= 0
    assert {k: row[k] for k in ("base", "lane", "fallback_reason", "suites_run", "suites_total", "passed")} == {
        "base": "origin/main", "lane": "impacted", "fallback_reason": None,
        "suites_run": 2, "suites_total": 3, "passed": True,
    }
    assert [(s["name"], s["outcome"], s["retries"], s["shards"]) for s in row["suites"]] == [
        ("scripts/test_run_suites.py", "pass", 0, 1), ("scripts/test_impact.py", "pass", 0, 1),
    ]


def test_telemetry_records_fallback_run_and_failure_outcome(telemetry_log, monkeypatch):
    diff_is(monkeypatch, ["brand-new/file.txt"])
    monkeypatch.setattr(run_suites, "suites", lambda: [("scripts/test_a.py", PASS), ("scripts/test_b.py", FAIL)])

    assert run_suites.main(["--base", "origin/main"]) == 1

    (row,) = _read_telemetry(telemetry_log)
    assert {k: row[k] for k in ("lane", "fallback_reason", "suites_run", "suites_total", "passed")} == {
        "lane": "full-fallback", "fallback_reason": "unmapped_path",
        "suites_run": 2, "suites_total": 2, "passed": False,
    }
    assert [(s["name"], s["outcome"]) for s in row["suites"]] == [
        ("scripts/test_a.py", "pass"), ("scripts/test_b.py", "fail"),
    ]


def test_telemetry_records_sharded_suite_and_full_lane(telemetry_log, sharded_suite, monkeypatch):
    cmd = sharded_suite("test_sharded_tel.py", "def test_a(): pass\ndef test_b(): pass\n")
    monkeypatch.setattr(run_suites, "suites", lambda: [cmd])
    granting(monkeypatch, None, 2)

    assert run_suites.main() == 0

    (row,) = _read_telemetry(telemetry_log)
    assert (row["lane"], row["fallback_reason"], row["base"], row["passed"]) == ("full", None, None, True)
    assert [(s["name"], s["shards"], s["outcome"], s["retries"]) for s in row["suites"]] == [
        ("test_sharded_tel.py", 2, "pass", 0),
    ]


def test_telemetry_records_flake_when_batch_retry_passes(flake_batch_run, monkeypatch):
    telemetry_log, cmds = flake_batch_run
    monkeypatch.setattr(run_suites, "suites", lambda: cmds)
    assert run_suites.main() == 0

    (row,) = _read_telemetry(telemetry_log)
    assert row["passed"] is True
    assert [(s["name"], s["outcome"], s["retries"]) for s in row["suites"]] == [
        ("test_a.py", "flake", 1), ("test_b.py", "flake", 1),
    ]


def test_telemetry_write_error_does_not_fail_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AGENT_TEST_TELEMETRY", str(tmp_path))
    monkeypatch.setattr(run_suites, "suites", lambda: [("scripts/test_a.py", PASS)])
    granting(monkeypatch, None, 1)

    assert run_suites.main() == 0

    assert "telemetry" in capsys.readouterr().err.lower()


def test_run_suites_sweeps_stale_orphan_suite_files_on_normal_exit(tmp_path, monkeypatch):
    stale, recent, unrelated, _ = _make_orphan_dir(tmp_path, monkeypatch)
    monkeypatch.setattr(run_suites, "suites", lambda: [("scripts/test_a.py", PASS)])
    granting(monkeypatch, None, 1)

    assert run_suites.main() == 0
    assert not stale.exists() and recent.exists() and unrelated.exists()


def test_run_suites_sweeps_stale_orphan_suite_files_on_error_exit(tmp_path, monkeypatch):
    stale, recent, unrelated, _ = _make_orphan_dir(tmp_path, monkeypatch)
    monkeypatch.setattr(run_suites, "suites", lambda: 1 / 0)
    granting(monkeypatch, None, 1)

    with pytest.raises(ZeroDivisionError):
        run_suites.main()
    assert not stale.exists() and recent.exists() and unrelated.exists()
