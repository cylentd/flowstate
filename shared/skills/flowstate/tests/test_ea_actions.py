"""Standalone project decisions survive notification handling without becoming approvals."""
import json

import pytest
from _ea_helpers import LOOKS, SHA, UNAUTHORIZED, mapped, portfolio, release_ready  # noqa: F401
from flowstate_core.constants import EA_INBOX_ROWS
from test_ea_authority import approval
from test_ea_event_dedupe import inbox

EVIDENCE = dict(target="private", delta="New track vs live", excluded="Online mode", tester="Sam",
                tested="Opening lap", method="Played on phone", tested_build=SHA, bugs="Camera clips",
                walkthrough="https://example.test/lap")
BRIEF = dict(environment="Preview", build=SHA, baseline="Staging unknown", changes="Brighter door",
             excluded="No audio", issues="Flicker", device="Phone", tested="Desktop only",
             checks=[dict(action="Open the door", expect="Hall lights up")])
ART = ("circuit-sky", "circuit-road", "circuit-car", "circuit-menu")
PLAY = ("orchard-opening", "orchard-camera")


def action(key, kind="decision", project="Circuit", **extra):
    flags = [part for name, value in extra.items() for part in ("--" + name.replace("_", "-"), value)]
    return ("ea-action", "add", key, "--project", project, "--kind", kind, "--owner", "Owner",
            "--build", SHA, "--link", LOOKS, "--next", f"Review {key}", *flags)


def pending(world):
    return [row["id"] for row in inbox(world).get("project_actions", [])]


def test_decision_refuses_playtest_brief(mapped):
    result = mapped(*action("demo", "decision", brief=json.dumps(BRIEF)), thread="ea")
    assert (result.code, "--brief requires --kind playtest" in result.err) == (2, True)
    assert pending(mapped) == []


def test_playtest_brief_survives_retry_and_ack(mapped):
    args = action("demo", "playtest", brief=json.dumps(BRIEF))
    first = mapped.ok(*args, thread="ea")
    mapped.ok("ea-ack", "demo", thread="ea")
    assert mapped.ok(*args, thread="ea") == first
    assert inbox(mapped)["project_actions"][0]["brief"] == BRIEF
    changed = action("demo", "playtest", brief=json.dumps(dict(BRIEF, changes="Different")))
    assert "different details" in mapped(*changed, thread="ea").err


@pytest.mark.parametrize("extra", [{}, {"brief": "broken"}, {"brief": json.dumps(dict(BRIEF, build="other"))},
                                   {"brief": json.dumps(dict(BRIEF, checks=[]))}])
def test_invalid_playtest_cannot_supersede_hold(mapped, extra):
    mapped.ok(*action("blocked", "hold"), thread="ea")
    result = mapped(*action("demo", "playtest", supersedes="blocked", **extra), thread="ea")
    assert (result.code, "brief" in result.err) == (2, True)
    assert pending(mapped) == ["blocked"]


def test_legacy_playtest_can_retry_without_rewriting_history(mapped):
    row = dict(id="legacy", project="Circuit", kind="playtest", owner="Owner", build=SHA,
               link=LOOKS, next="Review legacy", status="pending")
    mapped.edit(lambda data: data.update(ea_actions={"legacy": row}))
    assert json.loads(mapped.ok(*action("legacy", "playtest"), thread="ea")) == row
    assert "brief" in mapped(*action("new", "playtest"), thread="ea").err


def test_ack_does_not_hide_a_stored_playtest(mapped):
    row = dict(id="orchard-opening", project="Orchard", kind="playtest", owner="Owner",
               build=SHA, link=LOOKS, next="Try opening", status="pending")
    mapped.edit(lambda data: data.update(ea_actions={row["id"]: row},
                                        ea_events={row["id"]: {"id": row["id"]}}))
    mapped.ok("ea-ack", row["id"], thread="ea")
    assert pending(mapped) == ["orchard-opening"]


@pytest.fixture
def waiting(mapped):
    mapped.ok(*action("circuit-release", "release", **EVIDENCE), thread="ea")
    for key in ART:
        mapped.ok(*action(key), thread="ea")
    for key in PLAY:
        mapped.ok(*action(key, "playtest", "Orchard", brief=json.dumps(BRIEF)), thread="ea")
    mapped.ok("ea-ack", "circuit-release", *ART, *PLAY, thread="ea")
    return mapped


def test_only_standalone_actions_remain_after_ack(waiting):
    box = inbox(waiting, "circuit-release")
    assert box["events"] == box["ask_the_user"] == box["ea_may_answer"] == []
    assert json.loads(waiting.ok("questions", "--json")) == []
    assert box["wake_event"]["quiet_noop"] is True
    assert pending(waiting) == ["circuit-release", *ART, *PLAY]
    release = box["project_actions"][0]
    assert [release[k] for k in ("project", "owner", "build", "link", "next", "evidence")] == [
        "Circuit", "Owner", SHA, LOOKS, "Review circuit-release", EVIDENCE]
    waiting.sent.assert_not_called()


