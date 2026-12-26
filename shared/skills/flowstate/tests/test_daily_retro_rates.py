"""`daily-retro` 24h and 7d rates per landed PR: exact values, and unknown when a source is missing."""
from datetime import timedelta
from pathlib import Path

from _daily_retro_helpers import (  # noqa: F401  (isolate_land_home is an autouse fixture)
    NOW, REPO, _base_ledger, _iso, _pr_node, _write_verdict, _write_wake_log, isolate_land_home,
)

from flowstate_core import daily_retro


def test_metrics_compute_exact_24h_and_7d_pr_and_check_rates(tmp_path):
    verdicts_dir = tmp_path / "verdicts"
    _write_verdict(verdicts_dir, "v1", timedelta(hours=-3), "fail", ["stale-base"])
    _write_verdict(verdicts_dir, "v2", timedelta(days=-3), "fail", ["stale-base"])
    _write_verdict(verdicts_dir, "v3", timedelta(hours=-2), "pass", [])
    prs = [_pr_node(1, timedelta(hours=-6), ["SUCCESS", "FAILURE"]), _pr_node(2, timedelta(hours=-2), ["SUCCESS"]),
           _pr_node(3, timedelta(days=-2), ["TIMED_OUT"]), _pr_node(4, timedelta(days=-4), ["SUCCESS"])]
    report = daily_retro.build_report(_base_ledger(), NOW, github_prs=prs, verdicts_dir=verdicts_dir)
    w24, w7 = report["windows"]["24h"], report["windows"]["7d"]
    assert (w24["landed_prs"]["value"], w7["landed_prs"]["value"]) == (2, 4)
    assert (w24["failed_check_rate_per_landed_pr"]["value"], w7["failed_check_rate_per_landed_pr"]["value"]) == (0.5, 0.5)
    assert (w24["failed_review_rate_per_landed_pr"]["value"], w7["failed_review_rate_per_landed_pr"]["value"]) == (0.5, 0.5)


def test_metrics_compute_exact_24h_and_7d_stall_rate_and_median_unstick(tmp_path):
    data = _base_ledger()
    for name, age, minutes in (("a-1", timedelta(hours=-4), 30), ("a-2", timedelta(days=-3), 50)):
        data["attempts"][name] = {"task": name, "stage": "build", "outcome": "accepted", "expected": {"scope": REPO},
                                  "delivered": _iso(age), "closed": _iso(age + timedelta(minutes=minutes))}
    wake_log = _write_wake_log(tmp_path / "wake.log", [(timedelta(hours=-4), {
        "kind": "delivered", "scope": REPO, "session": "t3:lead-1", "attempt": "a-1", "id": "1", "minutes": 15,
    })])
    prs = [_pr_node(1, timedelta(hours=-6), ["SUCCESS"]), _pr_node(2, timedelta(hours=-2), ["SUCCESS"]),
           _pr_node(3, timedelta(days=-2), ["SUCCESS"]), _pr_node(4, timedelta(days=-4), ["SUCCESS"])]
    report = daily_retro.build_report(data, NOW, github_prs=prs, wake_log=wake_log)
    w24, w7 = report["windows"]["24h"], report["windows"]["7d"]
    assert (w24["stalls_per_landed_pr"]["value"], w7["stalls_per_landed_pr"]["value"]) == (0.5, 0.5)
    assert (w24["median_time_to_unstick_minutes"]["value"], w7["median_time_to_unstick_minutes"]["value"]) == (30.0, 40.0)


def test_unstick_median_includes_answered_acted_and_rotation_restored(tmp_path):
    data = _base_ledger()
    data["items"] = [{"id": 1, "repo": REPO, "state": "running",
                      "answered_at": _iso(timedelta(hours=-3)), "acted_at": _iso(timedelta(hours=-3, minutes=20))}]
    data["lead_rotations"]["r1"] = {
        "id": "r1", "scope": REPO, "old": "t3:lead-1",
        "created": _iso(timedelta(hours=-2)), "restored_in_place": _iso(timedelta(hours=-2, minutes=40)),
    }
    wake_log = _write_wake_log(tmp_path / "wake.log", [])
    report = daily_retro.build_report(data, NOW, offline=True, wake_log=wake_log)
    metric = report["windows"]["24h"]["median_time_to_unstick_minutes"]
    assert metric["status"] == "ok"
    assert metric["samples"] == 2
    assert metric["value"] == 30.0


