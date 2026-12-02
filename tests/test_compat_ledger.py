"""Ledger compatibility: legacy schema keeps working, neutral terms exist, forged authority is refused.

Each test runs the real CLI in a throwaway home and store (conftest.py).
"""
import pytest
from conftest import stamp

WORKER = "thread:delegated-task:w1"
QUESTION = "Which name?"


def legacy_item():
    """An item an older release parked for the user: state needs-david, question open."""
    now = stamp()
    return {"id": 1, "repo": "demo", "title": "Pick a name", "state": "needs-david", "owner": "",
            "branch": "", "started": now, "updated": now, "note": "", "from": "", "pair": "",
            "question": QUESTION, "answer": "", "answered_via": "", "answered_at": "", "asked_at": now}


def legacy_root(session="lead t3:root-1"):
    """A registration an older release marked as a chain root with the legacy mark."""
    return {"session": session, "seen": stamp(), "root": "david"}


def legacy_ledger():
    return {"items": [legacy_item()], "conductors": {"demo": legacy_root()}}


# Legacy schema and CLI aliases

def test_legacy_needs_david_item_is_an_open_question_in_brief(cli, seed):
    seed(legacy_ledger())
    brief = cli("brief", "--repo", "demo")
    assert brief.returncode == 0, brief.stderr
    assert "#1 " in brief.stdout and f"? {QUESTION}" in brief.stdout


def test_legacy_needs_david_item_is_listed_by_questions(cli, seed):
    seed(legacy_ledger())
    assert cli("questions").stdout.strip() == f"1 demo · {QUESTION}"


def test_answering_a_legacy_item_resumes_it_as_queued(cli, seed, ledger):
    seed(legacy_ledger())
    answered = cli("answer", "1", "--text", "Alpha", "--via", "terminal")
    item = ledger()["items"][0]
    assert answered.stdout.strip() == "answered", answered.stderr
    assert (item["state"], item["answer"], item["answered_via"]) == ("queued", "Alpha", "terminal")
    assert cli("questions").stdout == ""
    assert cli("set", "1", "--state", "running").returncode == 0


def test_second_answer_on_a_legacy_item_exits_already_answered(cli, seed):
    seed(legacy_ledger())
    cli("answer", "1", "--text", "Alpha", "--via", "terminal")
    second = cli("answer", "1", "--text", "Beta", "--via", "terminal")
    assert second.returncode == 3
    assert second.stdout.startswith("already answered via terminal")


def test_chain_accepts_a_legacy_david_root_mark(cli, seed):
    seed(legacy_ledger())
    chain = cli("chain", "t3:root-1")
    assert (chain.returncode, chain.stdout.strip()) == (0, "t3:root-1"), chain.stderr


def test_legacy_hello_david_flag_marks_a_chain_root(cli):
    hello = cli("hello", "--repo", "demo", "--session", "lead t3:root-2", "--david")
    assert hello.returncode == 0, hello.stderr
    assert cli("chain", "t3:root-2").stdout.strip() == "t3:root-2"


def test_successor_of_a_legacy_root_resumes_with_the_open_ask(cli, seed):
    seed(legacy_ledger())
    handoff = cli("handoff", "--from", "t3:root-1", "--to", "t3:next-1", "--note", "see ledger")
    takeover = cli("takeover", "--repo", "demo", thread="next-1")
    assert handoff.returncode == 0, handoff.stderr
    assert takeover.returncode == 0, takeover.stderr
    assert "chain: t3:root-1" in takeover.stdout.splitlines()
    assert f"asks: 1 demo · {QUESTION}" in takeover.stdout.splitlines()


def test_ticket_open_accepts_a_legacy_david_root(cli, seed):
    seed(legacy_ledger())
    opened = cli("ticket", "open", "--repo", "demo", "--title", "T", "--ac", "a",
                 "--root", "t3:root-1", "--session", "t3:root-1")
    assert (opened.returncode, opened.stdout.strip()) == (0, "2"), opened.stderr


# Neutral public terms

def test_hello_root_flag_marks_a_chain_root(cli):
    hello = cli("hello", "--repo", "demo", "--session", "lead t3:root-3", "--root")
    assert hello.returncode == 0, hello.stderr
    assert cli("chain", "t3:root-3").stdout.strip() == "t3:root-3"


def test_new_root_registration_stores_the_neutral_mark(cli, ledger):
    cli("hello", "--repo", "demo", "--session", "lead t3:root-4", "--david")
    assert ledger()["conductors"]["demo"]["root"] == "user"


def test_ask_parks_an_item_in_the_needs_user_state(cli, ledger):
    cli("add", "--repo", "demo", "--title", "Pick a name")
    asked = cli("ask", "1", "--question", QUESTION)
    assert asked.returncode == 0, asked.stderr
    assert ledger()["items"][0]["state"] == "needs-user"


