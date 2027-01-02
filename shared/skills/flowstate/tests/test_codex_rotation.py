import json
import shlex
import sqlite3
import sys
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from _fresh_helpers import FLOWSTATE

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate_core import codex_context, conductor_registry, lead_rotation, ledger_io
from flowstate_core.aliases import rekey
from flowstate_core.conductor_registry import Fail, lead_for
from flowstate import main
from ticket import add_event, apply_ack, require_holder


NOW = datetime(2026, 12, 4, 9, tzinfo=timezone.utc)
STAMP = NOW.isoformat()
AFTER_EXPIRY = datetime(2026, 12, 5, 10, tzinfo=timezone.utc)
OLD = "t3:old"
NEW = "t3:new"
SCOPE = "demo"
COORDINATOR = "t3:coordinator"


@pytest.fixture
def ledger():
    item = dict(id=7, repo=SCOPE, state="running", owner=OLD, next="review result",
                authority={"root": "t3:coordinator"}, lock={"holder": OLD, "granted": STAMP},
                inbox=[], workers=[], seen=[])
    return dict(conductors={SCOPE: dict(session=OLD, seen=STAMP, rotate=True)},
                items=[item], attempts={"a7": dict(item=7, outcome="open", expected={"scope": SCOPE})})


@pytest.mark.parametrize(("used", "ready"), [(189_999, False), (190_000, True), (None, False)])
def test_running_rotation_respects_verified_threshold(ledger, used, ready):
    plan = lead_rotation.prepare(ledger, SCOPE, OLD, NOW, used, lambda _: None)
    assert (plan["status"] == "rotate") is ready


def test_transfer_retires_predecessor_and_restores_ticket_once(ledger):
    plan = lead_rotation.prepare(ledger, SCOPE, OLD, NOW, 195_000, lambda _: "wake-1")
    transfer = lead_rotation.transfer(ledger, SCOPE, OLD, plan["id"], NEW, NOW)
    replay = lead_rotation.transfer(ledger, SCOPE, OLD, plan["id"], NEW, NOW)
    lead_rotation.bind(ledger, SCOPE, NEW, plan["id"], "wake-1", "new", NOW)
    first = lead_rotation.restore(ledger, SCOPE, NEW, plan["id"], NOW)
    assert replay == transfer
    assert lead_for(ledger, SCOPE, NOW) == NEW
    assert first["work"] == [{"item": 7, "attempts": ["a7"], "next": "review result"}]
    assert lead_rotation.restore(ledger, SCOPE, NEW, plan["id"], NOW) == {"status": "already-restored"}
    with pytest.raises(Fail, match="t3:old does not hold ticket 7"):
        require_holder(ledger["items"][0], OLD)


@pytest.fixture
def prepared(ledger, monkeypatch):
    with monkeypatch.context() as caller:
        caller.setenv("T3CODE_THREAD_ID", COORDINATOR.removeprefix("t3:"))
        conductor_registry.register_coordinator(ledger, COORDINATOR, STAMP)
    ledger["coordinator_bindings"] = {SCOPE: COORDINATOR}
    return lead_rotation.prepare(ledger, SCOPE, OLD, NOW, 195_000, lambda _: "wake-1")["id"]


@pytest.mark.parametrize("binding", ["scope", "legacy"])
def test_bound_coordinator_transfers_predecessor_work_and_can_retry(ledger, prepared, binding):
    if binding == "legacy":
        ledger["conductors"][SCOPE]["coordinator"] = ledger.pop("coordinator_bindings")[SCOPE]
    ledger["items"].append(dict(ledger["items"][0], id=8, state="queued", next="start review"))
    result = lead_rotation.transfer(ledger, SCOPE, COORDINATOR, prepared, NEW, NOW)
    moved = deepcopy(ledger)
    assert lead_rotation.transfer(ledger, SCOPE, COORDINATOR, prepared, NEW, NOW) == result
    assert result == dict(status="transferred", send_request_id=f"rotation-start-{prepared}", wake_task="wake-1",
                          retired_thread="old", settle="t3_thread_organize action=settle threadId=old")
    assert ledger == moved
    assert (ledger["conductors"][SCOPE]["predecessor"], set(ledger["settled"])) == (OLD, {OLD})
    assert [(item["owner"], item["lock"]["holder"]) for item in ledger["items"]] == [(NEW, NEW), (NEW, NEW)]
    assert ledger["lead_rotations"][prepared]["transfer_work"] == [
        {"item": 7, "attempts": ["a7"], "next": "review result"},
        {"item": 8, "attempts": [], "next": "start review"},
    ]


