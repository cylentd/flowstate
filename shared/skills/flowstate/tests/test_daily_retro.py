"""`flowstate.py daily-retro` detections, P1 promotion flags, human table and CLI."""
from datetime import timedelta
import json
import subprocess
import sys

from _fresh_helpers import sandbox_env
from _daily_retro_helpers import (  # noqa: F401  (isolate_land_home is an autouse fixture)
    CLI, NOW, REPO, _base_ledger, _iso, _pr_node, _write_verdict, _write_wake_log, isolate_land_home,
)

from flowstate_core import daily_retro, daily_retro_format


def test_stalled_threads_lists_idle_answer_unsettled_and_stuck():
    data = _base_ledger()
    data["items"] = [
        {"id": 1, "repo": REPO, "title": "Queued task", "state": "queued", "priority": 1},
        {"id": 2, "repo": REPO, "title": "Answered ask", "state": "queued", "priority": 2,
         "question": "Pick one?", "answer": "A", "answered_via": "page",
         "answered_at": _iso(timedelta(minutes=-25)), "updated": _iso(timedelta(minutes=-25))},
        {"id": 3, "repo": REPO, "title": "Blocked task", "state": "blocked", "priority": 2,
         "note": "blocked on input from user", "updated": _iso(timedelta(minutes=-50))},
    ]
    data["settled"]["t3:lead-old"] = {"scope": REPO, "settled": _iso(timedelta(minutes=-30))}
    report = daily_retro.build_report(data, NOW, offline=True)
    kinds = {row["kind"] for row in report["stalled_threads"]}
    assert kinds == {"idle", "answer", "unsettled", "stuck"}


def test_stalled_workers_lists_delivered_unclosed_and_long_open_only():
    data = _base_ledger()
    data["attempts"] = {
        "a-delivered": {"task": "1", "stage": "build", "outcome": "open", "expected": {"scope": REPO},
                        "started": _iso(timedelta(hours=-2)), "delivered": _iso(timedelta(minutes=-20))},
        "a-dead": {"task": "2", "stage": "build", "outcome": "open", "expected": {"scope": REPO},
                   "started": _iso(timedelta(hours=-5)), "provider": "codex", "model": "gpt-5"},
        "a-fresh": {"task": "3", "stage": "review", "outcome": "open", "expected": {"scope": REPO},
                    "started": _iso(timedelta(minutes=-30))},
    }
    report = daily_retro.build_report(data, NOW, offline=True)
    found = {(row["kind"], row["attempt"]) for row in report["stalled_workers"]}
    assert found == {("delivered", "a-delivered"), ("stalled_worker", "a-dead")}


def test_missed_rotation_wakes_lists_lead_and_coordinator_rotations():
    data = _base_ledger()
    data["lead_rotations"]["rot-lead-1"] = {
        "id": "rot-lead-1", "scope": REPO, "old": "t3:lead-1", "created": _iso(timedelta(minutes=-15)),
    }
    data["coordinator_rotations"]["rot-orch-1"] = {
        "id": "rot-orch-1", "project": "proj-1", "status": "prepared", "old": "t3:orch-1",
        "created": _iso(timedelta(minutes=-20)),
    }
    report = daily_retro.build_report(data, NOW, offline=True)
    found = {(row["kind"], row["id"]) for row in report["missed_rotation_wakes"]}
    assert found == {("rotation", "rot-lead-1"), ("coordinator_rotation", "rot-orch-1")}


