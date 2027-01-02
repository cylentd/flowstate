"""Late EA wakes and retries identified by their canonical event."""
import json
from pathlib import Path

import pytest
from _ea_helpers import OTHER_SHA, SHA, STALE, mapped, portfolio, release_ready  # noqa: F401
from test_ea_portfolio import report

SKILLS = Path(__file__).resolve().parents[2]
STAGING_WAKE = "sample-app-2030-pr79-owner-staging-d5177dc"
TERMINAL_WAKE = "flowstate-2034-t3contract-pass-7db697ce"
QUESTION = "Should staging advance?"


def inbox(world, event=None):
    args = ("--event", event) if event else ()
    return json.loads(world.ok("ea-inbox", *args, thread="ea"))


def decision(world, event, text=QUESTION, *flags, thread="orch"):
    return json.loads(world.ok(*report(event, "decision", text), *flags, thread=thread))


@pytest.mark.parametrize("event", [STAGING_WAKE, TERMINAL_WAKE])
def test_late_wake_after_a_sweep_is_quiet(mapped, event):
    mapped.ok(*report(event), thread="orch")
    mapped.ok("ea-ack", event, thread="ea")
    ack = mapped.data()["ea_events"][event]["ack"]
    before = mapped.path.read_bytes()
    assert inbox(mapped, event)["wake_event"] == {
        "id": event, "state": "acknowledged", "quiet_noop": True, "ack": ack,
    }
    mapped.ok("ea-ack", event, thread="ea")
    assert mapped.path.read_bytes() == before


@pytest.mark.usefixtures("release_ready")
def test_open_owner_ask_does_not_repeat_a_late_staging_wake(mapped):
    ask = mapped.ask("--decision", "prod-release", "--candidate", SHA)
    decision(mapped, STAGING_WAKE, f"Owner decision #{ask} for {SHA}")
    mapped.ok("ea-ack", STAGING_WAKE, thread="ea")
    box = inbox(mapped, STAGING_WAKE)
    assert box["wake_event"]["quiet_noop"] is True
    assert box["events"] == []
    assert [row["id"] for row in box["ask_the_user"]] == [int(ask)]


def test_late_wake_surfaces_only_the_fresh_event(mapped):
    decision(mapped, STAGING_WAKE)
    mapped.ok("ea-ack", STAGING_WAKE, thread="ea")
    decision(mapped, "fresh")
    box = inbox(mapped, STAGING_WAKE)
    assert box["wake_event"]["state"] == "acknowledged"
    assert box["wake_event"]["quiet_noop"] is False
    assert [row["id"] for row in box["events"]] == ["fresh"]


def test_late_wake_leaves_a_fresh_challenge_actionable(mapped):
    decision(mapped, STAGING_WAKE)
    mapped.ok("ea-ack", STAGING_WAKE, thread="ea")
    item = mapped.ask("--decision", "priority")
    mapped.ok("challenge", item, "--decision-id", "d1", "--conflict", "c", "--evidence", "e",
              "--alternative", "a", "--override-cost", "o", "--evidence-ref", "bench.json", thread="orch")
    box = inbox(mapped, STAGING_WAKE)
    assert box["wake_event"]["quiet_noop"] is False
    assert len(box["challenges"]) == 1


@pytest.mark.parametrize(("event", "state"), [("fresh", "pending"), ("missing", "unknown")])
def test_inbox_distinguishes_pending_and_unknown_wakes(mapped, event, state):
    decision(mapped, "fresh")
    old_box = inbox(mapped)
    assert set(old_box) == {"events", "challenges", "ea_may_answer", "ask_the_user", "more"}
    assert inbox(mapped, event) == {
        **old_box, "wake_event": {"id": event, "state": state, "quiet_noop": False},
    }