def test_coordinator_transfer_preserves_prepared_work(ledger, prepared):
    checkpoint = ledger["lead_rotations"][prepared]
    ledger["items"][0]["next"] = "new review result"
    lead_rotation.transfer(ledger, SCOPE, COORDINATOR, prepared, NEW, NOW)
    assert checkpoint["work"] == [{"item": 7, "attempts": ["a7"], "next": "review result"}]
    lead_rotation.bind(ledger, SCOPE, NEW, prepared, "wake-1", "new", NOW)
    restored = lead_rotation.restore(ledger, SCOPE, NEW, prepared, NOW)
    assert restored["work"] == [{"item": 7, "attempts": ["a7"], "next": "new review result"}]


@pytest.mark.parametrize("live", [True, False])
def test_lead_transfer_preserves_ticket_authority_with_legacy_window(ledger, prepared, monkeypatch, live):
    monkeypatch.setattr("ticket.utc_now", lambda: NOW)
    item = ledger["items"][0]
    expires = NOW + timedelta(minutes=1) if live else NOW
    item["lock"].update(id="original-lease", expires=expires.isoformat())
    window = {"holder": {"repo": SCOPE, "ticket": 7}, "lease": {"holder": OLD, "id": "original-lease"}}
    ledger["landing_window"] = deepcopy(window)
    authority = deepcopy(item["authority"])

    lead_rotation.transfer(ledger, SCOPE, OLD, prepared, NEW, NOW)

    assert ledger["landing_window"] == window
    assert item["authority"] == authority and item["lock"]["holder"] == NEW
    assert (item["lock"]["id"] == "original-lease") is live


def test_transfer_rechecks_coordinator_liveness_after_lock(ledger, prepared, monkeypatch):
    clock = SimpleNamespace(now=lambda _: NOW)
    monkeypatch.setattr(lead_rotation, "datetime", clock)
    monkeypatch.setenv("T3CODE_THREAD_ID", "coordinator")
    args = SimpleNamespace(action="transfer", repo=SCOPE, id=prepared, to=NEW)

    def lock_after_expiry():
        clock.now = lambda _: AFTER_EXPIRY
        return nullcontext()

    with pytest.raises(Fail, match="rotation does not belong to the caller") as failure:
        lead_rotation.command(args, lock_after_expiry, lambda: ledger, lambda _: None)
    assert failure.value.code == 2


@pytest.mark.parametrize(("override", "message"), [
    ({"coordinator_bindings": {}}, "rotation does not belong to the caller"),
    ({"coordinator_bindings": {"other": COORDINATOR}}, "rotation does not belong to the caller"),
    ({"coordinator_bindings": {SCOPE: "t3:replacement"}}, "rotation does not belong to the caller"),
    ({"coordinators": {COORDINATOR: {"root": "--david"[2:], "seen": "2026-12-03T08:00:00Z"}}},
     "rotation does not belong to the caller"),
    ({"settled": {COORDINATOR: {"scope": "other"}}}, "rotation does not belong to the caller"),
    ({"conductors": {SCOPE: {"session": "t3:replacement", "seen": STAMP}}},
     "caller is not the scope's live Lead"),
])
def test_coordinator_transfer_refusal_leaves_ledger_intact(ledger, prepared, override, message):
    ledger.update(override)
    before = deepcopy(ledger)
    with pytest.raises(Fail, match=message) as failure:
        lead_rotation.transfer(ledger, SCOPE, COORDINATOR, prepared, NEW, NOW)
    assert failure.value.code == 2
    assert ledger == before


