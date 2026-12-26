"""Regression tests through the scheduled --wake boundary with an isolated ledger and T3 projection."""
import json
import sqlite3

import pytest
import coordinator_idle_wake as wake
from test_coordinator_idle_wake import (  # noqa: F401
    QUEUED_ITEM, STUCK_ROTATION_CREATED, WAKE_NOW, boundaries, idle_check_process, rotation_entry, wake_env,
    wake_ledger, wake_sent, wake_store,
)
from test_coordinator_idle_wake_safety import delivery_ids, with_orchestrator

RUNNING = {"repo": "flowstate", "id": 7, "state": "running", "owner": "t3:lead-1"}


def ago(minutes):
    return (WAKE_NOW - wake.timedelta(minutes=minutes)).isoformat()


@pytest.fixture
def resumed():
    row = rotation_entry(native_id="old", restored_in_place=ago(12))
    ledger = wake_ledger(rotations={"rot-1": row}, items=[dict(RUNNING, started=ago(60), acted_at=ago(60))])
    ledger["attempts"]["a"] = dict(task="7", stage="build", outcome="open", started=ago(30),
                                    expected=dict(scope="flowstate"))
    return ledger


@pytest.mark.parametrize("items", [[RUNNING], [dict(QUEUED_ITEM, id=8)]], ids=["running", "queue"])
def test_inflight_worker_keeps_a_restored_lead_busy(wake_env, resumed, items):
    run, sent = wake_env
    resumed["items"] = items
    run(resumed)
    assert sent == []


def test_closing_an_attempt_after_restore_counts_as_progress(wake_env, resumed):
    run, sent = wake_env
    resumed["attempts"]["a"].update(outcome="accepted", delivered=ago(13), closed=ago(2))
    run(resumed)
    assert sent == []


@pytest.mark.parametrize("changes", [{}, {"outcome": "expired", "closed": ago(2)}])
def test_expiry_does_not_prove_work_after_restore(wake_env, resumed, changes):
    run, sent = wake_env
    resumed["attempts"]["a"].update(changes, started=ago(1500))
    run(resumed)
    assert len(sent) == 1
    assert "no work" in sent[0][1]


def test_delivery_after_waiting_on_a_live_worker_alerts_once(wake_env, resumed):
    run, sent = wake_env
    run(resumed)
    resumed["attempts"]["a"]["delivered"] = ago(11)
    run(resumed)
    run(resumed)
    assert len(sent) == 1
    assert "worker a delivered" in sent[0][1]


@pytest.mark.parametrize("other_worker", [False, True])
def test_recent_delivery_keeps_a_restored_lead_busy(wake_env, resumed, other_worker):
    run, sent = wake_env
    if other_worker:
        resumed["attempts"]["b"] = dict(resumed["attempts"]["a"])
    resumed["attempts"]["a"]["delivered"] = ago(1)
    run(resumed)
    assert sent == []


def test_later_deliveries_get_their_own_wake_after_a_progress_alert(wake_env, resumed):
    run, sent = wake_env
    worker = resumed["attempts"].pop("a")
    run(resumed)
    assert len(sent) == 1
    resumed["attempts"]["a"] = worker
    worker["delivered"] = ago(11)
    run(resumed)
    resumed["attempts"]["b"] = dict(worker)
    run(resumed)
    run(resumed)
    assert len(sent) == 3
    assert "no work" in sent[0][1]
    assert "worker a delivered" in sent[1][1] and "worker b delivered" in sent[2][1]
    assert len({key for _, message in sent for key in delivery_ids(message)}) == 3


def test_replacement_gets_a_bounded_retry_after_exhaustion(wake_env, monkeypatch):
    run, sent = wake_env
    ledger = wake_ledger(rotations={"rot-1": rotation_entry()})
    monkeypatch.setattr(wake, "send_wake", lambda t, msg: sent.append(t) or ("uncertain", "exit 1"))
    replacement = with_orchestrator(ledger, "orch-new")
    for snapshot in (ledger, replacement, ledger):
        run(snapshot)
        run(snapshot)
        run(snapshot)
    assert sent == ["orch-fs", "orch-fs", "orch-new", "orch-new"]


def test_combined_progress_and_delivery_wake_stays_bounded(wake_env, resumed, monkeypatch):
    run, sent = wake_env
    resumed["attempts"]["a"]["delivered"] = ago(11)
    monkeypatch.setattr(wake, "send_wake", lambda t, msg: sent.append(t) or ("uncertain", "exit 1"))
    run(resumed)
    resumed["items"][0]["acted_at"] = ago(1)
    run(resumed)
    run(resumed)
    assert sent == ["orch-fs", "orch-fs"]


def test_missing_or_changed_projection_keeps_the_pending_wake(wake_env, tmp_path, monkeypatch):
    run, sent = wake_env
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path))
    ledger = wake_ledger(rotations={"rot-1": rotation_entry(native_id="old")})
    assert run(ledger)[0] == 0
    path = tmp_path / "userdata" / "statev2.sqlite"
    path.parent.mkdir()
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE orchestration_v2_projection_runs(other)")
    db.close()
    assert run(ledger)[0] == 0
    assert len(sent) == 1


