"""Cancellation at the Lead rotation CLI and ledger boundaries."""
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest
from test_codex_rotation import (
    AFTER_EXPIRY, COORDINATOR, NEW, NOW, OLD, SCOPE, STAMP, cli, fixed_rotation_clock,
    ledger, prepared,
)

from flowstate import main
from flowstate_core import codex_context, conductor_registry, lead_rotation, ledger_io
from flowstate_core.conductor_registry import Fail


def test_cli_cancel_retains_checkpoint_and_records_actor_and_time(prepared, cli, tmp_path):
    path = tmp_path / "ledger.json"
    before = json.loads(path.read_bytes())

    assert cli("coordinator", "cancel", prepared) == {"status": "abandoned", "id": prepared}

    before["lead_rotations"][prepared]["abandoned"] = {"by": COORDINATOR, "at": STAMP}
    assert json.loads(path.read_bytes()) == before


def test_cli_cancel_obeys_ledger_lock(prepared, cli, tmp_path, monkeypatch, capsys):
    path = tmp_path / "ledger.json"
    before = path.read_bytes()
    monkeypatch.setattr("flowstate.LOCK_WAIT", 0)
    monkeypatch.setenv("T3CODE_THREAD_ID", "coordinator")

    with ledger_io.locked(tmp_path):
        assert main(["rotate-lead", "--repo", SCOPE, "cancel", prepared]) == 1

    assert "ledger is locked" in capsys.readouterr().err
    assert path.read_bytes() == before


@pytest.mark.parametrize(("caller", "scope", "bindings", "now", "message"), [
    ("old", SCOPE, {SCOPE: COORDINATOR}, NOW, "caller is not the scope's live bound Orchestrator"),
    ("coordinator", SCOPE, {}, NOW, "caller is not the scope's live bound Orchestrator"),
    ("coordinator", SCOPE, {SCOPE: COORDINATOR}, AFTER_EXPIRY, "caller is not the scope's live bound Orchestrator"),
    ("coordinator", "other", {"other": COORDINATOR}, NOW, "rotation does not belong to the scope"),
])
def test_cli_cancel_rejects_wrong_authority_or_scope(
    prepared, ledger, cli, caller, scope, bindings, now, message, monkeypatch, tmp_path, capsys,
):
    ledger["conductors"]["other"] = dict(session="t3:other", seen=STAMP)
    ledger["coordinator_bindings"] = bindings
    path = tmp_path / "ledger.json"
    before = json.dumps(ledger).encode()
    path.write_bytes(before)
    monkeypatch.setenv("T3CODE_THREAD_ID", caller)
    monkeypatch.setattr(lead_rotation, "datetime", SimpleNamespace(now=lambda _: now))

    assert main(["rotate-lead", "--repo", scope, "cancel", prepared]) == 2
    assert capsys.readouterr().err.strip() == f"conductor-ledger: {message}"
    assert path.read_bytes() == before


@pytest.mark.parametrize(("phase", "value"), [
    ("new", NEW), ("restored", STAMP), ("restored_in_place", STAMP),
    ("abandoned", {"by": COORDINATOR, "at": STAMP}),
])
def test_cli_cancel_rejects_nonpending_checkpoint(prepared, ledger, cli, phase, value, monkeypatch, tmp_path, capsys):
    ledger["lead_rotations"][prepared][phase] = value
    path = tmp_path / "ledger.json"
    before = json.dumps(ledger).encode()
    path.write_bytes(before)
    monkeypatch.setenv("T3CODE_THREAD_ID", "coordinator")

    assert main(["rotate-lead", "--repo", SCOPE, "cancel", prepared]) == 2
    assert capsys.readouterr().err.strip() == "conductor-ledger: rotation is no longer pending"
    assert path.read_bytes() == before


def test_dispatch_resumes_after_cli_cancel_and_can_prepare_a_new_rotation(prepared, cli, tmp_path, monkeypatch):
    cli("coordinator", "cancel", prepared)
    path = tmp_path / "ledger.json"
    before = path.read_bytes()
    monkeypatch.setattr(codex_context, "sample", lambda *_: (189_999, "old-native"))

    assert lead_rotation.check_dispatch_gate("old", NOW) is None
    assert path.read_bytes() == before

    plan = lead_rotation.prepare(ledger_io.load(path), SCOPE, OLD, NOW, 195_000, lambda _: None, native_id="old-native")
    assert plan["id"] != prepared
    assert plan["send_request_id"] == f"rotation-refresh-{plan['id']}"


@pytest.mark.parametrize("caller", [OLD, COORDINATOR])
def test_abandoned_transfer_cannot_move_ownership(prepared, cli, tmp_path, caller):
    cli("coordinator", "cancel", prepared)
    data = ledger_io.load(tmp_path / "ledger.json")
    before = deepcopy(data)

    with pytest.raises(Fail, match="rotation was abandoned") as failure:
        lead_rotation.transfer(data, SCOPE, caller, prepared, NEW, NOW)

    assert failure.value.code == 2
    assert data == before


@pytest.fixture
def bound_refresh_checkpoint(cli, tmp_path, monkeypatch):
    plan = cli("old", "prepare")
    data = ledger_io.load(tmp_path / "ledger.json")
    with monkeypatch.context() as caller:
        caller.setenv("T3CODE_THREAD_ID", COORDINATOR.removeprefix("t3:"))
        conductor_registry.register_coordinator(data, COORDINATOR, STAMP)
    data["coordinator_bindings"] = {SCOPE: COORDINATOR}
    ledger_io.save(data, tmp_path / "ledger.json")
    return plan


def test_abandoned_refresh_cannot_restore_with_matching_fresh_session(bound_refresh_checkpoint, cli, tmp_path):
    plan = bound_refresh_checkpoint
    cli("coordinator", "cancel", plan["id"])
    data = ledger_io.load(tmp_path / "ledger.json")
    before = deepcopy(data)
    message = f"message:mcp:caller:thread-send:{plan['send_request_id']}"

    with pytest.raises(Fail, match="rotation was abandoned") as failure:
        lead_rotation.restore_in_place(data, SCOPE, OLD, plan["id"], NOW, ("new-native", message))

    assert failure.value.code == 2
    assert data == before


def test_successor_cannot_restore_abandoned_checkpoint_from_an_earlier_attempt(prepared, cli, tmp_path):
    cli("coordinator", "cancel", prepared)
    data = ledger_io.load(tmp_path / "ledger.json")
    plan = lead_rotation.prepare(data, SCOPE, OLD, NOW, 195_000, lambda _: None)
    lead_rotation.transfer(data, SCOPE, OLD, plan["id"], NEW, NOW)
    before = deepcopy(data)

    with pytest.raises(Fail, match="rotation does not belong to the caller") as failure:
        lead_rotation.restore(data, SCOPE, NEW, prepared, NOW)

    assert failure.value.code == 2
    assert data == before
    assert lead_rotation.restore(data, SCOPE, NEW, plan["id"], NOW)["status"] == "restored"


def test_abandoned_checkpoint_does_not_consume_final_in_place_refresh(prepared, cli, tmp_path):
    cli("coordinator", "cancel", prepared)
    data = ledger_io.load(tmp_path / "ledger.json")
    rotations = data["lead_rotations"]
    rotations.update({
        f"completed-{i}": dict(scope=SCOPE, old=OLD, restored_in_place=STAMP)
        for i in range(9)
    })

    plan = lead_rotation.prepare(data, SCOPE, OLD, NOW, 195_000, lambda _: None, native_id="old-native")

    assert plan["send_request_id"] == f"rotation-refresh-{plan['id']}"