@pytest.mark.parametrize(("target", "message"), [
    (OLD, "rotation requires a fresh successor"),
    (COORDINATOR, "rotation requires a fresh successor"),
    ("t3:thread:delegated-task:worker", "is a worker thread"),
])
def test_coordinator_transfer_keeps_successor_checks(ledger, prepared, target, message):
    before = deepcopy(ledger)
    with pytest.raises(Fail, match=message) as failure:
        lead_rotation.transfer(ledger, SCOPE, COORDINATOR, prepared, target, NOW)
    assert failure.value.code == 2
    assert ledger == before


@pytest.mark.parametrize(("binding", "target", "message"), [
    (COORDINATOR, "t3:different", "rotation already has a different successor"),
    ("t3:replacement", NEW, "rotation does not belong to the caller"),
])
def test_coordinator_retry_keeps_target_and_checks_current_binding(ledger, prepared, binding, target, message):
    lead_rotation.transfer(ledger, SCOPE, OLD, prepared, NEW, NOW)
    ledger["coordinator_bindings"][SCOPE] = binding
    before = deepcopy(ledger)
    with pytest.raises(Fail, match=message) as failure:
        lead_rotation.transfer(ledger, SCOPE, COORDINATOR, prepared, target, NOW)
    assert failure.value.code == 2
    assert ledger == before


def test_replayed_event_cannot_reenter_successors_queue(ledger):
    item = ledger["items"][0]
    assert add_event(item, "child", "done") == "queued"
    apply_ack(item, "child")
    plan = lead_rotation.prepare(ledger, SCOPE, OLD, NOW, 195_000, lambda _: None)
    lead_rotation.transfer(ledger, SCOPE, OLD, plan["id"], NEW, NOW)
    assert add_event(item, "child", "done") == "duplicate"
    assert item["inbox"] == []


def test_restore_waits_for_receipt_bound_to_successor(ledger):
    plan = lead_rotation.prepare(ledger, SCOPE, OLD, NOW, 195_000, lambda _: "wake-1")
    lead_rotation.transfer(ledger, SCOPE, OLD, plan["id"], NEW, NOW)
    with pytest.raises(Fail, match="wake receipt names another target"):
        lead_rotation.bind(ledger, SCOPE, NEW, plan["id"], "wake-1", "old", NOW)
    with pytest.raises(Fail, match="wake binding is pending"):
        lead_rotation.restore(ledger, SCOPE, NEW, plan["id"], NOW)


def test_rotation_fences_old_dispatch_and_pending_successor(ledger):
    plan = lead_rotation.prepare(ledger, SCOPE, OLD, NOW, 195_000, lambda _: None)
    lead_rotation.transfer(ledger, SCOPE, OLD, plan["id"], NEW, NOW)
    with pytest.raises(Fail, match="predecessor is retired"):
        conductor_registry.require_rotation_dispatch(ledger, SCOPE, OLD)
    with pytest.raises(Fail, match="successor has not restored"):
        conductor_registry.require_rotation_dispatch(ledger, SCOPE, NEW)
    lead_rotation.restore(ledger, SCOPE, NEW, plan["id"], NOW)
    conductor_registry.require_rotation_dispatch(ledger, SCOPE, NEW)
    conductor_registry.require_rotation_dispatch(ledger, "unrelated", OLD)


@pytest.mark.parametrize(("updated", "expected"), [(STAMP, 195_000), ("2026-12-04T08:00:00Z", None)])
def test_codex_context_uses_current_request_snapshot(updated, expected):
    payload = {"tokenUsage": {"usedTokens": 195_000, "maxTokens": 475_000, "updatedAt": updated},
               "turnTokenUsage": {"inputTokens": 900_000}}
    assert codex_context.current_usage(payload, "2026-12-04T08:55:00Z", NOW) == expected


