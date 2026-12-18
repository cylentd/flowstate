"""Tests for timelog.py. Run: python -m pytest scripts/test_timelog.py"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import timelog  # noqa: E402
from run_suites import git_bash  # noqa: E402

SCRIPT = os.path.join(HERE, "timelog.py")


def row(minutes, repo="app", kind="code", landed="2026-10-01T00:00:00Z", **extra):
    return {"landed": landed, "repo": repo, "branch": "b", "start": landed, "minutes": minutes,
            "commits": 1, "files": 1, "insertions": 1, "deletions": 0, "kind": kind, **extra}


def write_log(path, rows, extra_lines=()):
    lines = [json.dumps(r) for r in rows] + list(extra_lines)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def run(log, *args):
    env = {**os.environ, "AGENT_TIMELOG": str(log)}
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env)


def test_five_rows_give_median_and_quartiles(tmp_path):
    log = write_log(tmp_path / "l.jsonl", [row(m) for m in (10, 20, 30, 40, 50)])
    out = run(log).stdout
    assert "app" in out and "code" in out
    assert "30.0" in out          # median
    assert "20.0-40.0" in out     # p25-p75, inclusive method


def test_group_under_five_says_no_data_yet(tmp_path):
    log = write_log(tmp_path / "l.jsonl", [row(m) for m in (10, 20, 30, 40)])
    out = run(log).stdout
    assert "no data yet (n=4)" in out
    assert "25.0" not in out      # the would-be median is not shown


def test_groups_are_split_by_repo_and_kind(tmp_path):
    rows = [row(m, repo="a", kind="code") for m in (1, 2, 3, 4, 5)]
    rows += [row(m, repo="a", kind="docs") for m in (11, 12, 13, 14, 15)]
    rows += [row(2, repo="b", kind="code")]
    out = run(write_log(tmp_path / "l.jsonl", rows)).stdout
    assert "3.0" in out and "13.0" in out
    assert "no data yet (n=1)" in out


def test_kind_and_repo_filters(tmp_path):
    rows = [row(m, repo="a", kind="code") for m in (1, 2, 3, 4, 5)]
    rows += [row(m, repo="b", kind="docs") for m in (11, 12, 13, 14, 15)]
    log = write_log(tmp_path / "l.jsonl", rows)
    only_docs = run(log, "--kind", "docs").stdout
    assert "13.0" in only_docs and "code" not in only_docs
    only_a = run(log, "--repo", "a").stdout
    assert "3.0" in only_a and "docs" not in only_a


def test_last_keeps_the_most_recent_per_group(tmp_path):
    # Oldest five are 100s, newest five are 1..5: --last 5 must see only the newest.
    rows = [row(100, landed=f"2026-09-0{i}T00:00:00Z") for i in range(1, 6)]
    rows += [row(m, landed=f"2026-10-0{m}T00:00:00Z") for m in (1, 2, 3, 4, 5)]
    log = write_log(tmp_path / "l.jsonl", rows)
    assert "3.0" in run(log, "--last", "5").stdout
    assert "100.0" not in run(log, "--last", "5").stdout


def test_last_defaults_to_ten(tmp_path):
    rows = [row(1000, landed=f"2026-09-{i:02d}T00:00:00Z") for i in range(1, 6)]
    rows += [row(7, landed=f"2026-10-{i:02d}T00:00:00Z") for i in range(1, 11)]
    out = run(write_log(tmp_path / "l.jsonl", rows)).stdout
    assert "7.0" in out and "1000" not in out


def test_bad_lines_are_skipped_with_a_warning(tmp_path):
    log = write_log(tmp_path / "l.jsonl", [row(m) for m in (1, 2, 3, 4, 5)],
                    extra_lines=["not json", '{"repo": "x"}'])
    result = run(log)
    assert result.returncode == 0
    assert "3.0" in result.stdout
    assert "2 unreadable" in result.stderr


def test_missing_log_says_so_and_exits_zero(tmp_path):
    result = run(tmp_path / "absent.jsonl")
    assert result.returncode == 0
    assert "no land log" in result.stdout


def test_summarize_returns_stats_per_group():
    rows = [row(m) for m in (10, 20, 30, 40, 50)]
    (group,) = timelog.summarize(rows, kind=None, repo=None, last=10)
    assert group["repo"] == "app" and group["kind"] == "code"
    assert group["n"] == 5 and group["median"] == 30.0
    assert (group["p25"], group["p75"]) == (20.0, 40.0)


def test_summarize_group_under_min_has_no_numbers():
    (group,) = timelog.summarize([row(1), row(2)], kind=None, repo=None, last=10)
    assert group["n"] == 2 and group["median"] is None


@pytest.mark.parametrize("flag", ["--last", "--kind", "--repo"])
def test_flag_without_value_is_a_usage_error(tmp_path, flag):
    assert run(tmp_path / "x.jsonl", flag).returncode == 2


def test_ac4_run_view_groups_by_lane_and_keeps_legacy_rows_readable(tmp_path):
    rows = [row(400), row(2, run_s=10, result="landed", lane="cheap", stages={"gate": 8}),
            row(2, run_s=30, result="landed", lane="cheap", stages={"gate": 14, "push": 2}),
            row(2, run_s=5, result="landed"),
            {"repo": "app", "lane": "cheap", "run_s": 999, "result": "failed"},
            {"repo": "app", "lane": "cheap", "run_s": 999, "result": "killed"}]
    result = run(write_log(tmp_path / "l.jsonl", rows), "--runs")

    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert [line.split() for line in result.stdout.splitlines()[1:]] == [
        ["app", "-", "1", "5.0", "5.0", "0", "0", "-"],
        ["app", "cheap", "2", "20.0", "28.0", "1", "1", "gate", "(11.0s)"],
    ]


def test_run_kind_filter_counts_outcomes_with_unknown_kind(tmp_path):
    rows = [row(1, kind="docs", run_s=5), row(1, kind="code", run_s=10),
            {"repo": "app", "run_s": 2, "result": "failed"},
            {"repo": "app", "run_s": 3, "result": "killed"},
            {"repo": "app", "kind": "code", "run_s": 4, "result": "failed"}]

    result = run(write_log(tmp_path / "l.jsonl", rows), "--runs", "--kind", "docs")

    assert result.stdout.splitlines()[1].split() == ["app", "-", "1", "5.0", "5.0", "1", "1", "-"]


LAND_STUB = """git() { case "$*" in
  "rev-parse --abbrev-ref HEAD") echo feature ;;
  "rev-parse --git-common-dir") echo . ;;
  "reflog "*) echo "feature@{1}" ;;
  "rev-list "*) echo 1 ;;
  "ls-files "*) return 1 ;;
