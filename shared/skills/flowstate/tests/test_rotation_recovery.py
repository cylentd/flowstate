"""The startup check must prove ownership without trusting arguments from the message."""
import json
import shlex
import sqlite3

import pytest
from test_antigravity_rotation import write_projection
from test_codex_rotation import NEW, OLD, SCOPE, cli, fixed_rotation_clock, ledger, prepared  # noqa: F401

from flowstate import main
from flowstate_core import codex_context


@pytest.fixture
def refresh(cli, tmp_path, monkeypatch):
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path))
    db = tmp_path / "userdata" / "statev2.sqlite"
    plan = cli("old", "prepare")
    message = f"message:mcp:sender:thread-send:{plan['send_request_id']}"
    write_projection(db, thread="old", provider="codex", native_id="next", fresh_context=True,
                     user_message_id=message)
    return plan, db


def test_self_send_can_check_before_acting_then_restore_once(refresh, tmp_path, capsys):
    plan, _ = refresh
    path = tmp_path / "ledger.json"
    before = path.read_bytes()
    commands = [shlex.split(s)[2:] for s in plan["message"].splitlines() if s.startswith("python ")]
    assert commands[0] == ["rotation-check"]
    assert main(commands[0]) == 0
    assert json.loads(capsys.readouterr().out) == dict(status="verified", scope=SCOPE, thread=OLD,
                                                      id=plan["id"], action="restore-in-place")
    assert path.read_bytes() == before
    assert main(commands[1]) == 0
    assert main(commands[0]) == 2


def test_foreign_sender_with_matching_request_cannot_restore(refresh, tmp_path, capsys):
    plan, db = refresh
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE orchestration_v2_projection_messages SET payload_json=?",
                     (json.dumps({"senderThreadId": "foreign"}),))
    conn.close()
    path = tmp_path / "ledger.json"
    before = path.read_bytes()
    assert main(["rotate-lead", "--repo", SCOPE, "restore-in-place", plan["id"]]) == 2
    assert "fresh Codex session for this checkpoint is unverified" in capsys.readouterr().err
    assert path.read_bytes() == before


def test_successor_checks_the_transferred_wake_before_binding(prepared, cli, monkeypatch, capsys):
    cli("old", "transfer", prepared, "--to", NEW)
    monkeypatch.setenv("T3CODE_THREAD_ID", "new")
    assert main(["rotation-check"]) == 0
    assert json.loads(capsys.readouterr().out) == dict(status="verified", scope=SCOPE, thread=NEW,
                                                      id=prepared, action="restore", wake_task="wake-1", old=OLD)
    monkeypatch.setenv("T3CODE_THREAD_ID", "old")
    assert main(["rotation-check"]) == 2
    assert "no unique pending" in capsys.readouterr().err


def test_prepare_in_the_new_session_cannot_offer_another_refresh(refresh, cli, monkeypatch):
    plan, _ = refresh
    monkeypatch.setattr(codex_context, "sample", lambda *_: (None, "next"))
    assert cli("old", "prepare") == dict(status="restore-required", id=plan["id"], check="rotation-check")


@pytest.mark.parametrize("status", ["running", "completed"])
def test_recorded_self_send_blocks_resend_even_without_a_new_native_sample(refresh, cli, status):
    plan, db = refresh
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE orchestration_v2_projection_runs SET status=?", (status,))
    conn.close()
    assert cli("old", "prepare") == dict(status="restore-required", id=plan["id"], check="rotation-check")


def test_native_change_before_send_preserves_the_request_without_allowing_restore(cli, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("T3CODE_HOME", str(tmp_path))
    plan = cli("old", "prepare")
    assert cli("old", "prepare") == dict(status="context-unverified", id=plan["id"])
    write_projection(tmp_path / "userdata" / "statev2.sqlite", thread="old", provider="codex", native_id="next",
                     fresh_context=False, user_message_id="message:user:plain")
    monkeypatch.setattr(codex_context, "sample", lambda *_: (None, "next"))
    again = cli("old", "prepare")
    assert main(["rotate-lead", "--repo", SCOPE, "restore-in-place", plan["id"]]) == 2
    assert "fresh Codex session for this checkpoint is unverified" in capsys.readouterr().err
    assert again["status"] == "rotate"
    assert again["send_request_id"] == plan["send_request_id"]


def test_transferred_lead_cannot_start_another_rotation_before_restore(prepared, cli):
    cli("old", "transfer", prepared, "--to", NEW)
    assert cli("new", "prepare") == dict(status="restore-required", id=prepared, check="rotation-check")


@pytest.mark.parametrize("field,value,reason", [
    ("provider", "antigravity", "unverified"), ("native_id", "next", "unverified"),
    ("abandoned", {"at": "2026-12-04T09:00:00Z"}, "no unique pending"),
])
def test_unverifiable_or_cancelled_startup_never_returns_verified(refresh, tmp_path, capsys, field, value, reason):
    plan, _ = refresh
    path = tmp_path / "ledger.json"
    ledger = json.loads(path.read_bytes())
    ledger["lead_rotations"][plan["id"]][field] = value
    path.write_text(json.dumps(ledger), encoding="utf-8")
    before = path.read_bytes()
    assert main(["rotation-check"]) == 2
    assert reason in capsys.readouterr().err
    assert path.read_bytes() == before
