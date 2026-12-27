"""`daily-retro` stall counting: each stall once, and unknown when observations are missing."""
from datetime import timedelta
from pathlib import Path

import pytest

from _daily_retro_helpers import (  # noqa: F401  (isolate_land_home is an autouse fixture)
    NOW, REPO, _base_ledger, _iso, _pr_node, _write_wake_log, isolate_land_home,
)

from flowstate_core import daily_retro, daily_retro_sources as sources


def _delivered(age: timedelta, minutes: int) -> dict:
    return {"task": "1", "stage": "build", "outcome": "accepted", "expected": {"scope": REPO},
            "delivered": _iso(age), "closed": _iso(age + timedelta(minutes=minutes))}


def _window(data, wake_log) -> dict:
    prs = [_pr_node(1, timedelta(hours=-5), ["SUCCESS"]), _pr_node(2, timedelta(hours=-1), ["SUCCESS"])]
    report = daily_retro.build_report(data, NOW, repo=REPO, github_prs=prs, wake_log=wake_log)
    return report["windows"]["24h"]


@pytest.fixture
def sent_note(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[4] / "scripts"))
    import coordinator_idle_wake as wake

    monkeypatch.setattr(wake, "send_wake", lambda recipient, text: ("sent", ""))
    row = {"kind": "idle", "scope": REPO, "session": "t3:lead", "queued": 1, "items": []}
    due = {"stall": [(row, "t3:orch")]}

    def send(role, age):
        return wake.send_claimed(tmp_path / "state.json", {}, role, "t3:thread-1", due, _iso(age))[1]

    return send


@pytest.mark.parametrize("window", ["24h", "7d"])
def test_successful_sends_leave_wake_evidence_and_stall_metrics_unchanged(tmp_path, sent_note, window):
    path = _write_wake_log(tmp_path / "wake.log", [])
    before = sources.read_wake_log(path)
    notes = [sent_note("orchestrator", timedelta(hours=-2)), sent_note("ea", timedelta(days=-3))]
    _write_wake_log(path, [], extra_lines=notes)
    assert sources.read_wake_log(path) == before
    data = _base_ledger()
    data["attempts"]["a-1"] = _delivered(timedelta(hours=-4), 30)
    prs = [_pr_node(1, timedelta(hours=-1), ["SUCCESS"])]
    report = daily_retro.build_report(data, NOW, repo=REPO, github_prs=prs, wake_log=path)
    metrics = report["windows"][window]
    assert metrics["stalls_per_landed_pr"]["value"] == 1.0
    assert metrics["median_time_to_unstick_minutes"]["value"] == 30


@pytest.mark.parametrize("since, silent, age, issue", [
    (-1420, (0, 0), -1440, sources.MISSING_WAKE_COVERAGE),
    (-1440, (-120, -40), -80, sources.MISSING_WAKE_GAP),
])
def test_send_cannot_supply_missing_detector_history(tmp_path, sent_note, since, silent, age, issue):
    path = _write_wake_log(tmp_path / "wake.log", [], since=timedelta(minutes=since),
                           silent=tuple(timedelta(minutes=m) for m in silent),
                           extra_lines=[sent_note("ea", timedelta(minutes=age))])
    assert sources.wake_window_issue(sources.read_wake_log(path), NOW - timedelta(days=1), NOW) == issue


@pytest.mark.parametrize("body", [
    "wake-sent: lead t3:id rows=1", "wake-sent: ea t3: rows=1", "wake-sent: ea id rows=1",
    "wake-sent: ea t3:id rows=0", "wake-sent: ea t3:id rows=-1", "wake-sent: ea t3:id rows=1 extra",
    "wake-uncertain: ea t3:id rows=1", "wake-failed: ea t3:id rows=1",
])
def test_invalid_send_still_marks_window_unknown(tmp_path, sent_note, body):
    notes = [sent_note("ea", timedelta(hours=-3)), f"{_iso(timedelta(hours=-2))} {body}"]
    path = _write_wake_log(tmp_path / "wake.log", [], extra_lines=notes)
    log = sources.read_wake_log(path)
    assert log.malformed == [NOW - timedelta(hours=2)]
    assert sources.wake_window_issue(log, NOW - timedelta(days=1), NOW) == sources.MISSING_WAKE_MALFORMED


@pytest.mark.parametrize("bad_line", [
    f"{_iso(timedelta(hours=-2))} lookup-unavailable: idle-check exited 1",
    f"{_iso(timedelta(hours=-2))} ledger-observation (not a confirmed missed delivery): {{not-json",
    "corrupted line without timestamp",
], ids=["failed-lookup", "malformed-payload", "no-timestamp"])
def test_wake_log_failed_lookup_and_malformed_line_report_unknown_stalls_and_median(tmp_path, bad_line):
    data = _base_ledger()
    data["attempts"]["a-1"] = _delivered(timedelta(hours=-4), 30)
    w24 = _window(data, _write_wake_log(tmp_path / "wake.log", [], extra_lines=[bad_line]))
    assert (w24["stalls_per_landed_pr"]["status"], w24["stalls_per_landed_pr"]["value"]) == ("unknown", None)
    median = w24["median_time_to_unstick_minutes"]
    assert (median["status"], median["value"]) == ("unknown", None)


