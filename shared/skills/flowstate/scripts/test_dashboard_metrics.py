"""Offline acceptance cases for the dashboard's data contract."""
from copy import deepcopy
from datetime import date
import json

import pytest

from flowstate_core import dashboard_metrics


MONDAY = "2026-11-30"
TUESDAY = "2026-12-01"
WEDNESDAY = "2026-12-02"


def at(hour):
    return f"{TUESDAY}T{hour:02d}:00:00Z"


def metrics(items=(), attempts=None, **options):
    defaults = dict(lead_keys=["demo", "other"], day=date.fromisoformat(TUESDAY),
                    window_start=at(0), window_end=at(10), as_of=at(12))
    ledger = {"items": list(items), "attempts": attempts or {}, "aliases": {"old-demo": "demo"}}
    return dashboard_metrics.dashboard_metrics(ledger, **(defaults | options))


def item(number, kind="story", state="landed", repo="demo", **fields):
    return dict(id=number, kind=kind, state=state, repo=repo, **fields)


def attempt(number, kind, start, end, thread=None, repo="old-demo", outcome="accepted", **fields):
    return dict(task=str(number), kind=kind, started=at(start), delivered=at(end) if end is not None else None,
                observed={"scope": repo}, expected={"scope": repo}, outcome=outcome,
                delivered_thread=f"thread:delegated-task:{thread}" if thread else "", **fields)


def goal_items():
    return [item(10, "goal"), item(11, "epic", parent=10), item(12, "epic", goal="Synthetic goal"),
            item(13, parent=11), item(13, parent=11, repo="old-demo"), item(14, parent=12),
            item(15, parent=12, state="queued"), item(16, parent=12, updated=at(5)),
            item(17, "task", parent=11), item(18, parent=11, repo="unselected")]


def test_ac_1306_1_counts_verified_distinct_story_ids_in_utc_buckets():
    result = metrics(goal_items(), landing_times={13: f"{MONDAY}T19:30:00-05:00", 14: f"{MONDAY}T09:00:00Z",
                                                  15: at(1), 17: at(2), 18: at(3)})["throughput"]
    assert result["day"]["verified_count"] == 1
    assert result["week"]["verified_count"] == 2
    assert result["week"]["start"] == MONDAY
    assert result["undated_landed_count"] == 1
    assert result["day"]["count"] is None


@pytest.mark.parametrize(("selector", "scope", "known", "unknown"), [(10, 1, 1, 0), ("Synthetic goal", 3, 1, 1)])
def test_ac_1306_1_goal_uses_linked_scope_and_dated_completions(selector, scope, known, unknown):
    result = metrics(goal_items(), goals_by_key={"demo": {"G1": selector}},
                     landing_times={13: at(1), 14: f"{MONDAY}T09:00:00Z"})["goals"]["demo"]["G1"]
    assert result["scope_count"] == scope
    assert result["points"][-1]["verified_cumulative"] == known
    assert result["undated_landed_count"] == unknown


def test_ac_1306_1_exact_past_zero_requires_observed_complete_story_evidence():
    result = metrics([item(1)], landing_times={1: at(1)},
                     day=date.fromisoformat(MONDAY))["throughput"]["day"]
    assert result == {"start": MONDAY, "end": TUESDAY, "verified_count": 0, "count": 0}


def test_ac_1306_1_conflicting_landing_dates_leave_daily_throughput_unknown():
    dates = {1: at(1), "1": f"{MONDAY}T09:00:00Z"}
    result = metrics([item(1)], landing_times=dates, day=date.fromisoformat(MONDAY))["throughput"]
    assert result["undated_landed_count"] == 1
    assert result["day"] == {"start": MONDAY, "end": TUESDAY, "verified_count": 0, "count": None}


def test_ac_1306_1_equivalent_landing_timestamps_count_once():
    dates = {1: at(1), "1": f"{MONDAY}T20:00:00-05:00"}
    result = metrics([item(1)], landing_times=dates)["throughput"]
    assert result["dated_landed_count"] == 1
    assert result["day"]["verified_count"] == 1


