"""--wake reports a quiet owner whose recent `running` label hides eligible queued work (#2753)."""
import json
import subprocess
from datetime import timedelta
from types import SimpleNamespace

import pytest

import coordinator_idle_wake as wake
from test_coordinator_idle_wake import WAKE_NOW, wake_ledger

def ago(**age):
    return (WAKE_NOW - timedelta(**age)).isoformat(timespec="seconds")


RUNNING = {"repo": "flowstate", "id": 7, "state": "running", "updated": ago(hours=9)}
QUEUED = {"repo": "flowstate", "id": 8, "state": "queued", "priority": 1, "title": "next"}


def quiet_row(session):
    return {"kind": "quiet", "scope": "flowstate", "session": session, "id": 7, "queued": 1,
            "items": [{"id": 8, "priority": 1, "title": "next"}]}


@pytest.fixture
def thread(monkeypatch):
    """The owner's thread as `t3 thread show` reports it: idle, last active over three hours ago."""
    fake = SimpleNamespace(view={"activeRunId": None, "pendingRequestCount": 0, "updatedAt": ago(hours=4),
                                 "status": "completed", "archived": False, "settled": False, "snoozed": False},
                           error=None, exit=0, reads=[])

    def show(cmd, **_):
        fake.reads.append(cmd[-1])
        view = {"error": fake.error, "thread": {"threadId": cmd[-1], **fake.view}, "messages": []}
        return subprocess.CompletedProcess(cmd, fake.exit, json.dumps(view).encode(), b"")

    monkeypatch.setenv("T3CODE_CLI_PATH", "t3-stub")
    monkeypatch.setattr(wake.subprocess, "run", show)
    return fake


