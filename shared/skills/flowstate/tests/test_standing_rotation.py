"""The standing rotation authorization: the same role moves to a fresh thread without a new Owner message."""
import json
from pathlib import Path

import pytest
from _ea_helpers import HOST, host_ids, mapped, portfolio, vacant  # noqa: F401
from flowstate_core.constants import ROTATE_HOST_RUNS, STANDING_ROTATION
from flowstate_core.worker_routing import MODES, NORMAL

HOOKS = Path(__file__).resolve().parents[3] / "hooks"
RULE = Path(__file__).resolve().parents[1] / "adapters" / "t3-rotation.md"
NEXT, AFTER = "mcp:launch:next", "mcp:launch:after"


def test_the_rotation_adapter_names_the_authorization_agents_pass():
    assert f"`{STANDING_ROTATION}`" in RULE.read_text(encoding="utf-8")


def prepare_ea(world, thread):
    return json.loads(world.ok("launch-ea", "prepare", "--authorized-by", STANDING_ROTATION, thread=thread))


def enter(world, thread, sender):
    return world("ea", "--session", f"EA t3:{thread}", "--replace", "--from-ea", f"t3:{sender}",
                 "--authorized-by", STANDING_ROTATION, thread=thread)


@pytest.fixture
def gate(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(HOOKS))
    monkeypatch.setenv("AGENT_HOOK_WARN_LOG", str(tmp_path / "warns.jsonl"))
    import t3_tool_gate
    return t3_tool_gate


def test_each_ea_generation_rotates_on_the_same_standing_authorization(mapped):
    prepare_ea(mapped, "ea")
    assert enter(mapped, NEXT, "ea").code == 0
    second = prepare_ea(mapped, NEXT)
    assert enter(mapped, AFTER, NEXT).code == 0
    saved = mapped.data()["ea_launches"][second["id"]]
    assert (saved["status"], saved["new"], saved["authorized_by"]) == ("registered", f"t3:{AFTER}", STANDING_ROTATION)


def test_the_hook_allows_the_standing_ea_successor_launch(mapped, gate):
    row = prepare_ea(mapped, "ea")
    call = {"tool_name": "mcp__t3-code__t3_thread_launch", "tool_input": {
        "clientRequestId": row["launch_request_id"], "environmentId": row["environment_id"],
        "projectId": row["project_id"]}}
    assert gate.decide(call, "ea", mapped.data, lambda: "") == ("allow", "")


def test_a_standing_successor_needs_the_predecessors_prepared_launch(mapped):
    before = mapped.path.read_bytes()
    done = enter(mapped, NEXT, "ea")
    assert (done.code, "no prepared EA successor launch" in done.err) == (7, True)
    assert mapped.path.read_bytes() == before


def transfer(world, row, new, message=STANDING_ROTATION):
    return ("rotate-orchestrator", "transfer", row["id"], "--to", f"t3:{new}", "--path", world.roots["app"],
            "--authorized-by", message, *host_ids("app"))


def rotate(world, old, new):
    row = json.loads(world.ok("rotate-orchestrator", "check", "--run-count", ROTATE_HOST_RUNS, "--summary", "Next", thread=old))
    world.ok(*transfer(world, row, new), thread="ea")
    return world.data()["coordinator_rotations"][row["id"]]


def checkpoint(world):
    return json.loads(world.ok("rotate-orchestrator", "prepare", "--summary", "Next", thread="orch"))


def test_the_standing_authorization_refuses_a_checkpoint_that_never_came_due(mapped):
    row = checkpoint(mapped)
    assert "not due" in mapped.refused(*transfer(mapped, row, "orch2"), thread="ea")


def test_a_prepared_checkpoint_comes_due_on_a_later_check(mapped):
    checkpoint(mapped)
    assert rotate(mapped, "orch", "orch2")["new"] == "t3:orch2"


def test_the_users_message_transfers_a_checkpoint_that_is_not_due(mapped):
    row = checkpoint(mapped)
    mapped.ok(*transfer(mapped, row, "orch2", "msg-9"), thread="ea")
    assert mapped.data()["coordinator_rotations"][row["id"]]["new"] == "t3:orch2"


def test_each_orchestrator_generation_rotates_on_the_same_standing_authorization(mapped):
    first, second = rotate(mapped, "orch", "orch2"), rotate(mapped, "orch2", "orch3")
    assert (first["new"], second["new"]) == ("t3:orch2", "t3:orch3")
    assert (second["authorized_by"], second["environment_id"]) == (STANDING_ROTATION, HOST["app"][0])


def test_the_standing_authorization_does_not_start_an_orchestrator(vacant):
    error = vacant.refused("launch-orchestrator", "prepare", "--path", vacant.roots["app"],
                           "--authorized-by", STANDING_ROTATION, thread="ea")
    assert "only rotates" in error


def test_the_standing_authorization_does_not_change_routing(mapped):
    mode = next(mode for mode in MODES if mode != NORMAL)
    error = mapped.refused("routing-set", mode, "--owner-quote", "Set it", "--message", STANDING_ROTATION, thread="ea")
    assert "only rotates" in error