def test_ac_1306_2_cycle_uses_stage_unions_and_only_counts_overlaps_once():
    rows = {"b1": attempt(1, "build", 1, 4), "b2": attempt(1, "build", 2, 5),
            "r1": attempt(1, "review", 4, 7), "q1": attempt(1, "qa", 6, 8)}
    story = item(1, asked_at=at(7), answered_at=at(9), answer="synthetic")
    result = metrics([story], rows, landing_times={1: at(10)}, window_end=at(11))["cycle"]["stories"][0]
    assert result["stage_seconds"] == {"build": 14400, "review": 10800, "qa": 7200, "owner_wait": 7200}
    assert result["covered_seconds"] == 28800
    assert result["overlap_seconds"] == 10800
    assert result["residual_seconds"] == 3600


def test_ac_1306_2_cycle_without_build_keeps_elapsed_and_residual_unknown():
    story = item(1, started=at(0), updated=at(3), asked_at=at(1))
    result = metrics([story], {"review": attempt(1, "review", 2, 3)},
                     landing_times={1: at(5)})["cycle"]["stories"][0]
    assert result["elapsed_seconds"] is None
    assert result["residual_seconds"] is None
    assert result["stage_seconds"] == {"build": None, "review": 3600, "qa": None, "owner_wait": None}


def test_ac_1306_2_review_and_rework_use_delivered_verdicts_and_corrections():
    rows = {"transport": attempt(1, "review", 0, 1, outcome="limit"),
            "failed": attempt(1, "review", 1, 2), "correction": attempt(1, "build", 3, 4),
            "passed": attempt(1, "review", 4, 5), "clean": attempt(2, "review", 1, 2),
            "cancelled": attempt(3, "review", 0, 1, outcome="cancelled")}
    result = metrics([item(1), item(2), item(3)], rows, landing_times={1: at(9), 2: at(9), 3: at(9)},
                     review_verdicts={"transport": "pass", "failed": "fail", "passed": "pass",
                                      "clean": "pass", "cancelled": "pass"})["review"]
    assert result["first_pass"] == {"count": 1, "sample_count": 2, "unknown_count": 1, "rate": 0.5}
    assert result["rework"] == {"count": 1, "sample_count": 2, "unknown_count": 1, "rate": 0.5}


def test_ac_1306_2_unknown_earlier_review_does_not_turn_later_pass_into_first_pass():
    attempts = {"earlier": attempt(1, "review", 0, 1, outcome="rejected"),
                "later": attempt(1, "review", 2, 3)}
    result = metrics([item(1)], attempts, landing_times={1: at(5)},
                     review_verdicts={"later": "pass"})["review"]["first_pass"]
    assert result == {"count": 0, "sample_count": 0, "unknown_count": 1, "rate": None}


def test_ac_1306_2_reversed_review_interval_leaves_review_rates_unknown():
    rows = {"reversed": attempt(1, "review", 4, 2)}
    result = metrics([item(1)], rows, landing_times={1: at(5)},
                     review_verdicts={"reversed": "pass"})["review"]
    unknown = {"count": 0, "sample_count": 0, "unknown_count": 1, "rate": None}
    assert result == {"first_pass": unknown, "rework": unknown}


def test_ac_1306_2_parallel_review_delivery_does_not_prove_rework():
    attempts = {"earlier": attempt(1, "review", 0, 2), "parallel": attempt(1, "review", 1, 3)}
    result = metrics([item(1)], attempts, landing_times={1: at(5)},
                     review_verdicts={"earlier": "fail", "parallel": "pass"})["review"]["rework"]
    assert result == {"count": 0, "sample_count": 0, "unknown_count": 1, "rate": None}