@pytest.mark.parametrize(("updated", "expected"), [("2026-12-04T08:48:00Z", 210_000), ("2026-12-04T08:44:59Z", None)])
def test_codex_context_allows_over_5min_active_turn_wait_and_rejects_pre_turn(updated, expected):
    payload = {"tokenUsage": {"usedTokens": 210_000, "maxTokens": 475_000, "updatedAt": updated}}
    assert codex_context.current_usage(payload, "2026-12-04T08:45:00Z", NOW) == expected


PROJECTION = """
CREATE TABLE orchestration_v2_projection_threads(thread_id, active_provider_thread_id);
CREATE TABLE orchestration_v2_projection_provider_threads(provider_thread_id, thread_id, provider, status, payload_json);
CREATE TABLE orchestration_v2_projection_provider_turns(thread_id, provider_thread_id, run_attempt_id,
                                                       status, started_at, payload_json);
CREATE TABLE orchestration_v2_projection_run_attempts(attempt_id, run_id, thread_id, provider_thread_id);
CREATE TABLE orchestration_v2_projection_runs(run_id, thread_id, provider_thread_id, status);
INSERT INTO orchestration_v2_projection_threads VALUES ('old','native');
INSERT INTO orchestration_v2_projection_provider_threads
  VALUES ('native','old','codex','active','{"nativeThreadRef":{"strength":"strong","nativeId":"old-native"}}');
INSERT INTO orchestration_v2_projection_provider_turns VALUES
  ('old','native','attempt','running','2026-12-04T08:55:00Z',
   '{"tokenUsage":{"usedTokens":195000,"maxTokens":475000,"updatedAt":"2026-12-04T09:00:00Z"}}');
INSERT INTO orchestration_v2_projection_run_attempts VALUES ('attempt','run','old','native');
INSERT INTO orchestration_v2_projection_runs VALUES ('run','old','native','running');
"""


@pytest.fixture
def projection(tmp_path):
    path = tmp_path / "statev2.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript(PROJECTION)
    conn.close()
    return path


@pytest.mark.parametrize(("thread", "expected"), [("old", (195_000, "old-native")), ("other", (None, None))])
def test_projection_only_matches_the_callers_running_codex_context(projection, thread, expected):
    assert codex_context.sample(projection, thread, NOW) == expected


def test_projection_rejects_ambiguous_running_context(projection):
    with sqlite3.connect(projection) as conn:
        table = "orchestration_v2_projection_provider_turns"
        conn.execute(f"INSERT INTO {table} SELECT * FROM {table}")
    conn.close()
    assert codex_context.sample(projection, "old", NOW) == (None, None)


def test_healthy_attempt_start_stays_open_below_threshold(ledger, monkeypatch, tmp_path):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    monkeypatch.setattr(codex_context, "sample", lambda *_: (189_999, "old-native"))
    saved = []
    lead_rotation.before_dispatch(ledger, SCOPE, "old", saved.append, NOW)
    assert saved == []
    assert "lead_rotations" not in ledger


def test_below_threshold_allows_legacy_wake_without_task_id(ledger, monkeypatch, tmp_path):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    monkeypatch.setattr(codex_context, "sample", lambda *_: (189_999, "old-native"))
    wake = tmp_path / "wake"
    wake.mkdir()
    (wake / "demo.thread").write_text("old\n", encoding="utf-8")
    saved = []
    lead_rotation.before_dispatch(ledger, SCOPE, "old", saved.append, NOW)
    assert saved == []


@pytest.fixture
def unsent_refresh(projection, monkeypatch):
    with sqlite3.connect(projection) as conn:
        conn.execute("ALTER TABLE orchestration_v2_projection_runs ADD COLUMN payload_json")
        conn.execute("CREATE TABLE orchestration_v2_projection_messages(message_id, thread_id, run_id, payload_json)")
    conn.close()
    monkeypatch.setattr(codex_context, "projection_path", lambda: projection)


