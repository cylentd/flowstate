"""Offline CLI regressions for Coordinator rotation and authority."""
import json
import os
from contextlib import contextmanager

import pytest
from _fresh_helpers import run, sandbox_env
from test_coordinator_rotation import (
    SCRIPT, STALE, checkout, isolated_main, ledger_cli, other_checkout, prepare, registered,
    reply, rotation_cli, routed, saved, stdout, ticket_open, transfer,
)  # noqa: F401


def test_launched_lead_reply_guard_still_recognizes_retired_coordinator(routed, checkout, tmp_path):
    call, path = routed
    env = sandbox_env(tmp_path)
    env.update(FLOWSTATE_DIR=str(path.parent), AGENT_HOOK_WARN_LOG=str(tmp_path / "warn.jsonl"))
    snippet = ("from flowstate.hooks.lead_reply import ENFORCE_FROM, decide; "
               "out = decide({'last_assistant_message': 'Should I land?'}, 'alpha', ENFORCE_FROM); "
               "print((out or {}).get('decision'))")
    env["PYTHONPATH"] += os.pathsep + str(SCRIPT.parents[2])
    assert stdout(run(["-c", snippet], env, checkout)) == "block"
    reply(transfer(call, prepare(call)))
    assert stdout(run(["-c", snippet], env, checkout)) == "block"
    retired = call("coordinator", "--session", "Coordinator t3:old", thread="old")
    assert retired.returncode == 2 and "settled" in retired.stderr


def test_claim_without_a_store_creates_nothing(rotation_cli):
    call, path = rotation_cli
    assert reply(call("rotate-coordinator", "claim", thread="fresh")) == {"status": "no-checkpoint"}
    assert not path.parent.exists()


def test_claim_with_only_another_project_checkpoint_never_takes_lock(
    registered, other_checkout, isolated_main, ledger_cli, monkeypatch, capsys,
):
    call, path = registered
    reply(call("rotate-coordinator", "prepare", "--summary", "Other project", thread="old", cwd=other_checkout))
    before = path.read_bytes()
    monkeypatch.setattr(ledger_cli, "LOCK_WAIT", 0)
    with ledger_cli.ledger_io.locked(path.parent):
        assert isolated_main(path, "fresh", ["rotate-coordinator", "claim"]) == 0
    assert json.loads(capsys.readouterr().out) == {"status": "no-checkpoint"}
    assert path.read_bytes() == before


@pytest.fixture(params=["consumed", "replaced"])
def rival_claims_at_lock(registered, ledger_cli, monkeypatch, request):
    call, path = registered
    original_lock = ledger_cli.locked
    after_rival = {}

    @contextmanager
    def rival_claims_before_lock():
        reply(call("rotate-coordinator", "claim", thread="rival"))
        if request.param == "replaced":
            prepare(call, "rival")
        after_rival["ledger"] = path.read_bytes()
        with original_lock():
            yield

    monkeypatch.setattr(ledger_cli, "locked", rival_claims_before_lock)
    return after_rival


def test_claim_rechecks_pending_checkpoint_under_lock(registered, rival_claims_at_lock, isolated_main, capsys):
    call, path = registered
    prepare(call)
    assert isolated_main(path, "fresh", ["rotate-coordinator", "claim"]) == 2
    output = capsys.readouterr()
    assert output.out == "" and "Orchestrator checkpoint changed before claim" in output.err
    assert path.read_bytes() == rival_claims_at_lock["ledger"]
    assert saved(path)["coordinators"]["t3:rival"]["predecessor"] == "t3:old"
    assert "t3:fresh" not in saved(path)["coordinators"]
