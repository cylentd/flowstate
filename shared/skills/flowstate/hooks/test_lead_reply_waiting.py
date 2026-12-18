"""Tests for the waiting_untracked rule (#1494). Run: python -m pytest shared/skills/flowstate/hooks/test_lead_reply_waiting.py -q

Transcript fixtures copy the real Claude Code record shapes (see transcript_tasks.py)."""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from flowstate.hooks.lead_reply import (  # noqa: E402
    ENFORCE_FROM, ask_not_woken, decide, idle_with_queued, rotation_reported, unstarted_next, waiting_untracked)
from flowstate.hooks.test_lead_reply import LEAD, ledger, warn_log  # noqa: E402,F401
from flowstate.hooks.transcript_tasks import open_tasks  # noqa: E402

WAITING = "Review queued.\n\nWaiting for the builder's report."
NEXT_START = "Landed.\n\nNext, I start #1284."
TASK = "node:delegated-task:command%3Amcp%3Aabc%3Adelegate-task%3A111"


def record(kind, content, **extra):
    return json.dumps({"type": kind, "isSidechain": False, "message": {"role": kind, "content": content}, **extra})


def delegate_launch(tool_id="toolu_d1", task=TASK):
    use = [{"type": "tool_use", "id": tool_id, "name": "mcp__t3-code__delegate_task", "input": {"task": "x"}}]
    result = [{"type": "tool_result", "tool_use_id": tool_id,
               "content": json.dumps({"taskId": task, "childThreadId": "thread:" + task, "status": "starting"})}]
    return [record("assistant", use), record("user", result)]


def transcript(tmp_path, lines):
    path = tmp_path / "t.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def verdict(reply, path, data=None, scope="sample"):
    return waiting_untracked(reply, data or {"items": []}, scope, f"t3:{LEAD}", path)


@pytest.mark.parametrize("reply", [WAITING, NEXT_START, "Dispatched.\n\nWill report back once it finishes."])
def test_waiting_or_unstarted_next_with_no_tracked_task_fires(tmp_path, reply):
    path = transcript(tmp_path, [record("user", "hello")])

    reason = verdict(reply, path, {"items": [{"id": 1284, "repo": "sample", "state": "queued", "title": "t"}]})

    assert reason and "ask" in reason and "worker" in reason


def test_open_delegate_is_tracked_and_its_completion_releases_it(tmp_path):
    text = f"Delegated task {TASK} (Build #9 (b9)) in child thread thread:{TASK} [completed]:\nDone."
    done = [json.dumps({"type": "queue-operation", "operation": "enqueue", "content": text})]

    assert verdict(WAITING, transcript(tmp_path, delegate_launch())) is None
    assert verdict(WAITING, transcript(tmp_path, delegate_launch() + done)) is not None


def test_open_background_bash_is_tracked_and_its_notification_releases_it(tmp_path):
    use = [{"type": "tool_use", "id": "toolu_b1", "name": "Bash",
            "input": {"command": "python x.py", "run_in_background": True}}]
    text = "Command running in background with ID: bbl9d3ujg. Output is being written to: C:\\t\\bbl9d3ujg.output."
    launch = [record("assistant", use),
              record("user", [{"type": "tool_result", "tool_use_id": "toolu_b1", "content": text}])]
    note = ("<task-notification>\n<task-id>bbl9d3ujg</task-id>\n<tool-use-id>toolu_b1</tool-use-id>\n"
            "<status>completed</status>\n<summary>Background command \"x\" completed</summary>\n</task-notification>")

    assert verdict(WAITING, transcript(tmp_path, launch)) is None
    assert verdict(WAITING, transcript(tmp_path, launch + [record("user", note)])) is not None


def test_background_wait_without_result_is_tracked(tmp_path):
    use = [{"type": "tool_use", "id": "toolu_w1", "name": "mcp__t3-code__t3_background_wait",
            "input": {"taskId": "b"}}]

    assert verdict(WAITING, transcript(tmp_path, [record("assistant", use)])) is None


def test_failed_launch_is_not_tracked(tmp_path):
    use = [{"type": "tool_use", "id": "toolu_x", "name": "Bash", "input": {"run_in_background": True}}]
    err = [{"type": "tool_result", "tool_use_id": "toolu_x", "content": "boom", "is_error": True}]

    path = transcript(tmp_path, [record("assistant", use), record("user", err)])

    assert verdict(WAITING, path) is not None


@pytest.mark.parametrize("reply", [
    "Blocked on Owner for the token.\n\nWaiting on Owner.",
    "Rotation handoff written.\n\nWaiting for the successor's report.",
    "Scope is on hold.\n\nWaiting for the builder's report.",
    "The scope is paused. Waiting for the builder's report.",
])
def test_blocked_rotation_held_and_paused_replies_are_exempt(tmp_path, reply):
    assert verdict(reply, transcript(tmp_path, [record("user", "hi")])) is None


def test_parked_open_ask_covers_the_wait(tmp_path):
    items = [{"id": 7, "repo": "sample", "state": "needs-david", "question": "Which?", "title": "t"}]

    assert verdict(WAITING, transcript(tmp_path, [record("user", "hi")]), {"items": items}) is None