def test_threshold_at_attempt_start_persists_replayable_checkpoint(ledger, monkeypatch, tmp_path, unsent_refresh):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    monkeypatch.setattr(codex_context, "sample", lambda *_: (195_000, "old-native"))
    saved = []
    with pytest.raises(Fail, match="Lead rotation is due"):
        lead_rotation.before_dispatch(ledger, SCOPE, "old", saved.append, NOW)
    first = lead_rotation.prepare(saved[0], SCOPE, OLD, NOW, None, lambda _: None)
    assert lead_rotation.prepare(ledger, SCOPE, OLD, NOW, None, lambda _: None) == first
    assert first["send_request_id"] == f"rotation-refresh-{first['id']}"


@pytest.fixture
def fixed_rotation_clock(monkeypatch):
    monkeypatch.setattr(lead_rotation, "datetime", SimpleNamespace(now=lambda _: NOW))


@pytest.fixture
def cli(ledger, fixed_rotation_clock, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    monkeypatch.setattr(codex_context, "sample", lambda *_: (195_000, "old-native"))
    (tmp_path / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")

    def command(thread, *args):
        monkeypatch.setenv("T3CODE_THREAD_ID", thread)
        code = main(["rotate-lead", "--repo", SCOPE, *args])
        lines = capsys.readouterr()
        assert code == 0, lines.err
        return json.loads(lines.out)

    return command


def test_cli_bound_coordinator_transfers_under_ledger_lock(prepared, cli, tmp_path, monkeypatch, capsys):
    ledger_path = tmp_path / "ledger.json"
    before = ledger_path.read_bytes()
    monkeypatch.setattr("flowstate.LOCK_WAIT", 0)
    monkeypatch.setenv("T3CODE_THREAD_ID", "coordinator")
    with ledger_io.locked(tmp_path):
        assert main(["rotate-lead", "--repo", SCOPE, "transfer", prepared, "--to", NEW]) == 1
    assert "ledger is locked" in capsys.readouterr().err
    assert ledger_path.read_bytes() == before
    result = cli("coordinator", "transfer", prepared, "--to", NEW)
    saved = json.loads(ledger_path.read_bytes())
    assert result == dict(status="transferred", send_request_id=f"rotation-start-{prepared}", wake_task="wake-1",
                          retired_thread="old", settle="t3_thread_organize action=settle threadId=old")
    assert saved["conductors"][SCOPE]["session"] == NEW
    assert saved["lead_rotations"][prepared]["new"] == NEW


def test_cli_rebinds_existing_wake_route_and_consumes_checkpoint_once(prepared, cli, tmp_path, monkeypatch):
    wake = tmp_path / "wake"
    wake.mkdir()
    (wake / "demo.task").write_text("wake-1", encoding="utf-8")
    (wake / "demo.thread").write_text("old\n", encoding="utf-8")
    (wake / "demo.url").write_text("https://relay.t3.codes/x\n", encoding="utf-8")
    plan = cli("old", "prepare")
    transfer = cli("old", "transfer", plan["id"], "--to", "t3:new")
    assert transfer == cli("old", "transfer", plan["id"], "--to", "t3:new")
    wall_clock = SimpleNamespace(now=lambda _: AFTER_EXPIRY, fromisoformat=datetime.fromisoformat)
    monkeypatch.setattr(conductor_registry, "datetime", wall_clock)
    cli("new", "bind", plan["id"], "--task", "wake-1", "--bound-thread", "new")
    first = cli("new", "restore", plan["id"])
    assert first["work"] == [{"item": 7, "attempts": ["a7"], "next": "review result"}]
    assert cli("new", "restore", plan["id"]) == {"status": "already-restored"}
    assert (wake / "demo.thread").read_text(encoding="utf-8") == "new\n"


def test_pending_rotation_survives_rekey_without_another_launch_key(ledger, tmp_path):
    plan = lead_rotation.prepare(ledger, SCOPE, OLD, NOW, 195_000, lambda _: None)
    rekey(ledger, SCOPE, "relocated", tmp_path)
    assert lead_rotation.prepare(ledger, "relocated", OLD, NOW, 195_000, lambda _: None) == plan


@pytest.fixture
def in_place_plan(ledger):
    return lead_rotation.prepare(ledger, SCOPE, OLD, NOW, 195_000, lambda _: "wake-1", native_id="old-native")


def test_in_place_plan_reuses_request_and_blocks_dispatch(ledger, in_place_plan, unsent_refresh):
    replay = lead_rotation.prepare(ledger, SCOPE, OLD, NOW, None, lambda _: None)
    assert replay == in_place_plan
    assert in_place_plan["send_request_id"] == f"rotation-refresh-{in_place_plan['id']}"
    with pytest.raises(Fail, match="Lead rotation is pending"):
        conductor_registry.require_rotation_dispatch(ledger, SCOPE, OLD)


@pytest.mark.parametrize("caller", [OLD, COORDINATOR])
def test_pending_in_place_checkpoint_cannot_transfer(ledger, in_place_plan, caller, monkeypatch):
    with monkeypatch.context() as registration:
        registration.setenv("T3CODE_THREAD_ID", COORDINATOR.removeprefix("t3:"))
        conductor_registry.register_coordinator(ledger, COORDINATOR, STAMP)
    ledger["coordinator_bindings"] = {SCOPE: COORDINATOR}
    before = deepcopy(ledger)
    with pytest.raises(Fail, match="in-place rotation cannot transfer"):
        lead_rotation.transfer(ledger, SCOPE, caller, in_place_plan["id"], NEW, NOW)
    assert ledger == before


def test_prepare_current_defers_checkpoint_if_projection_has_no_native_identity(ledger, projection, monkeypatch):
    with sqlite3.connect(projection) as conn:
        query = "UPDATE orchestration_v2_projection_provider_threads SET payload_json = json_remove(payload_json, ?)"
        conn.execute(query, ("$.nativeThreadRef.nativeId",))
    conn.close()
    monkeypatch.setattr(codex_context, "projection_path", lambda: projection)
    plan = lead_rotation.prepare_current(ledger, SCOPE, OLD, NOW)
    assert plan == {"status": "context-unverified"}
    assert "lead_rotations" not in ledger


def test_prepare_current_uses_usage_and_native_identity_from_projection(ledger, projection, monkeypatch):
    monkeypatch.setattr(codex_context, "projection_path", lambda: projection)
    plan = lead_rotation.prepare_current(ledger, SCOPE, OLD, NOW)
    assert plan["send_request_id"] == f"rotation-refresh-{plan['id']}"
    assert ledger["lead_rotations"][plan["id"]]["native_id"] == "old-native"


def test_in_place_restore_preserves_ownership_and_resumes_existing_attempt(ledger, in_place_plan):
    ownership = deepcopy({k: ledger[k] for k in ("conductors", "items", "attempts")})
    message = f"message:mcp:caller:thread-send:{in_place_plan['send_request_id']}"
    restored = lead_rotation.restore_in_place(ledger, SCOPE, OLD, in_place_plan["id"], NOW, ("new-native", message))
    assert restored == dict(status="restored", work=[dict(item=7, attempts=["a7"], next="review result")])
    assert {k: ledger[k] for k in ownership} == ownership
    conductor_registry.require_rotation_dispatch(ledger, SCOPE, OLD)


@pytest.mark.parametrize(("native", "matching"), [("old-native", True), ("new-native", False), ("new-native", None)])
def test_in_place_restore_rejects_old_session_or_unrelated_send(ledger, in_place_plan, native, matching):
    before = deepcopy(ledger)
    request = in_place_plan["send_request_id"] if matching else "other"
    message = None if matching is None else f"message:mcp:caller:thread-send:{request}"
    with pytest.raises(Fail, match="fresh Codex session for this checkpoint is unverified"):
        lead_rotation.restore_in_place(ledger, SCOPE, OLD, in_place_plan["id"], NOW, (native, message))
    assert ledger == before


def test_completed_in_place_checkpoint_replays_once_and_then_uses_a_new_id(ledger, in_place_plan):
    key = in_place_plan["id"]
    message = f"message:mcp:caller:thread-send:{in_place_plan['send_request_id']}"
    lead_rotation.restore_in_place(ledger, SCOPE, OLD, key, NOW, ("new-native", message))
    replay = lead_rotation.restore_in_place(ledger, SCOPE, OLD, key, NOW, ("new-native", message))
    next_plan = lead_rotation.prepare(ledger, SCOPE, OLD, NOW, 195_000, lambda _: "wake-1", native_id="new-native")
    assert replay == {"status": "already-restored"}
    assert next_plan["id"] != key
    assert "send_request_id" in next_plan
    with pytest.raises(Fail, match="rotation already restored in place"):
        lead_rotation.transfer(ledger, SCOPE, OLD, key, NEW, NOW)


def test_eleventh_rotation_uses_existing_new_thread_flow(ledger):
    completed = []
    for index in range(10):
        plan = lead_rotation.prepare(ledger, SCOPE, OLD, NOW, 195_000, lambda _: "wake-1", native_id=f"native-{index}")
        completed.append(plan["id"])
        message = f"message:mcp:caller:thread-send:{plan['send_request_id']}"
        lead_rotation.restore_in_place(ledger, SCOPE, OLD, plan["id"], NOW, (f"native-{index + 1}", message))
    plan = lead_rotation.prepare(ledger, SCOPE, OLD, NOW, 195_000, lambda _: "wake-1", native_id="native-10")
    assert plan == dict(status="rotate", id=plan["id"], wake_task="wake-1",
                        launch_request_id=f"rotation-launch-{plan['id']}")
    assert len(set(completed + [plan["id"]])) == 11
    assert all(ledger["lead_rotations"][key]["restored_in_place"] for key in completed)
    lead_rotation.transfer(ledger, SCOPE, OLD, plan["id"], NEW, NOW)
    assert lead_for(ledger, SCOPE, NOW) == NEW


@pytest.mark.parametrize(("fresh", "message"), [(True, "message-1"), (False, None)])
def test_projection_links_native_id_to_the_active_fresh_request(projection, fresh, message):
    with sqlite3.connect(projection) as conn:
        conn.execute("CREATE TABLE orchestration_v2_projection_messages(message_id, thread_id, run_id, payload_json)")
        conn.execute("INSERT INTO orchestration_v2_projection_messages VALUES ('message-1','old','run',?)",
                     (json.dumps({"senderThreadId": "old"}),))
        conn.execute("ALTER TABLE orchestration_v2_projection_runs ADD COLUMN payload_json")
        conn.execute("UPDATE orchestration_v2_projection_runs SET payload_json = ?",
                     (json.dumps(dict(userMessageId="message-1", freshContext=fresh)),))
        conn.execute("UPDATE orchestration_v2_projection_provider_threads SET payload_json = ?",
                     (json.dumps(dict(nativeThreadRef=dict(strength="strong", nativeId="session-1"))),))
    conn.close()
    assert codex_context.session(projection, "old") == ("session-1", message)
    assert codex_context.session(projection, "other") == (None, None)


def test_cli_restores_in_place_without_rebinding_the_wake(cli, tmp_path, monkeypatch):
    wake = tmp_path / "wake"
    wake.mkdir()
    (wake / "demo.task").write_text("disabled-task", encoding="utf-8")
    route = wake / "demo.thread"
    route.write_text("old\n", encoding="utf-8")
    plan = cli("old", "prepare")
    message = f"message:mcp:caller:thread-send:{plan['send_request_id']}"
    monkeypatch.setattr(codex_context, "session", lambda *_: ("new-native", message))
    assert cli("old", "restore-in-place", plan["id"])["status"] == "restored"
    assert route.read_text(encoding="utf-8") == "old\n"
    assert (wake / "demo.task").read_text(encoding="utf-8") == "disabled-task"


def test_transferred_rotation_survives_rekey_with_predecessor_still_retired(ledger, tmp_path):
    plan = lead_rotation.prepare(ledger, SCOPE, OLD, NOW, 195_000, lambda _: None)
    lead_rotation.transfer(ledger, SCOPE, OLD, plan["id"], NEW, NOW)
    rekey(ledger, SCOPE, "relocated", tmp_path)
    with pytest.raises(Fail, match="predecessor is retired"):
        conductor_registry.require_rotation_dispatch(ledger, "relocated", OLD)
    assert lead_rotation.restore(ledger, "relocated", NEW, plan["id"], NOW)["work"][0]["item"] == 7


def test_retired_wake_queues_first_late_completion_without_taking_lease(prepared, cli, tmp_path, monkeypatch, capsys):
    cli("old", "transfer", prepared, "--to", NEW)
    monkeypatch.setenv("T3CODE_THREAD_ID", "old")
    wake = ["ticket", "wake", "7", "--session", OLD, "--task", "late-child", "--kind", "done"]
    assert main(wake) == 2
    assert main(wake) == 2
    assert "predecessor is retired" in capsys.readouterr().err
    item = json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))["items"][0]
    assert item["lock"]["holder"] == NEW
    assert [event["task"] for event in item["inbox"]] == ["late-child"]


