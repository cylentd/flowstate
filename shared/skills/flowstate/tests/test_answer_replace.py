"""The user's later direct answer replaces a stored one; nobody else's does (#2203)."""
import pytest
from _ea_helpers import SHA, WORDS, portfolio, release_ready  # noqa: F401
from flowstate_core import answer_notify
from flowstate_core.self_pull import is_handled_answer

ALREADY = 3
RELEASE = ("--decision", "prod-release", "--candidate", SHA)
LATER = "Use the round dock, not the square one"


@pytest.fixture
def sent(monkeypatch):
    notices = []
    monkeypatch.setattr(answer_notify, "send_handoff", lambda thread, text: notices.append(thread) or ("sent", None))
    return notices


def relay(item, quote=LATER, verdict="approve", message=WORDS):
    return ("relay-owner", item, "--quote", quote, *message, "--verdict", verdict)


def page(world, text, *ask):
    item = world.ask(*ask)
    world.ok("answer", item, "--text", text, "--via", "page")
    return item


@pytest.mark.parametrize("args, thread, via", [
    (lambda item: relay(item), "ea", "owner-relay"),
    (lambda item: ("answer", item, "--text", LATER, "--via", "terminal"), None, "terminal"),
])
def test_a_later_direct_answer_replaces_a_page_approve_and_keeps_it_in_history(portfolio, sent, args, thread, via):
    item = page(portfolio, "Approve")
    sent.clear()

    portfolio.ok(*args(item), thread=thread)

    row = portfolio.item(item)
    assert (row["answer"], row["answered_via"]) == (LATER, via)
    assert [(old["answer"], old["answered_via"]) for old in row["earlier_answers"]] == [("Approve", "page")]
    assert (is_handled_answer(portfolio.data(), row), sorted(sent)) == (False, ["lead", "orch"])


@pytest.mark.parametrize("args, thread", [
    (lambda item: relay(item), "ea"),
    (lambda item: ("answer", item, "--text", LATER, "--via", "discord"), None),
])
def test_a_replacement_tells_the_lead_and_the_orchestrator_once_each(portfolio, sent, args, thread):
    item = page(portfolio, "Approve")
    sent.clear()

    portfolio.ok(*args(item), thread=thread)

    assert sorted(sent) == ["lead", "orch"]


@pytest.mark.parametrize("args, thread", [
    (lambda item: relay(item), "ea"),
    (lambda item: ("answer", item, "--text", LATER, "--via", "terminal"), None),
])
def test_a_first_answer_still_tells_the_orchestrator_alone(portfolio, sent, args, thread):
    item = portfolio.ask()
    sent.clear()

    portfolio.ok(*args(item), thread=thread)

    assert sent == ["orch"]


def test_one_thread_that_is_both_lead_and_orchestrator_gets_one_notice(portfolio, sent):
    page(portfolio, "Approve")
    data = portfolio.data()
    data["conductors"]["app"]["session"] = "App t3:orch"
    sent.clear()

    answer_notify.notify_coordinator(data, data["items"][-1], replaced=True)

    assert sent == ["orch"]


def test_a_replacement_clears_the_acted_mark_so_the_lead_picks_it_up(portfolio, sent):
    item = page(portfolio, "Approve")
    portfolio.edit(lambda data: data["items"][-1].update(acted_at="2999-01-01T00:00:00Z"))

    portfolio.ok(*relay(item), thread="ea")

    assert "acted_at" not in portfolio.item(item)


@pytest.mark.parametrize("args, thread", [
    (lambda item: relay(item), "lead"),
    (lambda item: ("answer", item, "--text", LATER, "--via", "terminal"), "lead"),
    (lambda item: ("answer", item, "--text", LATER, "--via", "terminal"), "thread:delegated-task:w1"),
    (lambda item: ("answer", item, "--text", LATER, "--via", "coordinator"), "orch"),
    (lambda item: ("answer", item, "--text", LATER, "--via", "page"), None),
    (lambda item: ("answer", item, "--text", "Approve", "--via", "terminal"), None),
])
def test_anything_but_a_new_direct_answer_still_gets_already_answered(portfolio, sent, args, thread):
    item = page(portfolio, "Approve")
    before = portfolio.path.read_bytes()

    done = portfolio(*args(item), thread=thread)

    assert (done.code, portfolio.path.read_bytes() == before) == (ALREADY, True)


@pytest.mark.parametrize("state", ["landed", "dropped"])
def test_a_closed_item_is_not_reopened_by_a_later_answer(portfolio, sent, state):
    item = page(portfolio, "Approve")
    portfolio.edit(lambda data: data["items"][-1].update(state=state))

    assert portfolio(*relay(item), thread="ea").code == ALREADY


@pytest.mark.parametrize("args, thread", [
    (lambda item: (*relay(item), "--candidate", SHA), "ea"),
    (lambda item: ("answer", item, "--text", "yes", "--via", "terminal"), None),
])
@pytest.mark.usefixtures("release_ready")
def test_a_replacement_never_turns_a_hard_gate_rejection_into_an_approval(portfolio, sent, args, thread):
    item = page(portfolio, "reject: Do not release it", *RELEASE)

    assert "ask again" in portfolio.refused(*args(item), thread=thread)


@pytest.mark.usefixtures("release_ready")
def test_a_replacement_on_another_commit_is_refused(portfolio, sent):
    item = page(portfolio, "approve: Release this commit", *RELEASE)
    before = portfolio.path.read_bytes()

    done = portfolio(*relay(item), "--candidate", "b" * 40, thread="ea")

    assert (done.code != 0, portfolio.path.read_bytes() == before) == (True, True)


@pytest.mark.usefixtures("release_ready")
def test_the_user_may_withdraw_a_hard_gate_approval(portfolio, sent):
    item = page(portfolio, "approve: Release this commit", *RELEASE)

    portfolio.ok(*relay(item, "No, hold it", "reject"), "--candidate", SHA, thread="ea")

    assert "rejected" in portfolio.refused("owner-approval", item, "--candidate", SHA)