@pytest.mark.parametrize("body", [None, "", "not json\n{broken", json.dumps({"type": "summary"})])
def test_missing_empty_or_garbled_transcript_fails_open(tmp_path, body):
    path = tmp_path / "t.jsonl"
    if body is not None:
        path.write_text(body, encoding="utf-8")

    assert open_tasks(str(path)) is None
    assert verdict(WAITING, str(path)) is None


QUEUED_ITEM = {"id": 1284, "repo": "sample", "state": "queued", "title": "t"}


@pytest.mark.parametrize("reply", [
    "Landed.\n\nNext: the Coordinator picks the next outcome.",
    "Landed.\n\nNext: Owner reviews the PR.",
    "Landed.\n\nNext: Owner decides the scope.",
])
def test_next_line_handing_work_away_is_silent_with_no_runnable_item(tmp_path, reply):
    path = transcript(tmp_path, [record("user", "hi")])

    assert verdict(reply, path) is None


def test_unstarted_next_still_fires_when_a_runnable_item_is_queued(tmp_path):
    path = transcript(tmp_path, [record("user", "hi")])

    assert verdict("Landed.\n\nNext: start #1284.", path, {"items": [QUEUED_ITEM]}) is not None
    assert verdict(NEXT_START, path, {"items": [QUEUED_ITEM]}) is not None


@pytest.mark.parametrize("reply", [
    "Landed.\n\nNothing is waiting for review.",
    "Landed.\n\nNot waiting on anything.",
    "Landed.\n\nNo worker is pending.",
    "Landed.\n\nNothing is awaiting a report.",
])
def test_negated_waiting_prose_is_silent(tmp_path, reply):
    assert verdict(reply, transcript(tmp_path, [record("user", "hi")])) is None


def test_reply_naming_no_wait_or_next_action_is_untouched(tmp_path):
    path = transcript(tmp_path, [record("user", "hi")])

    assert verdict("Landed #1284.\n\nNext: no action needed.", path) is None


def clear_parked_asks(ledger):
    data = json.loads((ledger / "ledger.json").read_text(encoding="utf-8"))
    data["items"] = []
    (ledger / "ledger.json").write_text(json.dumps(data), encoding="utf-8")


def test_decide_blocks_immediately_logs_and_blocks_once(ledger, tmp_path, warn_log):
    clear_parked_asks(ledger)
    path = transcript(tmp_path, [record("user", "hi")])
    payload = {"last_assistant_message": WAITING, "transcript_path": path}

    out = decide(payload, LEAD, ENFORCE_FROM - timedelta(days=30))

    assert out["decision"] == "block"
    assert "waiting_untracked" in warn_log.read_text(encoding="utf-8")
    assert decide(dict(payload, stop_hook_active=True), LEAD, ENFORCE_FROM) is None


def test_decide_stays_silent_when_a_delegate_is_running(ledger, tmp_path):
    clear_parked_asks(ledger)
    payload = {"last_assistant_message": WAITING, "transcript_path": transcript(tmp_path, delegate_launch())}

    assert decide(payload, LEAD, ENFORCE_FROM) is None


def test_waiting_for_coordinator_without_tracked_work_fires(tmp_path):
    path = transcript(tmp_path, [record("user", "hi")])

    assert verdict("Waiting on the Coordinator.", path) is not None


def test_waiting_guard_finds_runnable_item_with_different_scope_case(tmp_path):
    path = transcript(tmp_path, [record("user", "hi")])

    assert verdict(NEXT_START, path, {"items": [QUEUED_ITEM]}, scope="SaMpLe") is not None


def test_waiting_guard_honors_ledger_hold_with_different_scope_case(tmp_path):
    path = transcript(tmp_path, [record("user", "hi")])
    data = {"conductors": {"sample": {}, "SAMPLE": {"held": True}}}

    assert verdict(WAITING, path, data) is None


@pytest.mark.parametrize("guard", [unstarted_next, idle_with_queued])
def test_work_state_guards_find_queued_item_with_different_scope_case(guard):
    assert guard(NEXT_START, {"items": [QUEUED_ITEM]}, "SAMPLE") is not None


@pytest.mark.parametrize("guard", [unstarted_next, idle_with_queued])
@pytest.mark.parametrize("receipt", ["legacy", {"outcome": "open", "expected": "legacy"}])
def test_work_state_guards_ignore_non_object_receipt_fields(guard, receipt):
    data = {"items": [QUEUED_ITEM], "attempts": {"broken": receipt}}

    assert guard(NEXT_START, data, "sample") is not None


@pytest.mark.parametrize("guard", [unstarted_next, idle_with_queued])
def test_work_state_guards_match_open_receipt_scope_ignoring_case(guard):
    data = {"items": [QUEUED_ITEM], "attempts": {"running": {"outcome": "open", "expected": {"scope": "SAMPLE"}}}}

    assert guard(NEXT_START, data, "sample") is None


def test_ask_wake_guard_matches_scope_ignoring_case():
    now = datetime(2026, 12, 11, 13, tzinfo=timezone.utc)
    item = {"id": 7, "repo": "sample", "state": "needs-david", "question": "Which?", "asked_at": now.isoformat()}

    assert "ask #7" in ask_not_woken({"items": [item]}, "SAMPLE", now)


def test_rotation_guard_matches_scope_ignoring_case():
    token = f"t3:{LEAD}"
    data = {"lead_rotations": {"run": {"old": token, "new": "t3:successor", "scope": "SAMPLE"}}}

    assert rotation_reported(data, "sample", token)
