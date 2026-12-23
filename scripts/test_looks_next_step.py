"""An answer that still needs typed words says so, with the line and the place (#2116)."""
import pytest

from test_looks_wake import home, looks_api  # noqa: F401
from test_looks_api import item, put

WHERE = "the Orchestrator thread (t3:orc)"
CANDIDATE = "a" * 40
LAND = [{"key": "approve", "text": "Merge it"}, {"key": "hold", "text": "Keep it open"}]


def step(home, row):
    put(home, [row], {"demo-app": {"session": "t3:lead", "seen": "9999-01-01", "coordinator": "t3:orc"}})
    data = looks_api.ledger().load()
    data["coordinators"] = {"t3:orc": {"session": "t3:orc", "seen": "9999-01-01"}}
    return looks_api.build_item(data["items"][0], data, looks_api.datetime.now(looks_api.timezone.utc))["next_step"]


@pytest.mark.parametrize("answer", ["", "approve: Merge it"], ids=["open", "answered"])
def test_a_land_ask_names_the_line_to_type_in_the_orchestrator_thread(home, answer):
    got = step(home, item(1, options=LAND, branch="feat-x", answer=answer))

    assert got == {"line": "Yes: land #1 on branch feat-x", "where": WHERE}


def test_a_reapproval_ask_names_its_token(home):
    got = step(home, item(1, question="A frozen test changed. Type reapprove 0123456789ab to accept it."))

    assert got == {"line": "reapprove 0123456789ab", "where": WHERE}


@pytest.mark.parametrize("row", [
    item(1, options=LAND, answer="hold: Keep it open"),
    item(1, question="Which colour? a) warm b) cool"),
    item(1, question="Release this commit?", options=LAND,
         decision={"kind": "prod-release", "candidate": CANDIDATE, "round": 1}),
], ids=["declined", "not-a-landing", "a-release-decision-the-page-may-record"])
def test_an_answer_that_needs_no_typed_words_shows_no_next_step(home, row):
    assert step(home, row) is None


@pytest.mark.parametrize("row", [
    item(1, question="Draft release notes?", branch="feat-x", answer="yes"),
    item(1, question="Merge feat-x?", branch="feat-x", answer="no"),
    item(1, question="Type reapprove 0123456789ab to accept the change.", answer="no, redo it"),
    item(1, options=[{"key": "a", "text": "Accept it"}, {"key": "b", "text": "Reject the change"}],
         question="Type reapprove 0123456789ab to accept it.", answer="b: Reject the change"),
], ids=["release-notes-are-not-a-landing", "declined-landing", "declined-reapproval", "rejected-reapproval-option"])
def test_no_approval_prompt_for_a_rejection_or_an_unrelated_ask(home, row):
    assert step(home, row) is None


def test_a_land_question_answered_with_a_go_ahead_option_names_the_line(home):
    row = item(1, question="Merge feat-x?", options=[{"key": "a", "text": "Go ahead"}], branch="feat-x",
               answer="a: Go ahead")

    assert step(home, row) == {"line": "Yes: land #1 on branch feat-x", "where": WHERE}


@pytest.mark.parametrize("row", [
    item(1, question="Merge it?", answer="yes"),
    item(1, question="Merge or rebase?", branch="feat-x", answer="yes"),
    item(1, question="Merge feat-x?", branch="feat-x", answer="yes, but after lunch"),
    item(1, question="Release the build?", branch="feat-x", answer="yes"),
    item(1, question="Type reapprove 0123456789ab or reapprove ba9876543210?", answer="yes"),
], ids=["no-branch", "either-or", "qualified-yes", "release-without-a-decision", "two-tokens"])
def test_an_uncertain_ask_warns_of_typed_words_without_inventing_a_line(home, row):
    assert step(home, row) == {"line": "", "where": WHERE}


def test_a_stale_orchestrator_thread_is_not_named(home):
    put(home, [item(1, question="Merge feat-x?", branch="feat-x")])
    data = looks_api.ledger().load()
    data["conductors"] = {"demo-app": {"session": "t3:lead", "seen": "9999-01-01", "coordinator": "t3:orc"}}
    data["coordinators"] = {"t3:orc": {"session": "t3:orc", "seen": "2000-01-01"}}

    got = looks_api.build_item(data["items"][0], data, looks_api.datetime.now(looks_api.timezone.utc))["next_step"]

    assert got == {"line": "", "where": "the Orchestrator thread"}