def test_median_is_unknown_without_a_wake_log_even_with_ledger_samples():
    data = _base_ledger()
    data["attempts"]["a-1"] = _delivered(timedelta(hours=-4), 30)
    median = _window(data, None)["median_time_to_unstick_minutes"]
    assert (median["status"], median["value"]) == ("unknown", None)


def test_median_is_unknown_when_a_counted_stall_has_no_unstick_time(tmp_path):
    data = _base_ledger()
    data["attempts"]["a-1"] = _delivered(timedelta(hours=-4), 30)
    data["attempts"]["a-exp"] = {"task": "2", "stage": "build", "outcome": "expired", "expected": {"scope": REPO},
                                 "closed": _iso(timedelta(hours=-1))}
    w24 = _window(data, _write_wake_log(tmp_path / "wake.log", []))
    assert w24["stalls_per_landed_pr"]["stalls"] == 2
    median = w24["median_time_to_unstick_minutes"]
    assert (median["status"], median["value"]) == ("unknown", None)


def test_wake_log_that_starts_inside_the_window_reports_unknown_stalls(tmp_path):
    wake_log = _write_wake_log(tmp_path / "wake.log", [], since=timedelta(hours=-3))
    stalls = _window(_base_ledger(), wake_log)["stalls_per_landed_pr"]
    assert (stalls["status"], stalls["value"]) == ("unknown", None)


@pytest.mark.parametrize("silent", [
    (timedelta(hours=-3), timedelta(0)),
    (timedelta(hours=-12), timedelta(hours=-10, minutes=-40)),
], ids=["detector-stopped", "gap-of-80-minutes"])
def test_stretch_without_a_detector_run_reports_unknown_stalls(tmp_path, silent):
    wake_log = _write_wake_log(tmp_path / "wake.log", [], silent=silent)
    stalls = _window(_base_ledger(), wake_log)["stalls_per_landed_pr"]
    assert (stalls["status"], stalls["value"]) == ("unknown", None)


def test_two_missed_detector_runs_keep_stalls_counted(tmp_path):
    wake_log = _write_wake_log(tmp_path / "wake.log", [], silent=(timedelta(hours=-12), timedelta(hours=-11)))
    stalls = _window(_base_ledger(), wake_log)["stalls_per_landed_pr"]
    assert (stalls["status"], stalls["value"]) == ("ok", 0.0)


def test_send_mode_lines_written_before_the_first_stamped_line_are_ignored(tmp_path):
    wake_log = _write_wake_log(tmp_path / "wake.log", [])
    earlier = "no actionable rows\nOrchestrator webhook returned HTTP 409\n"
    wake_log.write_text(earlier + wake_log.read_text(encoding="utf-8"), encoding="utf-8")
    stalls = _window(_base_ledger(), wake_log)["stalls_per_landed_pr"]
    assert (stalls["status"], stalls["value"]) == ("ok", 0.0)


def test_older_failed_wake_lookup_marks_7d_unknown_and_keeps_24h_ok(tmp_path):
    wake_log = _write_wake_log(tmp_path / "wake.log", [],
                               extra_lines=[f"{_iso(timedelta(days=-3))} lookup-unavailable: ledger missing"])
    prs = [_pr_node(1, timedelta(hours=-2), ["SUCCESS"]), _pr_node(2, timedelta(days=-2), ["SUCCESS"])]
    report = daily_retro.build_report(_base_ledger(), NOW, repo=REPO, github_prs=prs, wake_log=wake_log)
    assert report["windows"]["24h"]["stalls_per_landed_pr"]["status"] == "ok"
    assert report["windows"]["24h"]["stalls_per_landed_pr"]["value"] == 0.0
    assert report["windows"]["7d"]["stalls_per_landed_pr"]["status"] == "unknown"


def test_stall_counted_once_and_same_way_in_rate_and_median(tmp_path):
    data = _base_ledger()
    data["attempts"]["a-1"] = _delivered(timedelta(hours=-4), 30)
    data["attempts"]["a-2"] = _delivered(timedelta(hours=-2), 50)
    obs = {"kind": "delivered", "scope": REPO, "session": "t3:lead-1", "attempt": "a-1", "id": "1", "minutes": 15}
    wake_log = _write_wake_log(tmp_path / "wake.log", [
        (timedelta(hours=-4), obs), (timedelta(hours=-3, minutes=-45), obs), (timedelta(hours=-3, minutes=-30), obs)])
    w24 = _window(data, wake_log)
    assert (w24["stalls_per_landed_pr"]["stalls"], w24["stalls_per_landed_pr"]["value"]) == (2, 1.0)
    assert (w24["median_time_to_unstick_minutes"]["samples"], w24["median_time_to_unstick_minutes"]["value"]) == (2, 40.0)


def test_expired_attempt_also_logged_in_wake_log_counts_once(tmp_path):
    data = _base_ledger()
    data["attempts"]["a-exp"] = {"task": "1", "stage": "build", "outcome": "expired", "expected": {"scope": REPO},
                                 "started": _iso(timedelta(hours=-5)), "closed": _iso(timedelta(hours=-1))}
    wake_log = _write_wake_log(tmp_path / "wake.log", [(timedelta(hours=-2), {
        "kind": "delivered", "scope": REPO, "session": "t3:lead-1", "attempt": "a-exp", "id": "1", "minutes": 20,
    })])
    stalls = _window(data, wake_log)["stalls_per_landed_pr"]
    assert (stalls["stalls"], stalls["value"]) == (1, 0.5)