@pytest.fixture
def projection(tmp_path, monkeypatch):
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path))
    path = tmp_path / "userdata" / "statev2.sqlite"
    path.parent.mkdir()
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE orchestration_v2_projection_runs(thread_id, run_id, status, payload_json)")
        db.execute("CREATE TABLE orchestration_v2_projection_messages(message_id, thread_id, run_id, payload_json)")
    db.close()
    return path


@pytest.mark.parametrize("status", ["completed", "rolled_back"])
def test_refresh_ended_without_restore_after_the_initial_prepare_wake(wake_env, projection, status):
    run, sent = wake_env
    ledger = wake_ledger(rotations={"rot-1": rotation_entry(native_id="old")})
    run(ledger)
    message = "message:mcp:sender:thread-send:rotation-refresh-rot-1"
    with sqlite3.connect(projection) as db:
        db.execute("INSERT INTO orchestration_v2_projection_runs VALUES ('lead-1','r',?,?)",
                   (status, json.dumps(dict(userMessageId=message, freshContext=True))))
        db.execute("INSERT INTO orchestration_v2_projection_messages VALUES (?, 'lead-1','r',?)",
                   (message, json.dumps(dict(senderThreadId="lead-1"))))
    db.close()
    run(ledger)
    run(ledger)
    assert [thread for thread, _ in sent] == ["orch-fs", "orch-fs"]
    assert "do not refresh" in sent[-1][1] and "rot-1" in sent[-1][1]


@pytest.mark.parametrize("closed", [
    {"abandoned": {"by": "t3:orch-fs", "at": STUCK_ROTATION_CREATED}},
    {"restored_in_place": STUCK_ROTATION_CREATED}, {"restored": STUCK_ROTATION_CREATED, "new": "t3:lead-1"},
])
def test_clearing_a_checkpoint_and_renewing_seen_are_not_work(wake_env, closed):
    run, sent = wake_env
    row = rotation_entry()
    ledger = wake_ledger(rotations={"rot-1": row}, items=[RUNNING])
    run(ledger)
    row.update(closed)
    ledger["conductors"]["flowstate"]["seen"] = WAKE_NOW.isoformat()
    run(ledger)
    run(ledger)
    assert [thread for thread, _ in sent] == ["orch-fs", "orch-fs"]
    assert "no work" in sent[-1][1] and "rot-1" in sent[-1][1]


def test_new_attempt_in_scope_proves_progress(wake_env):
    run, sent = wake_env
    row = rotation_entry(restored_in_place=STUCK_ROTATION_CREATED)
    ledger = wake_ledger(rotations={"rot-1": row}, items=[RUNNING])
    ledger["attempts"]["fresh"] = dict(started=WAKE_NOW.isoformat(), expected=dict(scope="flowstate"))
    run(ledger)
    assert sent == []


def test_previously_woken_delivery_on_blocked_work_still_needs_action_after_cancel(wake_env):
    run, sent = wake_env
    row = rotation_entry()
    ledger = wake_ledger(rotations={"rot-1": row}, items=[dict(RUNNING, state="blocked")])
    ledger["attempts"]["old"] = dict(task=7, stage="build", outcome="open", delivered=STUCK_ROTATION_CREATED,
                                     expected=dict(scope="flowstate"))
    run(ledger)
    row["abandoned"] = {"at": STUCK_ROTATION_CREATED, "by": "t3:orch-fs"}
    run(ledger)
    assert len(sent) == 2
    assert "no work" in sent[-1][1]


def test_transferred_orchestrator_without_successor_settlement_wakes_only_its_ea(wake_env):
    run, sent = wake_env
    retired = dict(settled=STUCK_ROTATION_CREATED, coordinator_successor="t3:orch-fs")
    ledger = wake_ledger(settled={"t3:old": retired})
    ledger["coordinator_rotations"] = {"r": dict(status="transferred", old="t3:old", new="t3:orch-fs")}
    run(ledger)
    run(ledger)
    assert [thread for thread, _ in sent] == ["ea-1"]
    assert "Orchestrator rotation r" in sent[0][1]


@pytest.mark.parametrize("status", ["pending", "uncertain"])
def test_only_one_retry_for_an_unconfirmed_recovery_alert(wake_env, monkeypatch, status):
    run, sent = wake_env
    row = rotation_entry(restored_in_place=STUCK_ROTATION_CREATED)
    ledger = wake_ledger(rotations={"rot-1": row}, items=[RUNNING])
    monkeypatch.setattr(wake, "send_wake", lambda t, msg: sent.append(t) or (status, "failed"))
    run(ledger)
    run(ledger)
    code, _, log = run(ledger)
    assert (code, sent) == (1, ["orch-fs", "orch-fs"])
    assert "wake-exhausted" in log[-2]