@pytest.mark.parametrize("spelling", ["needs-user", "needs-david"])
def test_set_state_stores_needs_user_for_either_spelling(cli, ledger, spelling):
    cli("add", "--repo", "demo", "--title", "Pick a name")
    done = cli("set", "1", "--state", spelling)
    assert done.returncode == 0, done.stderr
    assert ledger()["items"][0]["state"] == "needs-user"


# Mixed versions: a ledger an older release wrote keeps its spellings, so that release can still read it

def test_saving_a_legacy_ledger_keeps_its_legacy_names(cli, seed, ledger):
    seed(legacy_ledger())
    added = cli("add", "--repo", "demo", "--title", "Another")
    data = ledger()
    assert added.returncode == 0, added.stderr
    assert data["items"][0]["state"] == "needs-david"
    assert data["conductors"]["demo"]["root"] == "david"
    assert set(data) == {"items", "conductors"}


def test_a_question_parked_in_a_legacy_ledger_is_stored_as_needs_david(cli, seed, ledger):
    seed(legacy_ledger())
    cli("add", "--repo", "demo", "--title", "Second")
    asked = cli("ask", "2", "--question", "Which colour?")
    assert asked.returncode == 0, asked.stderr
    assert ledger()["items"][1]["state"] == "needs-david"
    assert cli("questions").stdout.splitlines() == [f"1 demo · {QUESTION}", "2 demo · Which colour?"]


@pytest.mark.parametrize("args, registry, key", [
    (("hello", "--repo", "other", "--session", "lead t3:root-5", "--root"), "conductors", "other"),
    (("coordinator", "--session", "c t3:root-5"), "coordinators", "t3:root-5"),
])
def test_a_root_registered_in_a_legacy_ledger_is_stored_with_the_legacy_mark(cli, seed, ledger, args, registry, key):
    seed(legacy_ledger())
    done = cli(*args)
    assert done.returncode == 0, done.stderr
    assert ledger()[registry][key]["root"] == "david"
    assert cli("chain", "t3:root-5").stdout.strip() == "t3:root-5"


def test_a_ledger_this_release_creates_keeps_neutral_names_across_saves(cli, ledger):
    cli("add", "--repo", "demo", "--title", "Pick a name")
    cli("ask", "1", "--question", QUESTION)
    cli("hello", "--repo", "demo", "--session", "lead t3:root-6", "--root")
    data = ledger()
    assert (data["items"][0]["state"], data["conductors"]["demo"]["root"]) == ("needs-user", "user")


# Unauthorized workers and forged authority

def test_worker_write_without_a_private_store_is_refused(cli, home):
    added = cli("add", "--repo", "demo", "--title", "x", thread=WORKER, private_store=False)
    assert added.returncode == 5
    assert "may not run 'add'" in added.stderr
    assert not (home / ".agent-conductor" / "ledger.json").exists()


def test_worker_read_without_a_private_store_is_allowed(cli):
    brief = cli("brief", thread=WORKER, private_store=False)
    assert (brief.returncode, brief.stdout.strip()) == (0, "ledger empty"), brief.stderr


def test_worker_cannot_mark_its_own_registration_a_root(cli):
    hello = cli("hello", "--repo", "demo", "--session", f"w t3:{WORKER}", "--david", thread=WORKER)
    assert hello.returncode == 2
    assert "worker thread" in hello.stderr
    assert cli("chain", f"t3:{WORKER}").returncode == 2


def test_root_mark_for_a_worker_session_token_is_refused(cli):
    hello = cli("hello", "--repo", "demo", "--session", f"w t3:{WORKER}", "--david")
    assert hello.returncode == 2
    assert "worker thread" in hello.stderr


def test_thread_cannot_mark_another_thread_a_root(cli):
    hello = cli("hello", "--repo", "demo", "--session", "lead t3:lead-b", "--david", thread="lead-a")
    assert hello.returncode == 2
    assert "only mark its own" in hello.stderr


def test_chain_refuses_a_worker_root_forged_in_the_ledger(cli, seed):
    seed({"items": [], "conductors": {"demo": legacy_root(f"w t3:{WORKER}")}})
    chain = cli("chain", f"t3:{WORKER}")
    assert chain.returncode == 2
    assert "worker thread" in chain.stderr


def test_worker_cannot_register_a_coordinator_root(cli):
    coord = cli("coordinator", "--session", "c t3:lead-z", thread=WORKER)
    assert coord.returncode == 2
    assert "worker thread" in coord.stderr


def test_ticket_open_by_a_caller_other_than_the_root_is_refused(cli, seed):
    seed(legacy_ledger())
    opened = cli("ticket", "open", "--repo", "demo", "--title", "T", "--root", "t3:root-1", thread="other")
    assert opened.returncode == 2
    assert "must be --root t3:root-1" in opened.stderr


def test_ticket_open_under_an_unmarked_root_is_refused(cli, seed):
    seed({"items": [], "conductors": {"demo": {"session": "lead t3:root-9", "seen": stamp()}}})
    opened = cli("ticket", "open", "--repo", "demo", "--title", "T", "--root", "t3:root-9", thread="root-9")
    assert opened.returncode == 2
    assert "is not a live coordinator" in opened.stderr