esac; }
date() { if [ "$*" = "-u +%s" ]; then echo 100; else echo 2026-12-02T00:00:00Z; fi; }
"""


@pytest.fixture
def land_shell(tmp_path):
    bash = git_bash()
    startup = tmp_path / "git-stub.sh"
    startup.write_text(LAND_STUB, encoding="utf-8")
    stale_base = tmp_path / "stale_base.py"
    stale_base.touch()
    env = {**os.environ, "BASH_ENV": startup.as_posix(), "AGENT_TIMELOG": str(tmp_path / "lands.jsonl"),
           "AGENT_LAND_HOME": str(tmp_path / "land"),
           "STALE_BASE": stale_base.as_posix()}
    env.pop("AGENT_LAND_RUN", None)
    env.pop("AGENT_LAND_TIMER", None)
    script = (Path(HERE) / "git-land.sh").as_posix()
    return bash, ["-c", 'declare -F git >/dev/null || exit 99; source "$1" main', "bash", script], env


def test_ac1_ac2_unwrapped_git_land_writes_landed_without_runtime(land_shell):
    bash, command, env = land_shell
    result = subprocess.run([bash, *command], env=env, capture_output=True, text=True, check=True)

    line = json.loads(Path(env["AGENT_TIMELOG"]).read_text(encoding="utf-8"))
    assert "landed 'feature'" in result.stdout
    assert line["result"] == "landed"
    assert "run_s" not in line


def test_ac1_ac3_git_land_adds_runtime_and_completed_stages(land_shell, tmp_path):
    bash, command, env = land_shell
    timer = Path(HERE).parent / "shared/skills/testing/scripts/land_run.py"
    started = subprocess.run([sys.executable, str(timer), "start", os.getcwd()], env=env,
                             capture_output=True, text=True, check=True)
    state = Path(started.stdout.strip())    # a run owned by this repository, with the times pinned below
    times = {"started": 1, "stage": "gate", "stage_started": 90, "stages": {"suites": 16}}
    state.write_text(json.dumps({**json.loads(state.read_bytes()), **times}))
    env.update(AGENT_LAND_RUN=state.as_posix(), AGENT_LAND_TIMER=timer.as_posix())

    result = subprocess.run([bash, *command], env=env, capture_output=True, text=True, check=True)

    line = json.loads(Path(env["AGENT_TIMELOG"]).read_text(encoding="utf-8"))
    assert result.stderr == ""
    assert line["result"] == "landed" and line["run_s"] == 99
    assert line["stages"] == {"suites": 16, "gate": 10, "push": 0}


def _seed_orphan_files(directory, now):
    stale = directory / "land-dead.run.suite-1"
    recent = directory / "land-live.run.suite-2"
    active_run = directory / "land-dead.run"
    for path in (stale, recent, active_run):
        path.write_text("x", encoding="utf-8")
    os.utime(stale, (now - 7200, now - 7200))
    os.utime(recent, (now - 60, now - 60))
    os.utime(active_run, (now - 7200, now - 7200))
    return stale, recent, active_run


def test_sweep_orphaned_suite_files_removes_only_stale_matching_files(tmp_path):
    now = 1_700_000_000.0
    stale, recent, active_run = _seed_orphan_files(tmp_path, now)
    log_file = tmp_path / "lands.jsonl"
    log_file.write_text("x", encoding="utf-8")
    os.utime(log_file, (now - 7200, now - 7200))

    removed = timelog.sweep_orphaned_suite_files(tmp_path, max_age_s=3600, now=now)

    assert removed == [stale]
    assert not stale.exists() and recent.exists() and active_run.exists() and log_file.exists()


def test_timelog_cli_sweeps_stale_orphan_suite_files(tmp_path):
    import time

    log = write_log(tmp_path / "lands.jsonl", [row(m) for m in (10, 20, 30, 40, 50)])
    stale, recent, _ = _seed_orphan_files(tmp_path, time.time())

    result = run(log)

    assert result.returncode == 0
    assert not stale.exists() and recent.exists() and Path(log).exists()