def test_resolved_picks_and_superseded_release_never_reopen(waiting):
    for key in ART:
        waiting.ok("ea-action", "resolve", key, "--reason", "Visual accepted", thread="ea")
    hold = action("circuit-tour", "hold", supersedes="circuit-release")
    waiting.ok(*hold, thread="ea")
    waiting.ok(*hold, thread="ea")
    waiting.ok(*action(ART[0]), thread="ea")
    waiting.ok(*action("circuit-release", "release", **EVIDENCE), thread="ea")
    waiting.ok("ea-ack", "circuit-tour", thread="ea")
    assert pending(waiting) == [*PLAY, "circuit-tour"]
    assert inbox(waiting)["events"] == []
    assert waiting.data()["items"] == []


@pytest.mark.usefixtures("release_ready")
def test_intake_changes_only_ea_records_and_preserves_typed_asks(mapped):
    ask = mapped.ask("--decision", "prod-release", "--candidate", SHA)
    before = mapped.data()
    mapped.ok(*action("circuit-art"), thread="ea")
    mapped.ok("ea-action", "resolve", "circuit-art", "--reason", "Visual accepted", thread="ea")
    after = mapped.data()
    assert {k: v for k, v in after.items() if k not in ("ea_actions", "ea_events")} == before
    assert [row["id"] for row in inbox(mapped)["ask_the_user"]] == [int(ask)]
    assert approval(mapped, ask) == UNAUTHORIZED
    assert not pending(mapped)


@pytest.mark.parametrize("field", EVIDENCE)
def test_release_requires_each_evidence_field(mapped, field):
    evidence = EVIDENCE.copy()
    del evidence[field]
    done = mapped(*action("release", "release", **evidence), thread="ea")
    assert (done.code, "--" + field.replace("_", "-") in done.err) == (2, True)
    assert not pending(mapped)


@pytest.mark.parametrize("request_args, error", [
    (action("circuit-release"), "already"),
    (action("new", "hold", "Orchard", supersedes="circuit-release"), "same project"),
    (action("new", "release", **dict(EVIDENCE, walkthrough="missing")), "--walkthrough"),
    ((*action("new", "release", **EVIDENCE), "--build", "short"), "--build"),
    ((*action("new"), "--link", "bad"), "--link"),
    (action("new", "decision", delta="change"), "--kind release"),
    (action("not stable"), "stable"),
    (("ea-inbox", "--action-offset", "-1"), "nonnegative"),
    (("ea-action", "resolve", "missing", "--reason", "done"), "unknown"),
])
def test_invalid_transition_leaves_ledger_untouched(waiting, request_args, error):
    before = waiting.path.read_bytes()
    done = waiting(*request_args, thread="ea")
    assert (done.code, error in done.err) == (2, True)
    assert waiting.path.read_bytes() == before


@pytest.mark.parametrize("thread", [None, "lead", "orch"])
def test_only_ea_can_record_standalone_actions(mapped, thread):
    assert "Executive Assistant" in mapped.refused(*action("pick"), thread=thread)


def test_pending_actions_after_first_page_remain_readable(mapped):
    rows = {str(i): dict(id=str(i), status="pending") for i in range(EA_INBOX_ROWS + 1)}
    mapped.edit(lambda data: data.update(ea_actions=rows))
    assert inbox(mapped)["more"] == {"project_actions": 1}
    page = json.loads(mapped.ok("ea-inbox", "--action-offset", EA_INBOX_ROWS, thread="ea"))
    assert page["project_actions"] == [rows[str(EA_INBOX_ROWS)]]
    assert page["more"] == {}


def test_project_action_cannot_replace_an_orchestrator_event(mapped):
    mapped.ok("ea-report", "--event", "pick", "--kind", "decision", "--text", "Pick", thread="orch")
    done = mapped(*action("pick"), thread="ea")
    assert (done.code, "already names a notification" in done.err) == (2, True)
    assert not pending(mapped)


def test_orchestrator_cannot_resend_a_project_action(mapped):
    mapped.ok(*action("pick"), thread="ea")
    done = mapped("ea-report", "--event", "pick", "--kind", "decision", "--text", "Pick", thread="orch")
    assert (done.code, "already names a project action" in done.err) == (2, True)
    mapped.sent.assert_not_called()


def test_resolution_retry_preserves_first_outcome(mapped):
    mapped.ok(*action("pick"), thread="ea")
    resolve = ("ea-action", "resolve", "pick", "--reason")
    first = mapped.ok(*resolve, "Art chosen", thread="ea")
    assert mapped.ok(*resolve, "Art chosen", thread="ea") == first
    done = mapped(*resolve, "Changed", thread="ea")
    assert (done.code, "already closed" in done.err) == (2, True)
    assert inbox(mapped)["events"] == []
