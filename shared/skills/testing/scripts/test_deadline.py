"""A wall-time cap ends the whole process family, not only the first process."""
import pathlib
import sys
import textwrap
import time

import deadline
from mutate import pid_alive

CHILD_TIMEOUT_S = 3
WAIT_LIMIT_S = 5
POLL_S = 0.05


def script(tmp_path, body):
    path = tmp_path / "job.py"
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return [sys.executable, str(path)]


def wait_until_dead(pid):
    end = time.monotonic() + WAIT_LIMIT_S
    while pid_alive(pid) and time.monotonic() < end:
        time.sleep(POLL_S)
    return not pid_alive(pid)


def test_a_finished_command_reports_its_exit_code(tmp_path):
    result = deadline.run_bounded(script(tmp_path, "raise SystemExit(7)"), CHILD_TIMEOUT_S)
    assert (result.code, result.timed_out) == (7, False)


def test_output_is_captured(tmp_path):
    result = deadline.run_bounded(script(tmp_path, "print('hello')"), CHILD_TIMEOUT_S)
    assert result.output.strip() == "hello"


def test_a_missing_command_is_a_result_not_a_crash(tmp_path):
    result = deadline.run_bounded([str(tmp_path / "no-such-tool")], CHILD_TIMEOUT_S)
    assert result.missing is True


def test_timeout_kills_child_and_grandchild(tmp_path):
    marker = tmp_path / "grandchild.pid"
    argv = script(tmp_path, f"""
        import pathlib, subprocess, sys, time
        kid = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        pathlib.Path({str(marker)!r}).write_text(str(kid.pid))
        time.sleep(60)
    """)
    result = deadline.run_bounded(argv, 1, grace_s=0.1)
    assert result.timed_out is True
    assert wait_until_dead(int(pathlib.Path(marker).read_text()))


def test_an_orphan_left_after_a_normal_exit_is_ended_too(tmp_path):
    marker = tmp_path / "orphan.pid"
    argv = script(tmp_path, f"""
        import pathlib, subprocess, sys
        kid = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        pathlib.Path({str(marker)!r}).write_text(str(kid.pid))
    """)
    result = deadline.run_bounded(argv, CHILD_TIMEOUT_S)
    assert (result.code, result.timed_out) == (0, False)
    assert wait_until_dead(int(pathlib.Path(marker).read_text()))