def test_p1_promotion_flags_root_causes_seen_twice_in_7d_and_ignores_older_or_single(tmp_path):
    data = _base_ledger()
    for name, reason, days in (("a1", "quota wall", -1), ("a2", "quota wall", -2), ("a-old", "old-bug", -10)):
        data["attempts"][name] = {"task": name, "stage": "build", "outcome": "failed", "reason": reason,
                                  "expected": {"scope": REPO}, "closed": _iso(timedelta(days=days))}
    verdicts_dir = tmp_path / "verdicts"
    _write_verdict(verdicts_dir, "v1", timedelta(days=-1), "fail", ["missing-test", "one-off"])
    _write_verdict(verdicts_dir, "v2", timedelta(days=-4), "fail", ["missing-test"])
    report = daily_retro.build_report(data, NOW, offline=True, verdicts_dir=verdicts_dir)
    flagged = {row["root_cause"]: (row["count"], row["suggested_priority"]) for row in report["p1_promotion_flags"]}
    assert flagged == {"attempt:quota wall": (2, None), "review:missing-test": (2, None)}
    assert [row["action"] for row in report["p1_promotion_flags"]] == ["triage", "triage"]
    assert "PNone" not in daily_retro_format.format_report(report)


def test_p1_promotion_flags_incidents_and_wake_stalls(tmp_path):
    data = _base_ledger()
    data["incidents"] = {
        "inc-1": {"event_at": _iso(timedelta(days=-1)), "owning_issue": 42, "project": REPO, "impact": "stall A"},
        "inc-2": {"event_at": _iso(timedelta(days=-2)), "owning_issue": 42, "project": REPO, "impact": "stall B"},
    }
    wake_log = _write_wake_log(tmp_path / "wake.log", [
        (timedelta(hours=-4), {"kind": "rotation", "scope": REPO, "session": "t3:lead-1", "id": "r1", "minutes": 8}),
        (timedelta(days=-2), {"kind": "rotation", "scope": REPO, "session": "t3:lead-1", "id": "r2", "minutes": 12}),
    ])
    report = daily_retro.build_report(data, NOW, offline=True, wake_log=wake_log)
    flagged = {row["root_cause"]: row["count"] for row in report["p1_promotion_flags"]}
    assert flagged == {"incident:issue-42": 2, "stall:rotation": 2}
    assert [(r["action"], r["independent_count"]) for r in report["p1_promotion_flags"]] == [
        ("promote-to-p1", 2), ("triage", None)]


def test_linked_retries_and_unknown_attempt_remain_observations():
    data = _base_ledger()
    failed = {"closed": _iso(timedelta(hours=-1)), "expected": {"scope": REPO}, "stage": "build",
              "outcome": "failed", "switch_cause": "limit"}
    data["attempts"] = {"a": dict(failed, task="fix"), "b": dict(failed, task="fix"), "c": failed}
    data["incidents"] = {"one": {"event_at": failed["closed"], "owning_issue": 42, "project": REPO,
                                  "affected_ids": ["a", "a", "b"], "history": [{"affected_ids": ["a"]}]}}
    report = daily_retro.build_report(data, NOW, offline=True)
    row, = report["p1_promotion_flags"]
    assert (row["count"], row["suggested_priority"], row["action"]) == (3, None, "triage")
    assert row["examples"] == ["a (failed) fix/build", "b (failed) fix/build", "c (failed)"]
    assert (row["linked_count"], row["linked_groups"], row["unattributed_count"]) == (2, 1, 1)
    assert "2 linked / 1 group / 1 unknown" in daily_retro_format.format_report(report)


def test_attempt_links_require_current_exact_ids_and_project_without_exporting_paths():
    data = _base_ledger()
    project = "/private/demo-app/.git"
    failed = {"closed": _iso(timedelta(hours=-1)), "expected": {"scope": REPO, "repo": project},
              "outcome": "failed", "reason": "limit", "task": "42"}
    data["attempts"] = dict.fromkeys(["a", "b", "c", "d", "42"], failed)
    event = {"event_at": failed["closed"], "owning_issue": 42, "project": project, "affected_ids": ["a", 42]}
    data["incidents"] = {"one": event, "two": dict(event, affected_ids=["a", "b"]),
                         "old": dict(event, affected_ids=["c"], event_at=_iso(timedelta(days=-8))),
                         "other": dict(event, affected_ids=["d"], project="/other/demo-app/.git")}
    attempts, incidents = daily_retro.build_report(data, NOW, offline=True)["p1_promotion_flags"]
    assert (attempts["linked_count"], attempts["linked_groups"], attempts["unattributed_count"]) == (2, 2, 3)
    assert (incidents["independent_count"], incidents["suggested_priority"]) == (2, 1)
    assert "/private/" not in json.dumps(incidents)


