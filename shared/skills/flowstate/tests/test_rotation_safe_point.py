"""Exercise the ordinary role entry commands against a private portfolio."""
import json

import pytest
from _ea_helpers import host_ids, mapped, portfolio  # noqa: F401
from flowstate_core.constants import ROTATE_HOST_RUNS, STANDING_ROTATION


def due(world, summary="First"):
    return json.loads(world.ok("rotate-orchestrator", "check", "--run-count", ROTATE_HOST_RUNS,
                               "--summary", summary, thread="orch"))


def inbox(world, thread="ea", *args):
    return json.loads(world.ok("ea-inbox", *args, thread=thread))


@pytest.fixture
def acknowledged(mapped):
    row = due(mapped)
    event = f"rotation-{row['id']}"
    mapped.ok("ea-ack", event, thread="ea")
    original = mapped.data()["ea_events"]
    latest = due(mapped, "Updated")
    return event, original, latest


def test_acknowledged_checkpoint_stays_visible_without_another_wake(mapped, acknowledged):
    event, original, latest = acknowledged
    assert inbox(mapped, "ea", "--event", event)["wake_event"]["quiet_noop"]
    before = mapped.path.read_bytes()
    result = inbox(mapped)
    assert result == inbox(mapped)
    assert mapped.path.read_bytes() == before
    assert result["events"] == []
    work, = result["due_rotations"]
    assert work == {key: latest[key] for key in ("id", "old", "project", "due", "launch_request_id")}


def test_acknowledged_checkpoint_follows_the_ea_until_transfer(mapped, acknowledged):
    _, original, _ = acknowledged
    work, = inbox(mapped)["due_rotations"]
    mapped.ok("launch-ea", "prepare", "--authorized-by", STANDING_ROTATION, thread="ea")
    successor = "mcp:launch:second"
    mapped.ok("ea", "--session", f"EA t3:{successor}", "--replace", "--from-ea", "t3:ea",
              "--authorized-by", STANDING_ROTATION, thread=successor)
    assert inbox(mapped, successor)["due_rotations"] == [work]
    assert mapped.data()["ea_events"] == original
    mapped.sent.assert_called_once()
    mapped.ok("rotate-orchestrator", "transfer", work["id"], "--to", "t3:next", "--path", mapped.roots["app"],
              "--authorized-by", STANDING_ROTATION, *host_ids("app"), thread=successor)
    assert not inbox(mapped, successor).get("due_rotations")


@pytest.mark.parametrize("change", [{"seen": "2000-01-01T00:00:00Z"}, {"reports_to": "t3:other"},
                                    {"project_binding": "other"}])
def test_only_live_bound_checkpoints_are_actionable(mapped, change):
    due(mapped)
    assert inbox(mapped)["due_rotations"]
    mapped.edit(lambda data: data["coordinators"]["t3:orch"].update(change))
    assert not inbox(mapped).get("due_rotations")


@pytest.mark.parametrize("thread", ["ea", "orch"])
@pytest.mark.parametrize("runs,flags,status", [
    (ROTATE_HOST_RUNS - 1, ["--quiet"], "below-threshold"),
    (ROTATE_HOST_RUNS, ["--quiet"], "due"),
    (ROTATE_HOST_RUNS - 1, ["--plan-low", "--quiet"], "due"),
    (ROTATE_HOST_RUNS, ["--busy"], "wait-for-quiet"),
])
def test_active_turn_guidance_is_read_only(mapped, thread, runs, flags, status):
    before = mapped.path.read_bytes()
    result = json.loads(mapped.ok("rotate-orchestrator", "status", "--run-count", runs, *flags, thread=thread))
    assert result["status"] == status
    if status == "due":
        assert result["next"] == ("launch-ea prepare" if thread == "ea" else "rotate-orchestrator check")
    assert mapped.path.read_bytes() == before
    mapped.sent.assert_not_called()
