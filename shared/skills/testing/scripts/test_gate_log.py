"""Tests for gate_log.py and the log line land_gate.run_checks appends."""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import gate_log  # noqa: E402
import land_gate as gate  # noqa: E402


def make_repo(tmp_path, name="myrepo", branch="feat-x"):
    root = tmp_path / name
    root.mkdir()
    subprocess.run(["git", "-C", str(root), "init", "-q", "-b", branch], check=True)
    return root


def read_log(home):
    path = home / gate_log.LOG_NAME
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_run_checks_appends_one_line_with_each_check_code(tmp_path, monkeypatch):
    home = tmp_path / "land-home"
    monkeypatch.setenv("AGENT_LAND_HOME", str(home))
    root = make_repo(tmp_path)
    checks = [
        ("alpha", lambda r, b, c: (0, []), False),
        ("beta", lambda r, b, c: (1, ["bad"]), False),
    ]
    worst = gate.run_checks(str(root), "origin/main", {}, checks)
    assert worst == 1
    [entry] = read_log(home)
    assert entry["repo"] == "myrepo"
    assert entry["branch"] == "feat-x"
    assert entry["checks"] == [{"name": "alpha", "code": 0}, {"name": "beta", "code": 1}]
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", entry["time"])


def test_skipped_slow_check_is_not_logged(tmp_path, monkeypatch):
    home = tmp_path / "land-home"
    monkeypatch.setenv("AGENT_LAND_HOME", str(home))
    root = make_repo(tmp_path)
    checks = [
        ("fast", lambda r, b, c: (1, []), False),
        ("slow", lambda r, b, c: (0, []), True),
    ]
    gate.run_checks(str(root), "origin/main", {}, checks)
    [entry] = read_log(home)
    assert [c["name"] for c in entry["checks"]] == ["fast"]


def test_two_runs_append_two_lines(tmp_path, monkeypatch):
    home = tmp_path / "land-home"
    monkeypatch.setenv("AGENT_LAND_HOME", str(home))
    root = make_repo(tmp_path)
    checks = [("alpha", lambda r, b, c: (0, []), False)]
    gate.run_checks(str(root), "origin/main", {}, checks)
    gate.run_checks(str(root), "origin/main", {}, checks)
    assert len(read_log(home)) == 2


def test_logging_failure_does_not_change_the_result(tmp_path, monkeypatch):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("file in the way", encoding="utf-8")
    monkeypatch.setenv("AGENT_LAND_HOME", str(blocker))
    root = make_repo(tmp_path)
    checks = [("alpha", lambda r, b, c: (1, []), False)]
    assert gate.run_checks(str(root), "origin/main", {}, checks) == 1


def test_conftest_keeps_run_checks_off_the_real_agent_land(tmp_path):
    real = os.path.join(os.path.expanduser("~"), ".agent-land")
    home = os.environ.get("AGENT_LAND_HOME")
    assert home, "conftest autouse fixture must set AGENT_LAND_HOME"
    assert os.path.abspath(home) != os.path.abspath(real)
    root = make_repo(tmp_path)
    gate.run_checks(str(root), "origin/main", {}, [("alpha", lambda r, b, c: (0, []), False)])
    assert os.path.exists(os.path.join(home, gate_log.LOG_NAME))
    assert gate_log.log_dir() == home


def test_default_home_is_agent_land_under_user_home(monkeypatch):
    monkeypatch.delenv("AGENT_LAND_HOME", raising=False)
    assert gate_log.log_dir() == os.path.join(os.path.expanduser("~"), ".agent-land")