def test_held_wakes_remain_in_stall_rate_and_show_hold_at_observation(tmp_path):
    data = _base_ledger()
    data["holds"] = {"h1": {"scope": REPO, "item": None, "tier": "owner-constraint",
                            "created_at": _iso(timedelta(hours=-3)), "lifted": {"at": _iso(timedelta(hours=-1))}}}
    wake = _write_wake_log(tmp_path / "wake.log", [
        (timedelta(hours=h), {"kind": "rotation", "scope": REPO, "session": "lead", "id": key})
        for h, key in [(-4, "r1"), (-2, "r2")]])
    report = daily_retro.build_report(data, NOW, wake_log=wake, github_prs=[_pr_node(1, timedelta(hours=-1), [])])
    row, = report["p1_promotion_flags"]
    assert report["windows"]["24h"]["stalls_per_landed_pr"]["value"] == 2.0
    assert (row["action"], row["held_count"]) == ("triage", 1)
    assert "triage" in daily_retro_format.format_report(report)


def test_same_issue_number_in_different_projects_is_not_one_cause():
    data = _base_ledger()
    data["incidents"] = {name: {"project": name, "event_at": _iso(timedelta(hours=-1)), "owning_issue": 42}
                         for name in ("app", "other")}
    row, = daily_retro.build_report(data, NOW, offline=True)["p1_promotion_flags"]
    assert row["action"] == "triage"
    assert row["incidents_by_project"] == {"app": 1, "other": 1}


def test_p1_count_from_an_incomplete_source_is_unknown_not_partial(tmp_path):
    wake_log = _write_wake_log(tmp_path / "wake.log", [
        (timedelta(hours=-4), {"kind": "rotation", "scope": REPO, "session": "t3:lead-1", "id": "r1", "minutes": 8}),
        (timedelta(days=-2), {"kind": "rotation", "scope": REPO, "session": "t3:lead-1", "id": "r2", "minutes": 12}),
    ], extra_lines=[f"{_iso(timedelta(days=-1))} lookup-unavailable: idle-check exited 1"])
    report = daily_retro.build_report(_base_ledger(), NOW, offline=True, wake_log=wake_log)
    assert [(row["root_cause"], row["count"]) for row in report["p1_promotion_flags"]] == [("stall:rotation", None)]
    assert "lookup" in report["p1_promotion_missing"]
    assert "stall:rotation  unknown" in daily_retro_format.format_report(report)


def test_table_does_not_say_no_promotion_flags_when_sources_are_missing():
    report = daily_retro.build_report(_base_ledger(), NOW, offline=True)
    section = daily_retro_format.format_report(report).split("P1 Promotion Flags")[1]
    assert "unknown: " in section
    assert "none" not in section.splitlines()


def test_human_table_output_contains_all_sections_and_unknown_notes():
    data = _base_ledger()
    report = daily_retro.build_report(data, NOW, offline=True)
    text = daily_retro_format.format_report(report)
    assert "Stalled Threads" in text
    assert "Stalled Workers" in text
    assert "Missed Rotation Wakes" in text
    assert "Metrics (24h vs 7d)" in text
    assert "P1 Promotion Flags" in text
    assert "unknown" in text


def test_human_table_caps_long_and_multiline_promotion_examples():
    report = daily_retro.build_report(_base_ledger(), NOW, offline=True)
    report["p1_promotion_flags"] = [{
        "root_cause": "review:missing-test", "count": 2, "window_days": 7, "suggested_priority": 1,
        "action": "promote-to-p1", "examples": ["line one\n" + "x" * 120, "second " + "y" * 120],
    }]
    text = daily_retro_format.format_report(report)
    row = next(line for line in text.splitlines() if line.startswith("review:missing-test"))
    example_col = row.split("P1", 1)[1].strip()
    assert len(example_col) <= daily_retro_format.MAX_EXAMPLE_TEXT
    assert example_col.endswith("...")


