"""Tests for scorecard.py. Run: python -m pytest scripts/test_scorecard.py"""
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import scorecard  # noqa: E402

SCRIPT = os.path.join(HERE, "scorecard.py")


def make_suite(name, wall_s, outcome="pass", retries=0, shards=1):
    return {"name": name, "wall_s": wall_s, "outcome": outcome, "retries": retries, "shards": shards}


def make_run(
    *,
    ts="2026-12-05T12:00:00Z",
    repo="flowstate",
    branch="t3/demo",
    base="origin/main",
    lane="impacted",
    fallback_reason=None,
    suites_run=4,
    suites_total=20,
    passed=True,
    total_wall_s=10.0,
    suites=None,
):
    return {
        "ts": ts, "repo": repo, "branch": branch, "base": base, "lane": lane,
        "fallback_reason": fallback_reason, "suites_run": suites_run, "suites_total": suites_total,
        "passed": passed, "total_wall_s": total_wall_s, "suites": list(suites) if suites else [],
    }


def write_jsonl(path, rows, extra_lines=()):
    lines = [json.dumps(row) for row in rows] + list(extra_lines)
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return path


def run_cli(*args, env_override=None):
    env = {**os.environ}
    env.pop("AGENT_TEST_TELEMETRY", None)
    if env_override:
        env.update(env_override)
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env)


def run_json(path, *args):
    result = run_cli("--telemetry", str(path), *args, "--json")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.fixture
def speed_telemetry(tmp_path):
    rows = [
        make_run(lane="impacted", total_wall_s=10.0, passed=True,
                 suites=[make_suite("a.py", 2.0), make_suite("b.py", 8.0)]),
        make_run(lane="impacted", total_wall_s=20.0, passed=True,
                 suites=[make_suite("a.py", 4.0), make_suite("b.py", 12.0)]),
        make_run(lane="impacted", total_wall_s=30.0, passed=False,
                 suites=[make_suite("a.py", 6.0), make_suite("c.py", 24.0, outcome="fail")]),
        make_run(lane="full-fallback", fallback_reason="unknown-path", suites_run=20,
                 suites_total=20, total_wall_s=60.0, passed=True, suites=[make_suite("b.py", 16.0)]),
        make_run(lane="full", suites_run=20, suites_total=20, total_wall_s=100.0, passed=True,
                 suites=[make_suite("a.py", 8.0)]),
    ]
    return write_jsonl(tmp_path / "speed.jsonl", rows)


@pytest.fixture
def precision_telemetry(tmp_path):
    rows = [
        make_run(lane="impacted", suites_run=4, suites_total=20),
        make_run(lane="impacted", suites_run=10, suites_total=20),
        make_run(lane="full-fallback", fallback_reason="unknown-path", suites_run=20, suites_total=20),
        make_run(lane="full-fallback", fallback_reason="unknown-path", suites_run=20, suites_total=20),
        make_run(lane="full-fallback", fallback_reason="shared-config", suites_run=20, suites_total=20),
        make_run(lane="full", suites_run=20, suites_total=20),
    ]
    return write_jsonl(tmp_path / "precision.jsonl", rows)


@pytest.fixture
def flake_telemetry(tmp_path):
    rows = [
        make_run(suites=[
            make_suite("flaky_a.py", 1.0, outcome="flake", retries=1),
            make_suite("flaky_b.py", 1.0, outcome="pass", retries=2),
            make_suite("real_fail.py", 1.0, outcome="fail", retries=1),
            make_suite("steady.py", 1.0, outcome="pass", retries=0),
        ]),
        make_run(suites=[
            make_suite("flaky_a.py", 1.0, outcome="flake", retries=1),
            make_suite("steady.py", 1.0, outcome="pass", retries=0),
        ]),
    ]
    return write_jsonl(tmp_path / "flakes.jsonl", rows)


@pytest.fixture
def escapes_jsonl(tmp_path):
    rows = [
        {"ts": "2026-12-05T10:00:00Z", "repo": "flowstate", "escape": True},
        {"ts": "2026-12-05T11:00:00Z", "repo": "flowstate", "branch": "main", "outcome": "failed"},
        {"ts": "2026-12-05T11:30:00Z", "repo": "flowstate", "branch": "feature", "outcome": "failed"},
        {"ts": "2026-12-05T12:00:00Z", "repo": "other-repo", "red_main": True},
    ]
    return write_jsonl(tmp_path / "escapes.jsonl", rows, extra_lines=["{bad"])


