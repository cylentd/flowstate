"""Tests for lg.py run (claim, priority, sample, release, log) and lg.py report (SPEC 3, 5).
Run: python -m pytest testsched/tests/test_lg_run.py"""
import datetime
import json
import os
import signal
import subprocess
import sys
from types import SimpleNamespace

import psutil
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import lg  # noqa: E402
from loadgate import ledger, renice, report, run, state  # noqa: E402
from test_lg_cli import CAP, TODAY, FakeReaders  # noqa: E402,F401

BUSY = ("import time; b = b'x' * (60 * 1024 * 1024)\n"
        "while time.process_time() < 0.9: pass")  # Keep working through the second periodic sample on POSIX.
BELOW_NORMAL = psutil.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 10


@pytest.fixture(autouse=True)
def lg_home(tmp_path, monkeypatch):
    monkeypatch.setenv("LOADGATE_HOME", str(tmp_path / "lg"))
    for k in ("LOADGATE", "TESTSCHED", "TW_SLOTS"):
        monkeypatch.delenv(k, raising=False)
    return state.home()


def runs():
    path = state.home() / "runs.jsonl"
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def lg_run(*argv, ram_free=30.0):
    return lg.main(list(argv), readers=FakeReaders(ram_free), cap=CAP, today=TODAY)


# ---- run ----

def test_run_sets_the_class_priority_on_the_child(capfd):
    code = lg_run("run", "--class", "study", "--cpu", "1", "--ram", "1", "--", sys.executable, "-c",
                  "import psutil; print(psutil.Process().nice())")
    assert (code, capfd.readouterr().out.strip()) == (0, str(BELOW_NORMAL))


if os.name != "nt":
    def test_posix_child_is_at_class_priority_before_its_first_instruction(monkeypatch, capfd):
        # A parent that never sets priority: the child must already have it from the spawn.
        monkeypatch.setattr(run.procs, "set_priority", lambda *a: False)
        child = run._start([sys.executable, "-c", "import os; print(os.nice(0))"], "below_normal")
        assert (child.wait(), capfd.readouterr().out.strip()) == (0, str(BELOW_NORMAL))

    def test_posix_child_keeps_the_default_sigpipe():
        child = run._start(["sh", "-c", "kill -PIPE $$"], "below_normal")
        assert child.wait() == -signal.SIGPIPE


@pytest.fixture
def launched(monkeypatch):
    """Runs the POSIX launcher with the priority refused; yields the commands it would become."""
    def refuse(*args):
        raise PermissionError(1, "not permitted")

    calls = []
    monkeypatch.setattr(renice.os, "setpriority", refuse, raising=False)
    monkeypatch.setattr(renice.os, "PRIO_PROCESS", 0, raising=False)
    return calls


def test_a_refused_priority_is_reported_and_the_command_still_runs(launched, capfd):
    renice.main(["10", "tool", "-x"], then=launched.append)
    assert (launched, "cannot set priority" in capfd.readouterr().err) == ([["tool", "-x"]], True)


def test_a_broken_stderr_does_not_stop_the_command(launched, monkeypatch):
    def broken(*args):
        raise OSError(9, "bad file descriptor")

    monkeypatch.setattr(renice.os, "write", broken)
    renice.main(["10", "tool"], then=launched.append)
    assert launched == [["tool"]]