def test_offline_without_github_marks_pr_rates_unknown_with_missing_record(tmp_path):
    wake_log = _write_wake_log(tmp_path / "wake.log", [])
    verdicts_dir = tmp_path / "verdicts"
    verdicts_dir.mkdir()
    report = daily_retro.build_report(_base_ledger(), NOW, offline=True, wake_log=wake_log, verdicts_dir=verdicts_dir)
    w24 = report["windows"]["24h"]
    assert w24["landed_prs"]["status"] == "unknown"
    assert "GitHub" in w24["landed_prs"]["missing"]
    assert w24["stalls_per_landed_pr"]["status"] == "unknown"
    assert w24["failed_check_rate_per_landed_pr"]["status"] == "unknown"
    assert w24["failed_review_rate_per_landed_pr"]["status"] == "unknown"


def test_missing_wake_log_and_verdicts_report_unknown_and_name_missing_records():
    prs = [_pr_node(1, timedelta(hours=-2), ["SUCCESS"])]
    report = daily_retro.build_report(
        _base_ledger(), NOW, github_prs=prs, wake_log=None, verdicts_dir=Path("/nonexistent/verdicts"))
    w24 = report["windows"]["24h"]
    assert w24["stalls_per_landed_pr"]["status"] == "unknown"
    assert "wake" in w24["stalls_per_landed_pr"]["missing"].lower()
    assert w24["median_time_to_unstick_minutes"]["status"] == "unknown"
    assert "unstick" in w24["median_time_to_unstick_minutes"]["missing"].lower()
    assert w24["failed_review_rate_per_landed_pr"]["status"] == "unknown"
    assert "verdict" in w24["failed_review_rate_per_landed_pr"]["missing"].lower()


def test_unreadable_verdict_file_makes_failed_review_rate_unknown(tmp_path):
    verdicts_dir = tmp_path / "verdicts"
    _write_verdict(verdicts_dir, "good", timedelta(hours=-2), "fail", ["bug"])
    (verdicts_dir / "broken.json").write_text("{not-json", encoding="utf-8")
    prs = [_pr_node(1, timedelta(hours=-1), ["SUCCESS"])]
    report = daily_retro.build_report(_base_ledger(), NOW, repo=REPO, github_prs=prs, verdicts_dir=verdicts_dir)
    metric = report["windows"]["24h"]["failed_review_rate_per_landed_pr"]
    assert (metric["status"], metric["value"]) == ("unknown", None)
    assert "broken.json" in metric["missing"]


def test_missing_check_rollup_reports_unknown_failed_check_rate():
    prs = [_pr_node(1, timedelta(hours=-2), None)]
    report = daily_retro.build_report(_base_ledger(), NOW, github_prs=prs)
    check = report["windows"]["24h"]["failed_check_rate_per_landed_pr"]
    assert check["status"] == "unknown"
    assert "statusCheckRollup" in check["missing"]


def test_zero_landed_prs_in_24h_reports_unknown_rate_without_dividing_by_zero(tmp_path):
    wake_log = _write_wake_log(tmp_path / "wake.log", [])
    verdicts_dir = tmp_path / "verdicts"
    verdicts_dir.mkdir()
    prs = [_pr_node(1, timedelta(days=-3), ["FAILURE"])]
    report = daily_retro.build_report(_base_ledger(), NOW, github_prs=prs, wake_log=wake_log, verdicts_dir=verdicts_dir)
    assert report["windows"]["24h"]["landed_prs"]["value"] == 0
    assert report["windows"]["24h"]["failed_check_rate_per_landed_pr"]["status"] == "unknown"
    assert "no landed PRs" in report["windows"]["24h"]["failed_check_rate_per_landed_pr"]["missing"]
    assert report["windows"]["7d"]["failed_check_rate_per_landed_pr"]["value"] == 1.0