@pytest.fixture
def snapshot(tmp_path, monkeypatch, thread):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))

    def rows(ledger):
        (tmp_path / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
        return wake.ledger_snapshot(WAKE_NOW)[1]

    return rows


@pytest.mark.parametrize("session, hours", [("t3:lead-1", 9), ("t3:orch-fs", 8)],
                         ids=["checked-lead", "acting-orchestrator"])
def test_quiet_owner_with_masked_queue_is_reported(snapshot, thread, session, hours):
    items = [dict(RUNNING, updated=ago(hours=hours)), QUEUED]
    assert snapshot(wake_ledger(lead_session=session, items=items)) == [quiet_row(session)]
    assert thread.reads == [session.removeprefix("t3:")]


def test_the_most_recently_updated_running_item_is_named(snapshot):
    older = dict(RUNNING, id=6, updated=ago(hours=30))
    assert snapshot(wake_ledger(items=[older, RUNNING, QUEUED])) == [quiet_row("t3:lead-1")]


@pytest.mark.parametrize("minutes, count", [(29, 0), (30, 1)])
def test_thread_and_label_must_both_be_quiet_half_an_hour(snapshot, thread, minutes, count):
    thread.view["updatedAt"] = ago(minutes=minutes)
    assert len(snapshot(wake_ledger(items=[RUNNING, QUEUED]))) == count


@pytest.mark.parametrize("source", ["label", "thread"])
@pytest.mark.parametrize("suffix, expected", [
    ("", False), ("T08", False), ("T08Z", False), ("T08:00:00", False),
    ("T08:00:00Z", True), ("T08:00:00.123+00:00", True), ("T13:00:00+02:00", True),
])
def test_quiet_requires_a_time_and_zone_for_both_clocks(source, suffix, expected):
    noon = WAKE_NOW.replace(hour=12, minute=0, second=0)
    stamp = noon.date().isoformat() + suffix
    known = (noon - timedelta(hours=1)).isoformat()
    label = dict(RUNNING, updated=stamp if source == "label" else known)
    data = wake_ledger(items=[label, QUEUED])
    rows = wake.quiet_leads(data, noon, lambda _: stamp if source == "thread" else known)
    assert bool(rows) is expected


@pytest.mark.parametrize("updated", [ago(minutes=29), None, "not a time"], ids=["recent", "missing", "malformed"])
def test_unproven_running_label_age_is_silent_without_a_read(snapshot, thread, updated):
    assert snapshot(wake_ledger(items=[dict(RUNNING, updated=updated), QUEUED])) == []
    assert thread.reads == []


@pytest.mark.parametrize("view", [
    {"activeRunId": "run-1"}, {"pendingRequestCount": 1}, {"pendingRequestCount": "0"},
    {"pendingBackgroundTasks": [{"id": "task-1"}]}, {"blockedOnThreadWait": True},
    {"updatedAt": None}, {"updatedAt": "not a time"}, {"threadId": "someone-else"},
    {"snoozed": True}, {"settled": True}, {"archived": True},
    {"snoozed": None}, {"settled": "false"}, {"archived": 0},
    {"status": "running"}, {"status": "error"}, {"status": "unheard-of"}, {"status": None},
])
def test_busy_or_malformed_thread_is_silent(snapshot, thread, view):
    thread.view.update(view)
    assert snapshot(wake_ledger(items=[RUNNING, QUEUED])) == []


def test_snoozed_owner_behind_an_old_running_label_is_silent(snapshot, thread):
    thread.view.update(snoozed=True, updatedAt=ago(minutes=90))
    assert snapshot(wake_ledger(items=[dict(RUNNING, updated=ago(minutes=510)), QUEUED])) == []


@pytest.mark.parametrize("field", ["status", "archived", "settled", "snoozed", "activeRunId"])
def test_thread_missing_a_state_field_is_silent(snapshot, thread, field):
    del thread.view[field]
    assert snapshot(wake_ledger(items=[RUNNING, QUEUED])) == []


def test_thread_reply_with_an_error_is_silent(snapshot, thread):
    thread.error = "thread lookup failed"
    assert snapshot(wake_ledger(items=[RUNNING, QUEUED])) == []


def test_unreadable_thread_is_silent(snapshot, thread):
    thread.exit = 1
    assert snapshot(wake_ledger(items=[RUNNING, QUEUED])) == []


OPEN_ATTEMPT = {"task": "7", "stage": "build", "outcome": "open", "started": ago(hours=1),
                "expected": {"scope": "flowstate"}}


@pytest.mark.parametrize("change", [
    lambda ledger: ledger["conductors"]["flowstate"].update(held=True),
    lambda ledger: ledger["attempts"].update(a=OPEN_ATTEMPT),
    lambda ledger: ledger["items"][1].update(priority=3),
    lambda ledger: ledger["conductors"]["flowstate"].pop("predecessor"),
], ids=["held", "open-attempt", "nothing-eligible", "unchecked-session"])
def test_non_candidate_is_silent_without_a_read(snapshot, thread, change):
    ledger = wake_ledger(items=[RUNNING, dict(QUEUED)])
    change(ledger)
    assert snapshot(ledger) == []
    assert thread.reads == []


def test_day_old_label_keeps_the_idle_route_without_a_read(snapshot, thread):
    rows = snapshot(wake_ledger(items=[dict(RUNNING, updated=ago(hours=25)), QUEUED]))
    assert [row["kind"] for row in rows] == ["idle"]
    assert thread.reads == []


def test_quiet_message_asks_for_inspection(snapshot):
    row = snapshot(wake_ledger(items=[RUNNING, QUEUED]))[0]
    assert wake.valid_row(row)
    message = wake.wake_message("orchestrator", {"key": [(row, row["session"])]})
    assert "quiet behind running #7" in message
    assert "Inspect the thread and #7 first; this does not authorize new work" in message


def test_quiet_message_keeps_a_running_item_on_hold(snapshot):
    row = snapshot(wake_ledger(items=[dict(RUNNING, held=True), QUEUED]))[0]
    message = wake.wake_message("orchestrator", {"key": [(row, row["session"])]})
    assert "Leave held items on hold" in message