def test_retry_with_a_different_id_reconciles_after_orchestrator_rotation(mapped):
    original = decision(mapped, "first")
    mapped.ok("ea-ack", "first", thread="ea")
    mapped.edit(lambda data: data["coordinators"]["t3:orch"].update(seen=STALE))
    mapped.ok("orchestrator", "--session", "App t3:own", "--path", mapped.roots["app"],
              "--reports-to", "t3:ea", thread="own")
    retried = decision(mapped, "retry", "Should  staging advance?", "--duplicate-of", "first", thread="own")
    assert retried["id"] == original["id"]
    assert "ack" in retried
    assert list(mapped.data()["ea_events"]) == ["first"]
    assert mapped.sent.call_count == 1


def test_explicit_duplicate_of_pending_event_keeps_original_row(mapped):
    mapped.edit(lambda data: data["executives"]["t3:ea"].update(seen=STALE))
    first = decision(mapped, "first")
    assert first["status"] == "pending"
    assert decision(mapped, "retry", QUESTION, "--duplicate-of", "first") == first
    assert list(mapped.data()["ea_events"]) == ["first"]
    mapped.sent.assert_not_called()


@pytest.mark.parametrize("status", ["sending", "uncertain"])
def test_duplicate_cannot_reassign_an_inflight_or_uncertain_send(mapped, status):
    mapped.sent.return_value = ("uncertain", "timed out")
    decision(mapped, "first")
    mapped.edit(lambda data: data["ea_events"]["first"].update(status=status))
    original = mapped.data()["ea_events"]["first"]
    mapped.ok("ea", "--session", "EA t3:ea2", "--replace", thread="ea2")
    assert decision(mapped, "retry", QUESTION, "--duplicate-of", "first") == original
    assert original["thread_id"] == "ea"
    assert mapped.sent.call_count == 1


@pytest.mark.parametrize(("first", "second", "acked"), [
    ("decision-1", "decision-2", False),
    ("ask-1", "ask-2", False),
    (SHA, OTHER_SHA, False),
    ("recurrence-1", "recurrence-2", True),
])
def test_same_wording_without_verified_identity_still_delivers(mapped, first, second, acked):
    decision(mapped, first)
    if acked:
        mapped.ok("ea-ack", first, thread="ea")
    assert decision(mapped, second)["id"] == second
    assert [row["id"] for row in inbox(mapped)["events"]] == ([second] if acked else [first, second])
    assert mapped.sent.call_count == 2


@pytest.mark.parametrize(("kind", "text"), [("terminal", QUESTION), ("decision", f"{QUESTION} {OTHER_SHA}")])
def test_duplicate_reference_cannot_merge_different_content(mapped, kind, text):
    decision(mapped, "first")
    bad = mapped(*report("second", kind, text), "--duplicate-of", "first", thread="orch")
    assert (bad.code, "same project, kind and text" in bad.err) == (2, True)
    assert json.loads(mapped.ok(*report("second", kind, text), thread="orch"))["id"] == "second"
    assert mapped.sent.call_count == 2


def test_duplicate_reference_cannot_merge_different_projects(mapped):
    decision(mapped, "first")
    mapped.ok("launch-orchestrator", "adopt", "--orchestrator", "t3:rogue", "--path", mapped.roots["other"], thread="ea")
    bad = mapped(*report("other", "decision", QUESTION), "--duplicate-of", "first", thread="rogue")
    assert (bad.code, "same project, kind and text" in bad.err) == (2, True)
    assert decision(mapped, "other", thread="rogue")["id"] == "other"
    assert mapped.sent.call_count == 2


@pytest.mark.parametrize("path", ["flowstate/adapters/t3-ea.md", "ea/SKILL.md"])
def test_ea_wake_rules_require_silence_before_preamble(path):
    instructions = (SKILLS / path).read_text(encoding="utf-8")
    assert "fs ea-inbox --event EVENT_ID" in instructions
    assert "quiet_noop" in instructions and "zero Owner-visible output" in instructions
    assert "including any preamble" in instructions and "Owner ask remains open" in instructions
