"""Fixture-based tests for the weekly delivery report."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import delivery_metrics

SCRIPT = Path(__file__).with_name("delivery_metrics.py")
START = "2026-12-09"
END = "2026-12-16"
SHA = "a" * 40
SECOND_SHA = "b" * 40


def timestamp(day, time):
    return f"2026-12-{day:02d}T{time}:00Z"


def landed(branch, end, duration, day=9):
    return {"repo": "demo-app", "branch": branch, "landed": timestamp(day, end),
            "run_s": duration, "start": timestamp(8, "01:00")}


def failed(branch, day, end, duration, **reason):
    return {"repo": "demo-app", "branch": branch, "result": "failed",
            "finished": timestamp(day, end), "run_s": duration, **reason}


def run(sha, created, updated, conclusion, day=9):
    return {"headSha": sha, "createdAt": timestamp(day, created),
            "updatedAt": timestamp(day, updated), "conclusion": conclusion, "status": "completed",
            "jobs": [{"conclusion": conclusion, "completed_at": timestamp(day, updated)}]}


@pytest.fixture
def inputs(tmp_path):
    rows = [
        failed("same", 8, "23:59", 60), landed("same", "00:02", 60),
        failed("same", 9, "00:03", 0, reason_code="gate"), landed("same", "00:04", 60),
        failed("unlanded", 9, "00:07", 10), landed("legacy", "00:05", None),
        landed("outside", "00:00", 0, day=16), dict(landed("other", "00:05", 60), repo="other"),
    ]
    (tmp_path / "lands.jsonl").write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
    commits = [f"{SHA}\t{timestamp(9, '00:00')}", f"{SECOND_SHA}\t{timestamp(9, '00:04')}"]
    (tmp_path / "git.tsv").write_text("\n".join(commits), encoding="utf-8")
    (tmp_path / "ledger.json").write_text(json.dumps([
        {"state": "landed", "started": timestamp(8, "00:01"), "updated": timestamp(9, "00:05")},
        {"state": "running", "updated": timestamp(9, "00:06")},
    ]), encoding="utf-8")
    return tmp_path


def report(inputs, runs, end=END, workflow=None):
    (inputs / "runs.json").write_text(json.dumps(runs), encoding="utf-8")
    workflow_args = [] if workflow is None else ["--workflow", workflow]
    result = subprocess.run([sys.executable, str(SCRIPT), "--repo", "demo-app", "--start", START,
                             "--end", end, "--output-dir", str(inputs), "--fixtures", str(inputs),
                             *workflow_args],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return json.loads((inputs / "demo-app-2026-12-09.json").read_text(encoding="utf-8"))


def test_ready_uses_attempt_start_and_resets_when_branch_lands(inputs):
    data = report(inputs, [])
    assert data["lands_per_day"] == {
        "2026-12-09": 3, "2026-12-10": 0, "2026-12-11": 0, "2026-12-12": 0,
        "2026-12-13": 0, "2026-12-14": 0, "2026-12-15": 0,
    }
    assert data["ready_to_landed_seconds"] == {"samples": 2, "missing": 1, "median": 150, "p95": 240}


def test_failures_use_first_parent_commits_and_preserve_unknown_reason(inputs):
    data = report(inputs, [])
    assert data["failed_or_killed_attempts_per_landed_commit"] == {
        "total": {"count": 2, "per_commit": 1},
        "by_reason": {"gate": {"count": 1, "per_commit": .5}, "unknown": {"count": 1, "per_commit": .5}},
    }
    assert data["ledger_landed_updates"] == 1


def write_lands(inputs, *rows):
    (inputs / "lands.jsonl").write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")


def test_red_main_rate_is_per_hundred_logged_lands_not_commits(inputs):
    write_lands(inputs, landed("one", "00:02", 60), landed("two", "00:03", 60),
                landed("three", "00:04", 60), landed("four", "00:05", 60))
    runs = [run(SHA, "00:00", "00:02", "failure"), run(SECOND_SHA, "00:04", "00:05", "success")]
    assert report(inputs, runs)["red_main"]["per_100_lands"] == 25


def test_red_main_rate_is_insufficient_without_a_logged_land(inputs):
    write_lands(inputs)
    runs = [run(SHA, "00:00", "00:02", "failure"), run(SECOND_SHA, "00:04", "00:05", "success")]
    red = report(inputs, runs)["red_main"]
    assert (red["per_100_lands"], red["incidents"], red["coverage"]) == (NO_DATA, 1, "2/2")


def test_killed_attempt_is_counted_and_starts_the_ready_time(inputs):
    killed = dict(failed("cut", 9, "00:02", 120), result="killed")
    write_lands(inputs, killed, landed("cut", "00:10", 60))
    data = report(inputs, [])
    assert data["failed_or_killed_attempts_per_landed_commit"]["by_reason"] == {
        "killed": {"count": 1, "per_commit": .5}}
    assert data["ready_to_landed_seconds"]["median"] == 600


def test_hard_killed_attempt_is_counted_when_recovery_reconciled_it(inputs):
    # The row land_recovery.py appends: no finished, landed or run_s.
    write_lands(inputs, {"repo": "demo-app", "branch": "cut", "stage": "preflight",
                         "reconciled_at": "2026-12-09T00:02:00.123456+00:00", "run_id": "land-1.run",
                         "repo_id": "r", "result": "killed", "stages": {}})
    data = report(inputs, [])
    assert data["failed_or_killed_attempts_per_landed_commit"]["total"]["count"] == 1


def test_red_main_counts_incidents_and_recovers_on_next_green(inputs):
    data = report(inputs, [
        run(SHA, "00:00", "00:02", "failure"), run(SECOND_SHA, "00:04", "00:05", "timed_out"),
        run(SECOND_SHA, "00:04", "00:06", "cancelled"), run(SECOND_SHA, "00:04", "00:07", "success"),
        run("c" * 40, "00:04", "00:08", "failure"), run(SECOND_SHA, "00:04", "00:09", "failure"),
    ], end=timestamp(10, "00:00"))
    assert data["red_main"] == {
        "incidents": 2, "per_100_lands": 200 / 3, "recovered_seconds": [300], "unrecovered": 1,
        "coverage": "2/2", "recovery_unknown": 0,
        "incident_starts": [timestamp(9, "00:02"), timestamp(9, "00:09")],
        "carry_in": {"incidents": 0, "state": None},
    }


def test_carry_in_red_does_not_start_a_new_incident(inputs):
    data = report(inputs, [
        run(SHA, "23:57", "23:59", "failure", day=8),
        run(SECOND_SHA, "00:01", "00:02", "failure"),
        run(SECOND_SHA, "00:01", "00:03", "success"),
        run(SECOND_SHA, "23:59", "23:59", "failure", day=16),
    ])
    assert data["red_main"] == {
        "incidents": 0, "per_100_lands": 0, "recovered_seconds": [], "unrecovered": 0,
        "coverage": "2/2", "recovery_unknown": 0, "incident_starts": [],
        "carry_in": {"incidents": 1, "state": "recovered"},
    }


def test_ci_coverage_exposes_cancelled_and_unobserved_commits(inputs):
    data = report(inputs, [
        run(SHA, "00:00", "00:02", "cancelled"),
        run("c" * 40, "00:04", "00:05", "success"),
        run(SECOND_SHA, "23:59", "23:59", "success", day=16),
    ])
    assert data["check_coverage"] == {
        "commits_with_completed_check": 0, "commits_without_completed_check": 2,
        "completed_conclusions": {"cancelled": 1},
    }
    assert data["red_main"]["coverage"] == "0/2"
    assert data["red_main"]["per_100_lands"] == "insufficient data"


NO_DATA = "insufficient data"


@pytest.mark.parametrize("conclusion", ["cancelled", "skipped"])
def test_commit_with_only_unrun_jobs_is_not_covered(inputs, conclusion):
    data = report(inputs, [run(SHA, "00:00", "00:02", conclusion),
                           run(SECOND_SHA, "00:04", "00:05", "success")])
    assert data["red_main"]["coverage"] == "1/2"
    assert data["check_coverage"]["commits_with_completed_check"] == 1


@pytest.mark.parametrize("runs", [[], [run(SHA, "00:00", "00:02", "cancelled")]])
def test_zero_observed_runs_print_no_numbers(inputs, runs):
    assert report(inputs, runs)["red_main"] == {
        "incidents": NO_DATA, "per_100_lands": NO_DATA, "coverage": "0/2",
        "recovered_seconds": NO_DATA, "unrecovered": NO_DATA,
        "recovery_unknown": NO_DATA, "incident_starts": NO_DATA, "carry_in": NO_DATA,
    }


def test_low_coverage_labels_observed_values_as_partial(inputs):
    runs = [run(SHA, "00:00", "00:02", "failure")]
    red = report(inputs, runs, end=timestamp(10, "00:00"))["red_main"]
    assert red == {
        "incidents": NO_DATA, "per_100_lands": NO_DATA, "coverage": "1/2",
        "recovered_seconds": NO_DATA, "unrecovered": NO_DATA,
        "recovery_unknown": NO_DATA, "incident_starts": NO_DATA, "carry_in": NO_DATA,
        "partial_observed": {"incidents": 1, "recovered_seconds": [], "unrecovered": 1,
                             "recovery_unknown": 0, "incident_starts": [timestamp(9, "00:02")],
                             "carry_in": {"incidents": 0, "state": None}},
    }


def test_carried_red_ends_at_unobserved_stretch_and_next_failure_is_new(inputs):
    red = report(inputs, [
        run(SHA, "23:00", "23:14", "failure", day=8),
        run(SHA, "11:00", "11:25", "failure", day=14),
        run(SECOND_SHA, "12:00", "12:06", "success", day=14),
    ])["red_main"]
    assert red["incident_starts"] == [timestamp(14, "11:25")]
    assert (red["recovered_seconds"], red["unrecovered"]) == ([2460], 0)
    assert red["carry_in"] == {"incidents": 1, "state": "recovery_unknown"}


def test_in_window_red_before_unobserved_stretch_is_recovery_unknown(inputs):
    red = report(inputs, [
        run(SHA, "00:00", "00:02", "failure"),
        run(SECOND_SHA, "00:00", "00:30", "success", day=11),
    ])["red_main"]
    assert (red["incidents"], red["recovery_unknown"]) == (1, 1)
    assert (red["recovered_seconds"], red["unrecovered"]) == ([], 0)


def test_one_day_between_runs_still_carries_red(inputs):
    red = report(inputs, [
        run(SHA, "00:00", "00:02", "failure"),
        run(SECOND_SHA, "00:02", "00:02", "success", day=10),
    ])["red_main"]
    assert (red["recovered_seconds"], red["recovery_unknown"]) == ([86400], 0)


def test_run_with_only_skipped_jobs_does_not_recover_red(inputs):
    skipped = run(SECOND_SHA, "00:04", "00:05", "success")
    skipped["jobs"] = [{"conclusion": "skipped", "completed_at": timestamp(9, "00:05")}]
    runs = [run(SHA, "00:00", "00:02", "failure"), skipped]
    red = report(inputs, runs, end=timestamp(10, "00:00"))["red_main"]
    assert red["partial_observed"]["unrecovered"] == 1


def jobs(*results):
    return [{"conclusion": conclusion, "completed_at": timestamp(day, time)}
            for conclusion, day, time in results]


def observed(red):
    return red.get("partial_observed", red)


def test_result_after_the_cutoff_cannot_bridge_a_gap(inputs):
    pending = run(SECOND_SHA, "23:00", "23:00", "success")
    pending["jobs"] = jobs(("success", 11, "00:00"))
    runs = [run(SHA, "00:00", "00:02", "failure"), pending,
            run(SHA, "23:00", "23:00", "failure", day=10)]
    red = observed(report(inputs, runs, end=timestamp(11, "00:00"))["red_main"])
    assert red["incident_starts"] == [timestamp(9, "00:02"), timestamp(10, "23:00")]
    assert (red["recovery_unknown"], red["unrecovered"]) == (1, 1)


@pytest.mark.parametrize("end, unrecovered, unknown", [
    (timestamp(10, "00:02"), 1, 0),
    (timestamp(10, "00:03"), 0, 1),
    (timestamp(11, "00:00"), 0, 1),
])
def test_silence_past_one_day_before_the_window_end_is_recovery_unknown(
        inputs, end, unrecovered, unknown):
    runs = [run(SHA, "00:00", "00:02", "failure")]
    red = observed(report(inputs, runs, end=end)["red_main"])
    assert (red["unrecovered"], red["recovery_unknown"]) == (unrecovered, unknown)


@pytest.mark.parametrize("between", [[], [run(SECOND_SHA, "01:00", "01:01", "failure")]])
def test_failed_jobs_far_apart_in_one_run_are_one_incident(inputs, between):
    slow = run(SHA, "00:00", "00:02", "failure")
    slow["jobs"] = jobs(("failure", 9, "00:02"), ("failure", 10, "20:02"))
    data = report(inputs, [slow, *between], end=timestamp(11, "00:00"))
    red = observed(data["red_main"])
    assert (red["incidents"], red["unrecovered"], red["recovery_unknown"]) == (1, 1, 0)


def test_carry_in_still_red_at_the_cutoff_is_reported(inputs):
    runs = [run(SHA, "23:00", "23:59", "failure", day=8),
            run(SECOND_SHA, "00:01", "00:02", "failure")]
    red = observed(report(inputs, runs, end=timestamp(10, "00:00"))["red_main"])
    assert (red["incidents"], red["unrecovered"]) == (0, 0)
    assert red["carry_in"] == {"incidents": 1, "state": "unrecovered"}


def test_carry_in_is_visible_when_no_window_commit_was_checked(inputs):
    old = "c" * 40
    commits = [f"{old}\t{timestamp(8, '22:00')}", f"{SHA}\t{timestamp(9, '00:00')}"]
    (inputs / "git.tsv").write_text("\n".join(commits), encoding="utf-8")
    runs = [run(old, "23:00", "23:59", "failure", day=8)]
    red = report(inputs, runs, end=timestamp(9, "12:00"))["red_main"]
    assert red["partial_observed"]["carry_in"] == {"incidents": 1, "state": "unrecovered"}


@pytest.mark.parametrize("day, time, carried", [(8, "00:00", 1), (7, "23:59", 0)])
def test_red_silent_over_a_day_at_the_window_start_is_not_carried(inputs, day, time, carried):
    runs = [run(SHA, time, time, "failure", day=day),
            run(SECOND_SHA, "00:04", "00:05", "success")]
    red = observed(report(inputs, runs)["red_main"])
    assert red["carry_in"]["incidents"] == carried


def test_run_created_at_the_cutoff_is_not_counted_as_returned(inputs):
    runs = [run(SHA, "00:00", "00:02", "success"),
            run(SECOND_SHA, "00:00", "00:02", "success", day=16)]
    assert report(inputs, runs)["check_runs_returned"] == 1


def attempt(number, *results):
    return [{**job, "run_attempt": number} for job in jobs(*results)]


def rerun(sha, updated, conclusion, *attempts):
    return {**run(sha, "00:00", "00:00", conclusion), "attempt": len(attempts), "updatedAt": updated,
            "jobs": [job for found in attempts for job in found]}


def saved(inputs):
    return (inputs / "demo-app-2026-12-09.json").read_text(encoding="utf-8")


def test_saved_closed_week_ignores_later_reruns(inputs):
    report(inputs, [run(SHA, "00:00", "00:02", "failure"),
                    run(SECOND_SHA, "00:04", "00:05", "success")])
    first = saved(inputs)
    report(inputs, [])
    assert saved(inputs) == first


def test_saved_week_is_not_replaced_by_a_different_window(inputs):
    report(inputs, [])
    with pytest.raises(AssertionError, match="already saved with end"):
        report(inputs, [], end=timestamp(15, "00:00"))


def test_saved_week_rejects_a_different_workflow(inputs):
    report(inputs, [])
    first = saved(inputs)
    with pytest.raises(AssertionError, match=r"already saved with workflow check\.yml"):
        report(inputs, [], workflow="platform.yml")
    assert saved(inputs) == first


def test_saved_legacy_week_rejects_an_unverifiable_workflow(inputs):
    report(inputs, [])
    snapshot = json.loads(saved(inputs))
    snapshot.pop("workflow", None)
    first = json.dumps(snapshot)
    (inputs / "demo-app-2026-12-09.json").write_text(first, encoding="utf-8")
    with pytest.raises(AssertionError, match="saved without a workflow"):
        report(inputs, [])
    assert saved(inputs) == first


def test_week_that_has_not_reached_its_cutoff_is_recomputed(inputs):
    report(inputs, [run(SHA, "00:00", "00:02", "success")], end="2999-01-01")
    data = report(inputs, [], end="2999-01-01")
    assert data["red_main"]["coverage"] == "0/2"


def test_rerun_after_cutoff_uses_the_attempt_completed_by_then(inputs):
    green = rerun(SECOND_SHA, timestamp(20, "00:00"), "cancelled",
                  attempt(1, ("success", 9, "00:05")), attempt(2, ("cancelled", 20, "00:00")))
    red = observed(report(inputs, [run(SHA, "00:00", "00:02", "failure"), green])["red_main"])
    assert red["recovered_seconds"] == [180]
    assert json.loads(saved(inputs))["red_main"]["coverage"] == "2/2"


@pytest.mark.parametrize("updated, status, coverage, rate, incidents", [
    ("2026-12-16T00:05:00Z", "completed", "3/5", "insufficient data", 0),
    ("2026-12-15T23:59:00Z", "in_progress", "3/5", "insufficient data", 0),
    ("2026-12-15T23:59:00Z", "completed", "4/5", 100 / 3, 1),
])
def test_cutoff_counts_only_completed_attempts(inputs, updated, status, coverage, rate, incidents):
    shas = [letter * 40 for letter in "abcde"]
    commits = [f"{sha}\t{timestamp(9, '00:00')}" for sha in shas]
    (inputs / "git.tsv").write_text("\n".join(commits), encoding="utf-8")
    runs = [run(sha, "00:00", "00:02", "success") for sha in shas[:3]]
    late = run(shas[3], "23:50", "23:59", "cancelled", day=15)
    runs.append(dict(late, updatedAt=updated, status=status, jobs=jobs(("failure", 15, "23:58"))))
    red = report(inputs, runs)["red_main"]
    assert (red["coverage"], red["per_100_lands"], observed(red)["incidents"]) == (
        coverage, rate, incidents)


def test_late_rerun_does_not_span_the_gap_or_swallow_a_newer_failure(inputs):
    copied = ("success", 9, "00:01")
    old = rerun(SHA, timestamp(13, "00:00"), "failure",
                attempt(1, copied, ("failure", 9, "00:02")),
                attempt(2, copied, ("failure", 13, "00:00")))
    newer = run(SECOND_SHA, "00:00", "00:02", "failure", day=11)
    red = observed(report(inputs, [old, newer], end=timestamp(13, "12:00"))["red_main"])
    assert red["incident_starts"] == [timestamp(9, "00:02"), timestamp(11, "00:02")]
    assert (red["recovery_unknown"], red["unrecovered"]) == (2, 0)


def test_missing_earlier_attempt_makes_the_run_history_unavailable(inputs):
    lost = rerun(SHA, timestamp(9, "00:09"), "success", [], attempt(2, ("success", 9, "00:09")))
    data = report(inputs, [{**lost, "databaseId": 7}])
    assert data["history_unavailable"] == [7]
    assert data["red_main"]["coverage"] == "0/2"


@pytest.mark.parametrize("name, result", [("lane", "success"), ("game", "cancelled"),
                                          ("game", "timed_out")])
def test_only_suite_jobs_with_success_or_failure_give_coverage(inputs, name, result):
    picked = run(SHA, "00:00", "00:02", "cancelled")
    picked["jobs"] = [{"name": name, "conclusion": result, "completed_at": timestamp(9, "00:02")}]
    assert report(inputs, [picked])["red_main"]["coverage"] == "0/2"


def test_commit_is_bucketed_by_push_time_and_commit_date_fallback_is_labelled(inputs):
    commits = [f"{SECOND_SHA}\t{timestamp(9, '00:04')}", f"{SHA}\t{timestamp(8, '23:58')}"]
    (inputs / "git.tsv").write_text("\n".join(commits), encoding="utf-8")
    push = f"{SHA}\torigin/main@{{{timestamp(9, '00:01')}}}\tupdate by push"
    (inputs / "reflog.tsv").write_text(push, encoding="utf-8")
    data = report(inputs, [])
    assert data["first_parent_commits"] == 2
    assert data["commit_times"] == {"push": 1, "commit_date_fallback": 1}


def fake_commands(*args):  # shape: allow the injected fake for every external command
    """git log, git reflog and the ledger answer; gh has no such workflow."""
    if args[0] == "gh":
        raise ValueError("gh exited 1: HTTP 404: workflow platform.yml not found on the default branch")
    if args[0] != "git":
        return "[]"
    return f"{SHA}\t{timestamp(9, '00:00')}" if "log" in args else ""


@pytest.fixture
def old_commit_pushed_in_window(tmp_path):
    def git(*args, date="2026-11-28T12:00:00Z"):
        env = dict(os.environ, GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=Metrics Test", "-c",
                        "user.email=metrics@example.test", "-c", "commit.gpgsign=false",
                        "-c", "core.hooksPath=/dev/null", *args], env=env, check=True)

    git("init", "--quiet")
    git("commit", "--quiet", "--allow-empty", "-m", "Previous tip")
    git("update-ref", "--create-reflog", "refs/remotes/origin/main", "HEAD")
    git("commit", "--quiet", "--allow-empty", "-m", "Delayed land")
    git("update-ref", "-m", "update by push", "refs/remotes/origin/main", "HEAD",
        date=timestamp(9, "12:00"))
    (tmp_path / "lands.jsonl").write_text("", encoding="utf-8")
    return tmp_path


def test_live_collection_counts_old_commit_by_push_time(old_commit_pushed_in_window, monkeypatch):
    def commands(*args):
        return read_command(*args) if args[0] == "git" else fake_commands(*args)

    checkout = old_commit_pushed_in_window
    read_command = delivery_metrics.read_command
    monkeypatch.setattr(delivery_metrics, "read_command", commands)
    monkeypatch.setattr(sys, "argv", [
        "delivery_metrics", "--repo", "demo-app", "--start", START, "--end", END,
        "--checkout", str(checkout), "--github-repo", "o/r", "--workflow", "platform.yml",
        "--output-dir", str(checkout), "--lands-log", str(checkout / "lands.jsonl")])
    delivery_metrics.main()
    data = json.loads(saved(checkout))
    assert (data["first_parent_commits"], data["commit_times"]) == (
        1, {"push": 1, "commit_date_fallback": 0})


def test_absent_workflow_prints_no_ci_data_and_the_rest_of_the_report(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("delivery_metrics", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "read_command", fake_commands)
    (tmp_path / "lands.jsonl").write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [
        "delivery_metrics", "--repo", "demo-app", "--start", START, "--end", END, "--checkout", "x",
        "--github-repo", "o/r", "--workflow", "platform.yml", "--output-dir", str(tmp_path),
        "--lands-log", str(tmp_path / "lands.jsonl")])
    module.main()
    data = json.loads(saved(tmp_path))
    assert (data["red_main"], data["first_parent_commits"]) == ("no CI data", 1)


# Selected fields from demo-app check.yml runs 49837061454 and 49848716162.
DEMO_INCIDENT = [
    {"headSha": "fbe5550e2b1d9e3955b906e57a3c1aec13d3480a", "createdAt": "2026-12-16T15:46:19Z",
     "updatedAt": "2026-12-16T15:54:02Z", "conclusion": "cancelled", "status": "completed",
     "jobs": [{"name": "game", "conclusion": "failure", "completed_at": "2026-12-16T15:47:28Z"},
              {"name": "red-main", "conclusion": "cancelled", "completed_at": "2026-12-16T15:54:01Z"}]},
    {"headSha": "4921711ac5d70622edb66077d25f251c0205644b", "createdAt": "2026-12-16T16:38:49Z",
     "updatedAt": "2026-12-16T16:43:00Z", "conclusion": "success", "status": "completed",
     "jobs": [{"name": "game", "conclusion": "success"}]},
]


def test_cancelled_demo_app_run_opens_incident_until_fix_passes(inputs):
    commits = ["fbe5550e2b1d9e3955b906e57a3c1aec13d3480a\t2026-12-16T15:46:08Z",
               "4921711ac5d70622edb66077d25f251c0205644b\t2026-12-16T16:36:22Z"]
    (inputs / "git.tsv").write_text("\n".join(commits), encoding="utf-8")
    red = report(inputs, DEMO_INCIDENT, end="2026-12-16T16:59:31Z")["red_main"]
    assert red["incidents"] == 1
    assert red["recovered_seconds"] == [3332]