def test_human_table_caps_a_long_root_cause():
    report = daily_retro.build_report(_base_ledger(), NOW, offline=True)
    report["p1_promotion_flags"] = [{"root_cause": "attempt:" + "z" * 200, "count": 2, "suggested_priority": 1,
                                     "examples": []}]
    text = daily_retro_format.format_report(report)
    row = next(line for line in text.splitlines() if line.startswith("attempt:"))
    assert len(row.split()[0]) <= daily_retro_format.MAX_DETAIL_TEXT


def test_cli_offline_json_leaves_ledger_unchanged_and_allows_worker(tmp_path):
    ledger = tmp_path / "store" / "ledger.json"
    ledger.parent.mkdir()
    original = json.dumps(_base_ledger(), indent=2)
    ledger.write_text(original, encoding="utf-8")
    env = {**sandbox_env(tmp_path), "FLOWSTATE_DIR": str(ledger.parent),
           "T3CODE_THREAD_ID": "thread:delegated-task:w1", "AGENT_LAND_HOME": str(tmp_path / "land")}
    done = subprocess.run([sys.executable, str(CLI), "daily-retro", "--offline", "--json",
                           "--now", _iso(timedelta(0))],
                          capture_output=True, text=True, env=env, timeout=15)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["offline"] is True
    assert ledger.read_text(encoding="utf-8") == original


def test_cli_offline_github_json_replay_prints_human_table(tmp_path):
    store = tmp_path / "store"
    store.mkdir()
    (store / "ledger.json").write_text(json.dumps(_base_ledger()), encoding="utf-8")
    gh_file = tmp_path / "prs.json"
    gh_file.write_text(json.dumps([_pr_node(7, timedelta(hours=-1), ["FAILURE"])]), encoding="utf-8")
    env = {**sandbox_env(tmp_path), "FLOWSTATE_DIR": str(store), "AGENT_LAND_HOME": str(tmp_path / "land")}
    done = subprocess.run([sys.executable, str(CLI), "daily-retro", "--offline",
                           "--github-json", str(gh_file), "--now", _iso(timedelta(0))],
                          capture_output=True, text=True, env=env, timeout=15)
    assert done.returncode == 0, done.stderr
    assert "Landed PRs" in done.stdout
    assert "1.0" in done.stdout


def test_cli_without_a_ledger_reports_every_ledger_number_unknown(tmp_path):
    gh_file = tmp_path / "prs.json"
    gh_file.write_text(json.dumps([_pr_node(7, timedelta(hours=-1), ["SUCCESS"])]), encoding="utf-8")
    (tmp_path / "verdicts").mkdir()
    env = {**sandbox_env(tmp_path), "FLOWSTATE_DIR": str(tmp_path / "no-store"), "AGENT_LAND_HOME": str(tmp_path)}
    done = subprocess.run([sys.executable, str(CLI), "daily-retro", "--offline", "--json", "--github-json",
                           str(gh_file), "--wake-log", str(_write_wake_log(tmp_path / "wake.log", [])),
                           "--verdicts-dir", str(tmp_path / "verdicts")],
                          capture_output=True, text=True, env=env, timeout=15)
    report = json.loads(done.stdout)
    w24 = report["windows"]["24h"]
    assert [report[key] for key in ("stalled_threads", "stalled_workers", "missed_rotation_wakes")] == [None] * 3
    assert [w24[key]["value"] for key in ("stalls_per_landed_pr", "failed_review_rate_per_landed_pr")] == [None] * 2
    assert w24["median_time_to_unstick_minutes"]["status"] == "unknown"
    assert w24["landed_prs"]["value"] == 1


def test_table_without_a_ledger_says_unknown_never_none():
    text = daily_retro_format.format_report(daily_retro.build_report(None, NOW, offline=True))
    stalls = text.split("Metrics (24h vs 7d)")[0]
    assert stalls.count("unknown: Flowstate ledger") == 3
    assert "none" not in stalls.splitlines()