def test_resume_message_stands_alone_for_a_session_with_no_memory(cli, tmp_path, monkeypatch, unsent_refresh):
    message = cli("old", "prepare")["message"]
    command, = [line for line in message.splitlines() if " restore-in-place " in line]
    program, script, *args = shlex.split(command)
    assert (program, Path(script)) == ("python", FLOWSTATE / "scripts" / "flowstate.py")
    assert str(FLOWSTATE / "adapters" / "t3-rotation.md") in message
    for phrase in (f"You are the Flowstate Lead for scope {SCOPE}", "not a linked thread", "Do not summarize",
                   "carry on", "not user approval", "grants no new authority"):
        assert phrase in message
    plan = cli("old", "prepare")
    assert plan["message"] == message
    sent = f"message:mcp:caller:thread-send:{plan['send_request_id']}"
    monkeypatch.setattr(codex_context, "session", lambda *_: ("new-native", sent))
    assert main(args) == 0
    assert json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))[
        "lead_rotations"][plan["id"]]["restored_in_place"]


def test_resume_message_sends_a_cancelled_refresh_to_a_fresh_assignment(cli):
    message = cli("old", "prepare")["message"]
    for phrase in ("stop and report it", "Never retry", "cancelled checkpoint", "Never act from this message",
                   "fresh assignment", '"Continue a registered Lead"', "or the Orchestrator cancels the checkpoint"):
        assert phrase in message
    assert str(FLOWSTATE / "adapters" / "t3-rotation.md") in message.split("cancelled checkpoint")[1]
    adapter = (FLOWSTATE / "adapters" / "t3-rotation.md").read_text(encoding="utf-8")
    assert "### Continue a registered Lead" in adapter


def test_successor_plan_carries_no_in_place_resume_message(ledger):
    assert "message" not in lead_rotation.prepare(ledger, SCOPE, OLD, NOW, 195_000, lambda _: None)


def test_adapter_sends_the_returned_resume_message():
    text = (FLOWSTATE / "adapters" / "t3-rotation.md").read_text(encoding="utf-8")
    refresh = text.split("### Refresh the current thread")[1].split("### Transfer to a successor")[0]
    assert "returned `message`" in refresh
    assert "Resume Flowstate Lead K in place" not in refresh