GIT_ESCAPE_COMMITS = (
    ("a.txt", "Revert old broken commit", "2026-11-01T10:00:00Z"),
    ("b.txt", "feat: normal change", "2026-12-04T10:00:00Z"),
    ("c.txt", "fix red main after merge", "2026-12-05T10:00:00Z"),
    ("d.txt", "Revert: bad test change", "2026-12-06T09:00:00Z"),
)


@pytest.fixture
def git_escape_repo(tmp_path):
    repo_dir = tmp_path / "repo"
    subprocess.run(["git", "init", "-b", "main", str(repo_dir)], check=True, capture_output=True)
    for key, val in (("user.email", "t@example.com"), ("user.name", "Tester"), ("commit.gpgsign", "false")):
        subprocess.run(["git", "-C", str(repo_dir), "config", key, val], check=True)
    for filename, message, iso_date in GIT_ESCAPE_COMMITS:
        (repo_dir / filename).write_text(message + "\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo_dir), "add", filename], check=True)
        env = {**os.environ, "GIT_AUTHOR_DATE": iso_date, "GIT_COMMITTER_DATE": iso_date}
        subprocess.run(["git", "-C", str(repo_dir), "commit", "--no-verify", "-m", message],
                       check=True, env=env, capture_output=True)
    return repo_dir


@pytest.fixture
def filter_telemetry(tmp_path):
    rows = [
        make_run(ts="2026-11-01T00:00:00Z", repo="flowstate", total_wall_s=999.0),
        make_run(ts="2026-12-05T12:00:00Z", repo="other", total_wall_s=888.0),
        make_run(ts="2026-12-05T12:00:00Z", repo="flowstate", total_wall_s=12.5,
                 suites=[make_suite("scripts/test_a.py", 3.5)]),
    ]
    return write_jsonl(tmp_path / "filter.jsonl", rows, extra_lines=["not json", '{"ts": 123}'])


def test_speed_overall_and_per_lane_percentiles(speed_telemetry):
    speed = run_json(speed_telemetry)["speed"]
    assert (speed["runs"], speed["passed_runs"], speed["pass_rate"]) == (5, 4, 0.8)
    assert speed["total_wall_s"] == {"p50": 30.0, "p95": 92.0, "max": 100.0}
    assert speed["by_lane"]["impacted"]["runs"] == 3
    assert (speed["by_lane"]["impacted"]["p50"], speed["by_lane"]["impacted"]["max"]) == (20.0, 30.0)
    assert (speed["by_lane"]["full-fallback"]["p50"], speed["by_lane"]["full"]["p50"]) == (60.0, 100.0)


def test_speed_slowest_suites_respects_top_limit(speed_telemetry):
    slowest = run_json(speed_telemetry, "--top", "2")["speed"]["slowest_suites"]
    assert [entry["name"] for entry in slowest] == ["c.py", "b.py"]
    assert slowest[0]["p50_wall_s"] == 24.0
    assert (slowest[1]["p50_wall_s"], slowest[1]["max_wall_s"]) == (12.0, 16.0)


def test_precision_lane_shares_and_skip_ratio(precision_telemetry):
    precision = run_json(precision_telemetry)["precision"]
    assert (precision["impacted_runs"], precision["full_fallback_runs"], precision["full_runs"]) == (2, 3, 1)
    assert precision["impacted_share"] == round(2 / 6, 4)
    assert precision["full_fallback_rate"] == 0.5
    assert precision["mean_suite_skip_ratio"] == 0.65


def test_precision_fallback_reasons_ranked_by_count(precision_telemetry):
    precision = run_json(precision_telemetry)["precision"]
    assert precision["fallback_reasons"] == [
        {"reason": "unknown-path", "count": 2},
        {"reason": "shared-config", "count": 1},
    ]


def test_flake_detection_rate_and_ranking(flake_telemetry):
    flakes = run_json(flake_telemetry)["flakes"]
    assert (flakes["suite_executions"], flakes["flake_count"], flakes["flake_rate"]) == (6, 3, 0.5)
    assert flakes["flakiest_suites"] == [
        {"name": "flaky_a.py", "flakes": 2, "executions": 2, "flake_rate": 1.0},
        {"name": "flaky_b.py", "flakes": 1, "executions": 1, "flake_rate": 1.0},
    ]


def test_escapes_unconfigured_json_reports_null(tmp_path):
    telemetry = write_jsonl(tmp_path / "runs.jsonl", [make_run()])
    escapes = run_json(telemetry)["escapes"]
    assert escapes["configured"] is False
    assert escapes["count"] is None
    assert escapes["rate"] is None


def test_escapes_unconfigured_text_shows_na(tmp_path):
    telemetry = write_jsonl(tmp_path / "runs.jsonl", [make_run()])
    res = run_cli("--telemetry", str(telemetry))
    assert res.returncode == 0, res.stderr
    assert "Escapes" in res.stdout and "n/a" in res.stdout
    assert "0.0%" not in res.stdout.split("Escapes", 1)[1]


def test_escapes_from_jsonl_source(tmp_path, escapes_jsonl):
    telemetry = write_jsonl(tmp_path / "runs.jsonl", [make_run(passed=True) for _ in range(4)])
    escapes = run_json(telemetry, "--escapes", str(escapes_jsonl), "--repo", "flowstate")["escapes"]
    assert escapes["configured"] is True
    assert (escapes["count"], escapes["denominator"], escapes["rate"]) == (2, 4, 0.5)
    assert escapes["malformed_lines"] == 1


def test_escapes_from_git_repo_respects_days_window(tmp_path, git_escape_repo):
    runs = [make_run(ts=f"2026-12-06T0{hour}:00:00Z", passed=True) for hour in (6, 7, 8, 9)]
    telemetry = write_jsonl(tmp_path / "runs.jsonl", runs)
    escapes = run_json(
        telemetry, "--git-repo", str(git_escape_repo), "--days", "7", "--now", "2026-12-06T12:00:00Z",
    )["escapes"]
    assert escapes["configured"] is True and escapes["source"] == "git"
    assert (escapes["count"], escapes["denominator"], escapes["rate"]) == (2, 4, 0.5)


def test_filters_env_default_text_output_and_malformed_lines(filter_telemetry):
    res = run_cli(
        "--repo", "flowstate", "--days", "7", "--now", "2026-12-06T12:00:00Z",
        env_override={"AGENT_TEST_TELEMETRY": str(filter_telemetry)},
    )
    assert res.returncode == 0 and "2 malformed" in res.stderr
    assert all(heading in res.stdout for heading in ("Speed", "Precision", "Flakes", "Escapes"))
    assert "12.5" in res.stdout and "999.0" not in res.stdout and "888.0" not in res.stdout


def test_missing_and_empty_telemetry_files_do_not_crash(tmp_path):
    missing_data = run_json(tmp_path / "missing.jsonl")
    assert missing_data["speed"]["runs"] == 0 and missing_data["escapes"]["count"] is None
    empty_path = tmp_path / "empty.jsonl"
    empty_path.write_text("", encoding="utf-8")
    empty = run_cli("--telemetry", str(empty_path))
    assert empty.returncode == 0 and "Speed" in empty.stdout and "0 runs" in empty.stdout


def test_percentile_helper_handles_single_and_interpolated_values():
    assert scorecard.percentile([], 50) is None
    assert scorecard.percentile([7.0], 95) == 7.0
    assert scorecard.percentile([10.0, 20.0, 30.0, 40.0, 50.0], 50) == 30.0
    assert scorecard.percentile([10.0, 20.0, 30.0, 40.0, 50.0], 95) == 48.0


def test_invalid_now_and_missing_escapes_file_behave_safely(tmp_path):
    telemetry = write_jsonl(tmp_path / "runs.jsonl", [make_run()])
    bad_now = run_cli("--telemetry", str(telemetry), "--now", "not-a-date")
    assert bad_now.returncode == 2 and "invalid --now" in bad_now.stderr
    escapes = run_json(telemetry, "--escapes", str(tmp_path / "absent.jsonl"))["escapes"]
    assert escapes["configured"] is False and escapes["count"] is None and escapes["rate"] is None