def test_windows_loadgate_sets_priority_at_creation(monkeypatch):
    below_normal = 0x4000  # Win32 BELOW_NORMAL_PRIORITY_CLASS.
    starts, priorities = [], []
    subprocess = SimpleNamespace(BELOW_NORMAL_PRIORITY_CLASS=below_normal,
                                 Popen=lambda argv, **options: starts.append((argv, options)))
    monkeypatch.setattr(run, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(run, "subprocess", subprocess)
    monkeypatch.setattr(run.procs, "set_priority", lambda *args: priorities.append(args))

    run._start([sys.executable], "below_normal")

    assert starts == [([sys.executable], {"creationflags": below_normal})]
    assert priorities == []


def test_run_holds_the_claim_while_the_child_runs_and_releases_after(capfd):
    code = lg_run("run", "--class", "study", "--cpu", "1", "--ram", "1", "--", sys.executable, "-c",
                  "import json, os, glob; print(len(glob.glob(os.environ['LOADGATE_HOME'] + '/claims/*.claim')))")
    assert (code, capfd.readouterr().out.strip(), ledger.claims()) == (0, "1", [])


def test_run_appends_wall_cpu_and_peak_rss_to_runs_jsonl():
    lg_run("run", "--class", "study", "--cpu", "1", "--ram", "1", "--label", "t1", "--", sys.executable, "-c", BUSY)
    (rec,) = runs()
    assert (rec["class"], rec["label"], rec["budget_cpu"]) == ("study", "t1", 8)
    assert rec["wall_s"] >= 0.3 and 0.4 <= rec["cpu_s"] <= 1.5 and rec["peak_rss_gb"] >= 0.05


if sys.platform == "darwin":
    def test_macos_run_records_cpu_when_child_exits_between_samples():
        code = run.run("study", [sys.executable, "-c", BUSY], readers=FakeReaders(30.0),
                       cap=CAP, today=TODAY, sample_s=5.0)

        assert (code, runs()[0]["exit"]) == (0, 0)
        assert 0.8 <= runs()[0]["cpu_s"] <= 1.5

    def test_macos_run_does_not_count_waited_descendant_twice():
        launcher = "import subprocess, sys; subprocess.run([sys.executable, '-c', sys.argv[1]], check=True)"
        code = run.run("study", [sys.executable, "-c", launcher, BUSY], readers=FakeReaders(30.0),
                       cap=CAP, today=TODAY, sample_s=0.05, max_sample_s=0.1)

        assert code == 0
        assert 0.8 <= runs()[0]["cpu_s"] <= 1.5


@pytest.fixture
def waiting_descendant():
    """A Python launcher whose worker burns CPU only after the parent test closes stdin."""
    child = "import sys\nprint('ready', flush=True)\nsys.stdin.read()\n" + BUSY
    launcher = "import subprocess, sys; subprocess.run([sys.executable, '-c', sys.argv[1]], check=True)"
    with subprocess.Popen([sys._base_executable, "-c", launcher, child], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as process:
        if process.stdout.readline() != "ready\n":
            raise RuntimeError("CPU fixture descendant did not become ready")
        yield process


if sys.platform == "win32":
    def test_windows_meter_reads_final_cpu_for_sampled_descendant(waiting_descendant):
        meter = run.Meter(waiting_descendant.pid)
        try:
            meter.sample()
            waiting_descendant.communicate(timeout=10)
        finally:
            meter.finish(0.0)

        assert waiting_descendant.returncode == 0
        assert 0.8 <= meter.cpu_s <= 1.5


def test_run_returns_the_childs_exit_code_and_still_releases():
    code = lg_run("run", "--class", "study", "--cpu", "1", "--ram", "1", "--", sys.executable, "-c",
                  "raise SystemExit(7)")
    assert (code, ledger.claims(), runs()[0]["exit"]) == (7, [], 7)


def test_run_exits_75_without_starting_the_child_when_the_claim_is_refused(tmp_path):
    marker = tmp_path / "started"
    code = lg_run("run", "--class", "browser", "--", sys.executable, "-c", f"open({str(marker)!r}, 'w')",
                  ram_free=8.5)
    assert (code, marker.exists(), runs()) == (75, False, [])


def test_run_with_loadgate_off_runs_the_child_and_logs_nothing(monkeypatch, capfd):
    monkeypatch.setenv("LOADGATE", "off")
    code = lg_run("run", "--class", "study", "--", sys.executable, "-c", "print('ran')", ram_free=0.0)
    assert (code, capfd.readouterr().out.strip(), runs()) == (0, "ran", [])


def test_run_records_the_vram_a_render_added_over_its_claim_time_level():
    class Gpu(FakeReaders):
        used = iter([0.0, 0.0])    # admission's snapshot, then the baseline read right after the claim

        def gpu(self):
            return {"name": "x", "vram_gb": 8.0, "vram_used_gb": next(self.used, 2.5), "util": 0}

    code = run.run("render", [sys.executable, "-c", BUSY], readers=Gpu(), cap=CAP, today=TODAY, sample_s=0.05)
    assert code == 0 and runs()[0]["peak_vram_delta_gb"] == pytest.approx(2.5)


def test_the_package_run_wraps_a_command_and_returns_its_exit_code():
    import loadgate
    code = loadgate.run("study", [sys.executable, "-c", "raise SystemExit(3)"], readers=FakeReaders(), cap=CAP,
                        today=TODAY, cpu=1, ram_gb=1)
    assert (code, ledger.claims(), runs()[0]["class"]) == (3, [], "study")


def test_the_package_claim_holds_and_releases_through_the_ledger():
    import loadgate
    with loadgate.claim("browser", readers=FakeReaders(), cap=CAP, today=TODAY, label="pkg") as c:
        assert [x["label"] for x in ledger.claims()] == ["pkg"] and c.granted["ram_gb"] == 1.5
    assert ledger.claims() == []


# ---- report ----

def fixture_runs(path):
    """cpu budget -> (wall s per test, timeouts), three runs each of 100 tests."""
    table = {6: (1.00, 0), 8: (0.70, 0), 10: (0.50, 0), 14: (0.49, 2)}
    lines = []
    for budget, (per_test, timeouts) in table.items():
        for i in range(3):
            lines.append({"ts": 1_800_000_000.0 + i, "class": "land", "budget_cpu": budget, "tests": 100,
                          "wall_s": per_test * 100, "cpu_s": 40.0, "peak_rss_gb": 2.0, "timeouts": timeouts if i == 0 else 0})
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")


def test_knee_is_the_largest_budget_before_wall_per_test_stops_falling_or_timeouts_rise(tmp_path):
    fixture_runs(tmp_path / "r.jsonl")
    assert report.knee(report.read_runs(tmp_path / "r.jsonl", since=None)) == 10


def test_report_prints_one_row_per_budget_and_the_knee(tmp_path, capsys):
    fixture_runs(state.home() / "runs.jsonl")
    code = lg_run("report", "--since", "100000d")
    out = capsys.readouterr().out
    assert code == 0
    assert "CPU workers" in out and "knee: 10" in out
    rows = [ln for ln in out.splitlines() if ln.split() and ln.split()[0] in ("6", "8", "10", "14")]
    assert [r.split()[0] for r in rows] == ["6", "8", "10", "14"]


def test_report_since_drops_older_runs(tmp_path):
    fixture_runs(tmp_path / "r.jsonl")
    rows = report.read_runs(tmp_path / "r.jsonl", since="1d", now=1_800_000_000.0 + 3 * 86400)
    assert rows == []


def test_report_with_no_runs_says_so(capsys):
    code = lg_run("report")
    assert (code, "no runs" in capsys.readouterr().out) == (0, True)