def test_ac_1306_2_failed_build_delivery_does_not_prove_a_correction():
    attempts = {"review": attempt(1, "review", 0, 2), "failed-build": attempt(1, "build", 2, 3, outcome="failed")}
    result = metrics([item(1)], attempts, landing_times={1: at(5)},
                     review_verdicts={"review": "fail"})["review"]["rework"]
    assert result == {"count": 0, "sample_count": 0, "unknown_count": 1, "rate": None}


def test_ac_1306_2_concurrency_clips_unions_by_worker_and_partitions_by_key():
    rows = {"a": attempt(1, "build", 0, 4, "one"), "duplicate": attempt(1, "build", 0, 4, "one"),
            "b": attempt(1, "review", 3, 6, "two"), "c": attempt(2, "qa", 3, 5, "one", repo="other"),
            "local": attempt(1, "build", 2, 7), "stale": attempt(1, "build", 1, None, outcome="expired"),
            "post_window": attempt(1, "build", 7, 8, "late")}
    result = metrics(attempts=rows, window_start=at(2), window_end=at(6))["concurrency"]
    assert result["demo"] == {"average_workers": 1.25, "peak_workers": 2, "covered_seconds": 14400,
                              "worker_seconds": 18000, "sample_count": 2, "unmeasured_attempt_count": 2}
    assert result["other"]["average_workers"] == 0.5


def test_ac_1306_2_window_exposes_the_observed_denominator_and_excludes_future_delivery():
    rows = {"measured": attempt(1, "build", 0, 2, "one"), "future": attempt(1, "build", 1, 5, "two")}
    result = metrics(attempts=rows, as_of=at(4))
    assert result["window"]["requested_seconds"] == 36000
    assert result["window"]["observed_seconds"] == 14400
    assert result["concurrency"]["demo"]["average_workers"] == 0.5
    assert result["concurrency"]["demo"]["unmeasured_attempt_count"] == 1


def test_ac_1306_3_empty_and_stale_evidence_do_not_become_zero_metrics():
    stale = attempt(1, "build", 1, None, outcome="open")
    result = metrics(attempts={"stale": stale}, as_of=at(3))
    assert result["throughput"]["day"]["count"] is None
    assert result["review"]["first_pass"]["rate"] is None
    assert result["concurrency"]["demo"]["average_workers"] is None
    assert result["concurrency"]["demo"]["unmeasured_attempt_count"] == 1
    assert result["launch_blockers"] is None


def test_ac_1306_3_conflicting_or_missing_story_state_prevents_exact_counts():
    rows = [item(1), item(2), item(2, state="queued"), item(3, state=None)]
    result = metrics(rows, landing_times={1: f"{MONDAY}T09:00:00Z"}, day=date.fromisoformat(MONDAY))
    assert result["incomplete_item_count"] == 2
    assert result["throughput"]["day"]["verified_count"] == 1
    assert result["throughput"]["day"]["count"] is None


def test_ac_1306_3_selected_blocker_missing_item_id_leaves_blockers_unknown():
    blockers = [{"key": "old-demo", "category": "approval"}]
    assert metrics(launch_blockers=blockers)["launch_blockers"] is None


def test_ac_1306_3_result_is_serializable_immutable_and_omits_private_fields():
    story = item(1, title="PRIVATE-title", question="PRIVATE-question", note="PRIVATE-note")
    row = attempt(1, "review", 1, 3, report="PRIVATE-report", delivered_thread_ignored="PRIVATE-worker")
    blockers = [{"item_id": 1, "category": "approval", "key": "demo", "detail": "PRIVATE-detail"},
                {"item_id": 1, "category": "PRIVATE-category", "key": "demo"}]
    snapshot = dict(items=[story], attempts={"review": row})
    before = deepcopy(snapshot)
    result = metrics(snapshot["items"], snapshot["attempts"], launch_blockers=blockers)
    assert result["launch_blockers"] == [{"item_id": 1, "category": "approval", "key": "demo"}]
    assert "PRIVATE" not in json.dumps(result)
    assert snapshot == before
