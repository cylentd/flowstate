"""Decision and process-tree checks for the A/B timing helper."""

import sys
from types import SimpleNamespace

import pytest

import cpu_job
from ab_time import decide, main
from cpu_job import run


CLI_ARGS = ["--base-dir", ".", "--cand-dir", "."]


@pytest.mark.parametrize(
    "base,candidate,base_wall,cand_wall,accepted,reason",
    [
        ([100] * 5, [90, 92, 95, 96, 99], [8] * 5, [10] * 5, True, "0 of 25"),
        ([100, 110, 110, 110, 110], [90, 91, 92, 93, 100], [8] * 5, [8] * 5,
         True, "1 of 25"),
        ([100, 103, 110, 110, 110], [90, 91, 92, 93, 103], [8] * 5, [8] * 5,
         False, "2 of 25"),
        ([100] * 5, [96] * 5, [8] * 5, [8] * 5, False, "CPU median"),
        ([100] * 5, [90] * 5, [8] * 5, [10.1] * 5, False, "wall median"),
    ],
    ids=["zero-pairs-at-median-limits", "one-tied-pair", "two-pairs", "four-percent", "wall-guard"],
)
def test_decide(base, candidate, base_wall, cand_wall, accepted, reason):
    result, explanation = decide(base, candidate, base_wall, cand_wall)

    assert result is accepted
    assert reason in explanation


def test_cpu_job_counts_exited_descendants(tmp_path):
    child = "from time import process_time as clock\nstart = clock()\nwhile clock() - start < 0.04: pass\nprint(clock() - start)"
    parent = (
        "import subprocess, sys\nfrom pathlib import Path\n"
        f"command = [sys.executable, '-c', {child!r}]\n"
        "total = sum(float(subprocess.check_output(command)) for _ in range(20))\n"
        "Path('child-cpu.txt').write_text(str(total), encoding='ascii')"
    )
    cpu, _, code, _ = run([sys.executable, "-c", parent], cwd=tmp_path)
    child_cpu = float((tmp_path / "child-cpu.txt").read_text(encoding="ascii"))

    assert code == 0
    assert cpu >= child_cpu - 0.04  # Allow 40 ms for Windows CPU-timer granularity.
    assert cpu < child_cpu * 4  # Allow Python startup and parent overhead.


def test_cpu_job_waits_for_termination_before_reporting_cpu(monkeypatch):
    running = SimpleNamespace(ActiveProcesses=1, TotalUserTime=2_000_000, TotalKernelTime=0)
    exited = SimpleNamespace(ActiveProcesses=0, TotalUserTime=3_000_000, TotalKernelTime=0)
    accounting = iter([running, running, exited])
    terminations = []
    monkeypatch.setattr(cpu_job, "_read_accounting", lambda *_: next(accounting))
    monkeypatch.setattr(cpu_job.time, "sleep", lambda _: None)
    monkeypatch.setattr(cpu_job.time, "monotonic", lambda: 0)

    result = cpu_job._job_cpu(None, lambda job, active: terminations.append((job, active)),
                              "job", drain_timeout=0)

    assert result == (0.3, 1)
    assert terminations == [("job", 1)]


@pytest.fixture
def lingering_grandchild(tmp_path):
    """Source for a grandchild that outlives a loaded run, so only termination ends it in time."""
    yield ("import os, time\nend = time.monotonic() + 600\n"
           "while time.monotonic() < end and not os.path.exists('release'): time.sleep(0.05)")
    (tmp_path / "release").touch()  # A survivor of a failed run exits now.


@pytest.fixture
def drain_timeouts(monkeypatch):
    """The grace periods run() asks for, checked in place of a load-sensitive wall-clock limit."""
    timeouts, drain = [], cpu_job._drain_job
    monkeypatch.setattr(cpu_job, "_drain_job",
                        lambda query, job, timeout: timeouts.append(timeout) or drain(query, job, timeout))
    return timeouts


if sys.platform == "win32":
    def test_cpu_job_terminates_leaked_grandchild(tmp_path, lingering_grandchild, drain_timeouts):
        import _winapi

        parent = (
            "import subprocess, sys\nfrom pathlib import Path\n"
            f"child = subprocess.Popen([sys._base_executable, '-c', {lingering_grandchild!r}])\n"
            "Path('child.pid').write_text(str(child.pid), encoding='ascii')"
        )
        # A Windows venv launcher contributes an extra process to the job's accounting.
        _, _, code, leaked = run([sys._base_executable, "-c", parent], cwd=tmp_path, drain_timeout=1)
        pid = int((tmp_path / "child.pid").read_text(encoding="ascii"))
        assert (code, leaked) == (0, 1)
        assert drain_timeouts == [1, cpu_job.TERMINATION_TIMEOUT]
        assert _windows_process_exited(_winapi, pid)


def _windows_process_exited(winapi, pid):  # shape: allow isolate handle cleanup from assertions
    try:
        handle = winapi.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    except OSError as error:
        return error.winerror == 87  # ERROR_INVALID_PARAMETER: PID is gone
    try:
        return winapi.WaitForSingleObject(handle, 0) == winapi.WAIT_OBJECT_0
    finally:
        winapi.CloseHandle(handle)


def test_cli_rejects_failed_pytest_run_with_exit_2(capsys):
    assert main(CLI_ARGS, runner=lambda *args, **kwargs: (0.1, 0.2, 7, 0)) == 2
    assert "ab_time: REJECT base run 1 exited 7" in capsys.readouterr().out.splitlines()


@pytest.mark.parametrize("allow_short", [[], ["--allow-short"]])
def test_cli_warns_for_short_runs_unless_allowed(capsys, allow_short):
    cpu = iter([10, 11, 100, 12])
    args = [*CLI_ARGS, "--runs", "2", *allow_short]

    assert main(args, runner=lambda *a, **k: (next(cpu), 1, 0, 0)) == 1
    lines = capsys.readouterr().out.splitlines()
    warning = "WARNING: The default 25-pair ordering check cannot fail with 2 runs per checkout."
    assert any(line.startswith(warning) for line in lines) is (not allow_short)
    assert lines[-1].startswith("ab_time: REJECT 2 of 4 CPU pairs out of order")


def test_cli_verdict_reports_cpu_spread_and_warns_on_leaks(capsys):
    samples = iter([(9, 1, 0, 0), (7, 1, 0, 1), (10, 1, 0, 0), (8, 1, 0, 0)])

    assert main([*CLI_ARGS, "--runs", "2", "--allow-short"], runner=lambda *a, **k: next(samples)) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "WARNING: cand run 1 terminated 1 leaked process(es)" in lines
    assert lines[-1].startswith("ab_time: ACCEPT ")
    assert "CPU min-max: base 9.000..10.000s, cand 7.000..8.000s" in lines[-1]
