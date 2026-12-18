"""Tests for gate_report.py: summary of ~/.agent-land/gate-log.jsonl."""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "gate_report.py")
LOG_NAME = "gate-log.jsonl"


def stamp(days_ago):
    when = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def entry(repo, days_ago, **codes):
    return {
        "time": stamp(days_ago),
        "repo": repo,
        "branch": "b",
        "checks": [{"name": n, "code": c} for n, c in codes.items()],
    }


def report(tmp_path, entries, *args):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    lines = [json.dumps(e) for e in entries]
    (home / LOG_NAME).write_text("\n".join(lines) + "\n", encoding="utf-8")
    env = dict(os.environ, AGENT_LAND_HOME=str(home))
    return subprocess.run(
        [sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env
    )


def test_per_check_runs_failures_and_rate(tmp_path):
    entries = [
        entry("r1", 1, lint=0, magic=1),
        entry("r1", 2, lint=1, magic=0),
        entry("r2", 3, lint=0, magic=0),
        entry("r2", 4, lint=0, magic=2),
    ]
    out = report(tmp_path, entries).stdout
    lint = next(ln for ln in out.splitlines() if ln.startswith("lint"))
    magic = next(ln for ln in out.splitlines() if ln.startswith("magic"))
    assert lint.split() == ["lint", "4", "1", "25%"]
    assert magic.split() == ["magic", "4", "2", "50%"]


def test_days_window_drops_older_runs(tmp_path):
    entries = [entry("r1", 1, lint=0), entry("r1", 40, lint=1)]
    out = report(tmp_path, entries, "--days", "7").stdout
    lint = next(ln for ln in out.splitlines() if ln.startswith("lint"))
    assert lint.split() == ["lint", "1", "0", "0%"]


def test_top_repos_are_ranked_by_failures_and_capped_at_five(tmp_path):
    entries = []
    for i in range(7):  # repo i fails i times
        entries += [entry(f"proj{i}", 1, lint=1) for _ in range(i)]
    out = report(tmp_path, entries).stdout
    repo_lines = [ln.split() for ln in out.splitlines() if ln.startswith("proj")]
    assert [(r[0], r[1]) for r in repo_lines] == [
        ("proj6", "6"), ("proj5", "5"), ("proj4", "4"), ("proj3", "3"), ("proj2", "2"),
    ]


def test_missing_log_prints_one_line_and_exits_zero(tmp_path):
    home = tmp_path / "empty"
    home.mkdir()
    env = dict(os.environ, AGENT_LAND_HOME=str(home))
    done = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True, env=env)
    assert done.returncode == 0
    assert len(done.stdout.strip().splitlines()) == 1


def test_undecodable_byte_skips_only_that_line(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    good = json.dumps(entry("r1", 1, lint=1)).encode("utf-8")
    (home / LOG_NAME).write_bytes(b'{"time": "\xff\xfe"}\n' + good + b"\n")
    env = dict(os.environ, AGENT_LAND_HOME=str(home))
    done = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True, env=env)
    assert done.returncode == 0
    lint = next(ln for ln in done.stdout.splitlines() if ln.startswith("lint"))
    assert lint.split() == ["lint", "1", "1", "100%"]


def test_bad_lines_are_skipped(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    good = json.dumps(entry("r1", 1, lint=1))
    (home / LOG_NAME).write_text("not json\n" + good + "\n", encoding="utf-8")
    env = dict(os.environ, AGENT_LAND_HOME=str(home))
    done = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True, env=env)
    assert done.returncode == 0
    assert "lint" in done.stdout
