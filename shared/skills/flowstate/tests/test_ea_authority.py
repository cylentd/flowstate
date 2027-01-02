"""Who may run privileged commands once an Executive Assistant sits above the Orchestrators."""
import json
import subprocess
import sys

import pytest
from _ea_helpers import OTHER_SHA, SHA, STALE, UNAUTHORIZED, WORDS, WORKER, portfolio, release_ready, rooted_under_ea  # noqa: F401
from _fresh_helpers import FLOWSTATE, sandbox_env
from flowstate_core.authority import bind_message
from flowstate_core.conductor_registry import Fail
from flowstate_core.self_pull import is_live_lead_token
from flowstate_core.write_guard import EXIT_REFUSED

pytestmark = pytest.mark.usefixtures("release_ready")

RELEASE = ("--decision", "prod-release", "--candidate", SHA)
STEER = ("--decision", "priority")
HOLD = ("--tier", "operational", "--reason", "Mac is full", "--evidence", "load 9.1")
CHALLENGE = ("--decision-id", "d1", "--conflict", "c", "--evidence", "e", "--alternative", "a", "--override-cost", "o",
             "--evidence-ref", "bench.json")


def relay(item, quote="Yes, ship it", verdict="approve", candidate=SHA):
    return ("relay-owner", item, "--quote", quote, *WORDS, "--verdict", verdict, "--candidate", candidate)


# ---- roles are separate from the chain root ------------------------------------------------------

def test_a_lead_under_an_ea_is_still_a_checked_lead(rooted_under_ea):
    assert rooted_under_ea.ok("chain", "t3:lead") == "t3:ea"
    assert is_live_lead_token(rooted_under_ea.data(), "t3:lead")


def test_the_reply_guard_still_blocks_an_idle_lead_under_an_ea(rooted_under_ea):
    rooted_under_ea.ok("add", "--repo", "app", "--title", "Ready work")
    env = dict(sandbox_env(rooted_under_ea.store), FLOWSTATE_DIR=str(rooted_under_ea.store), T3CODE_THREAD_ID="lead")
    done = subprocess.run([sys.executable, str(FLOWSTATE / "hooks" / "lead_reply.py")], env=env, text=True, encoding="utf-8",
                          capture_output=True, input=json.dumps({"last_assistant_message": "All done for now."}))
    blocked = json.loads(done.stdout)
    assert blocked["decision"] == "block" and "Ready work" in blocked["reason"]


def test_an_owner_started_lead_is_still_not_checked(portfolio):
    portfolio.ok("hello", "--repo", "mine", "--session", "t3:mine", "--david", thread="mine")
    assert not is_live_lead_token(portfolio.data(), "t3:mine")


def test_reporting_to_an_ea_keeps_the_orchestrators_own_root_and_ticket_grant(portfolio):
    ticket = portfolio.ok("ticket", "open", "--repo", "app", "--title", "T", "--root", "t3:rogue", thread="rogue")
    portfolio.ok("ticket", "wake", ticket, "--session", "t3:lead", thread="lead")
    portfolio.ok("orchestrator", "--session", "Other t3:rogue", "--reports-to", "t3:ea", thread="rogue")
    entry = portfolio.data()["coordinators"]["t3:rogue"]
    assert (entry["reports_to"], entry["root_provenance"]["token"]) == ("t3:ea", "t3:rogue")
    assert portfolio.ok("ticket", "authority", ticket, "--session", "t3:lead", thread="lead") == "authority ok root=t3:rogue"


@pytest.mark.parametrize("thread", ["lead", "orch", WORKER])
def test_a_thread_with_another_role_cannot_become_the_ea(portfolio, thread):
    before = portfolio.path.read_bytes()
    assert portfolio("ea", "--session", f"EA t3:{thread}", "--replace", thread=thread).code != 0
    assert portfolio.path.read_bytes() == before


def test_a_second_ea_needs_an_explicit_replace_and_then_inherits_the_orchestrators(portfolio):
    assert portfolio("ea", "--session", "EA t3:ea2", thread="ea2").code == 2
    portfolio.ok("ea", "--session", "EA t3:ea2", "--replace", thread="ea2")
    assert portfolio.data()["coordinators"]["t3:orch"]["reports_to"] == "t3:ea2"
    portfolio.refused("hold", "--repo", "app", *HOLD, thread="ea")


# ---- project binding -----------------------------------------------------------------------------

def test_an_unbound_scope_never_routes_to_the_only_orchestrator_of_a_portfolio(portfolio):
    def leave_one(data):
        data["coordinators"].pop("t3:orch")
        data["conductors"]["loose"] = dict(data["conductors"]["other"], session="t3:loose")
        data["conductors"]["loose"].pop("project_binding")
    portfolio.edit(leave_one)
    assert portfolio.ok("orchestrator-for", "--repo", "loose") == "orchestrator: none"


def test_an_orchestrator_cannot_take_or_launch_into_another_project(portfolio):
    taken = portfolio("orchestrator", "--session", "App t3:orch", "--repo", "other", thread="orch")
    launched = portfolio("launch", "--by", "t3:orch", "--to", "t3:new", "--repo", "extra", "--path",
                         portfolio.roots["other"], "--note", "n", thread="orch")
    assert (taken.code, launched.code) == (2, 2)
    assert "belongs to project" in taken.err and "is not in t3:orch's project" in launched.err


def test_an_agent_launched_lead_cannot_make_itself_an_orchestrator(portfolio):
    before = portfolio.path.read_bytes()
    done = portfolio("orchestrator", "--session", "Lead t3:lead", "--repo", "app", thread="lead")
    assert (done.code, "is the Lead of app" in done.err) == (2, True)
    assert portfolio.path.read_bytes() == before


def test_a_launched_lead_cannot_renew_itself_into_a_root(portfolio):
    assert "launched as the Lead of app" in portfolio.refused("hello", "--repo", "app", "--session", "t3:lead", "--david",
                                                              thread="lead")


def test_a_launched_lead_cannot_shed_its_registration_and_start_over(portfolio):
    portfolio.refused("hello", "--repo", "app", "--session", "t3:next", thread="lead")
    portfolio.ok("hello", "--repo", "app", "--session", "t3:next")  # The user replaces it.
    done = portfolio("orchestrator", "--session", "t3:lead", thread="lead")
    assert (done.code, "t3:lead is settled" in done.err) == (2, True)


def test_a_replaced_orchestrator_cannot_renew_beside_the_new_one(portfolio):
    portfolio.edit(lambda data: data["coordinators"]["t3:orch"].update(seen=STALE))
    portfolio.ok("orchestrator", "--session", "New t3:new", "--path", portfolio.roots["app"], thread="new")
    done = portfolio("orchestrator", "--session", "App t3:orch", thread="orch")
    assert (done.code, "t3:new is the live Orchestrator" in done.err) == (2, True)


CAPTURES = {
    "hello": ("hello", "--repo", "other", "--session", "t3:orch"),
    "handoff": ("handoff", "--from", "t3:stranger", "--to", "t3:mine", "--note", "n"),
    "rekey": ("rekey", "--from", "other", "--to", "app2"),
}


@pytest.mark.parametrize("command", sorted(CAPTURES))
@pytest.mark.parametrize("thread", ["orch", "lead", "nobody"])
def test_another_projects_scope_cannot_be_captured_first_and_launched_later(portfolio, command, thread):
    portfolio.refused(*CAPTURES[command], thread=thread)


def test_a_fresh_thread_may_take_a_project_scope_whose_lead_is_gone_and_the_project_stays(portfolio):
    fresh = ("hello", "--repo", "app", "--session", "t3:mine", "--david")
    portfolio.refused(*fresh, thread="mine")
    portfolio.edit(lambda data: data["conductors"]["app"].update(seen=STALE))
    project = portfolio.data()["conductors"]["app"]["project_binding"]
    portfolio.ok(*fresh, thread="mine")
    assert portfolio.data()["conductors"]["app"]["project_binding"] == project


def test_naming_a_new_folder_does_not_hide_where_the_scope_is(portfolio):
    portfolio.edit(lambda data: data["conductors"]["other"].pop("project_binding"))
    done = portfolio("launch", "--by", "t3:orch", "--to", "t3:new", "--repo", "other", "--replace", "--note", "n",
                     "--path", portfolio.roots["app"], thread="orch")
    assert (done.code, "is not in t3:orch's project" in done.err) == (2, True)


TAKEOVERS = {
    "bind": ("orchestrator", "--session", "New t3:new", "--repo", "other"),
    "launch": ("launch", "--by", "t3:new", "--to", "t3:new-lead", "--repo", "other", "--replace", "--note", "n"),
}


@pytest.mark.parametrize("command", sorted(TAKEOVERS))
def test_an_orchestrator_that_names_no_project_cannot_take_a_projects_scope(portfolio, command):
    portfolio.ok("orchestrator", "--session", "New t3:new", thread="new")
    done = portfolio(*TAKEOVERS[command], thread="new")
    assert (done.code, "belongs to project" in done.err) == (2, True)


def test_a_project_has_one_live_orchestrator(portfolio):
    second = ("orchestrator", "--session", "New t3:new", "--path", portfolio.roots["app"])
    done = portfolio(*second, thread="new")
    assert (done.code, "t3:orch is the live Orchestrator" in done.err) == (2, True)
    portfolio.edit(lambda data: data["coordinators"]["t3:orch"].update(seen=STALE))
    portfolio.ok(*second, thread="new")


def test_a_scope_with_no_binding_is_still_placed_by_its_folder(portfolio):
    portfolio.edit(lambda data: data["conductors"]["other"].pop("project_binding"))
    done = portfolio("launch", "--by", "t3:orch", "--to", "t3:new", "--repo", "other", "--replace", "--note", "n",
                     thread="orch")
    assert (done.code, "is not in t3:orch's project" in done.err) == (2, True)


# ---- privileged commands -------------------------------------------------------------------------

PRIVILEGED = {
    "answer": lambda item: ("answer", item, "--text", "x", "--via", "orchestrator"),
    "hold": lambda item: ("hold", "--item", item, *HOLD),
    "challenge": lambda item: ("challenge", item, *CHALLENGE),
}


@pytest.mark.parametrize("command", sorted(PRIVILEGED))
@pytest.mark.parametrize("thread", ["rogue", "lead", "nobody", "retired"])
def test_unrelated_and_retired_threads_are_denied(portfolio, command, thread):
    item = portfolio.ask(*STEER)
    portfolio.edit(lambda data: data.update(settled={"t3:retired": {"scope": "app"}}))
    portfolio.refused(*PRIVILEGED[command](item), thread=thread)


def test_a_stale_ea_is_denied_until_it_registers_again(portfolio):
    item = portfolio.ask(*STEER)
    portfolio.edit(lambda data: data["executives"]["t3:ea"].update(seen=STALE))
    assert "stale" in portfolio.refused("answer", item, "--text", "app first", "--via", "ea", thread="ea")


@pytest.mark.parametrize("line", [
    "ea --session t3:x", "hold --repo app --tier operational --reason r --evidence e", "hold-lift h1 --reason r",
    "relay-owner 1 --quote yes --message m --verdict approve", "override d1 --reason r", "holds-migrate --apply",
])
def test_a_worker_is_denied_privileged_commands_even_inside_batch_and_with_a_private_store(portfolio, line):
    portfolio.ask()
    before = portfolio.path.read_bytes()
    assert portfolio("batch", line, thread=WORKER).code == EXIT_REFUSED
    assert portfolio.path.read_bytes() == before



def test_a_worker_with_a_private_store_still_cannot_answer_or_launch(portfolio):
    item = portfolio.ask()
    portfolio.refused("batch", f"answer {item} --text yes --via orchestrator", thread=WORKER)
    portfolio.refused("launch", "--by", "t3:orch", "--to", "t3:new", "--repo", "extra", "--note", "n", thread=WORKER)


def test_a_launch_is_refused_under_another_threads_name(portfolio):
    portfolio.refused("launch", "--by", "t3:orch", "--to", "t3:new", "--repo", "extra", "--note", "n", thread="rogue")


# ---- decision classes ----------------------------------------------------------------------------

def test_the_ea_answers_a_steerable_ask_and_leaves_one_audit_line(portfolio):
    item = portfolio.ask(*STEER)
    portfolio.ok("answer", item, "--text", "App\nfirst", "--via", "ea", thread="ea")
    row, = portfolio.data()["ea_audit"]
    assert (row["by"], row["item"], row["text"]) == ("t3:ea", int(item), "App first")
    assert portfolio.item(item)["answered_via"] == "ea"


@pytest.mark.parametrize("kind", ["prod-release", "look-direction", "limit-change", "destructive-action",
                                  "external-message", "spend-increase", "routing-mode"])
@pytest.mark.parametrize(("via", "thread"), [("ea", "ea"), ("orchestrator", "orch"), ("ea", None), ("page", "ea")])
def test_no_agent_answers_an_owner_hard_gate(portfolio, kind, via, thread):
    item = portfolio.ask("--decision", kind, "--candidate", SHA)
    assert "relay-owner" in portfolio.refused("answer", item, "--text", "Yes", "--via", via, thread=thread)


@pytest.mark.parametrize("repo", ["app", "other"])
def test_the_ea_cannot_answer_an_unclassified_or_unmanaged_ask(portfolio, repo):
    item = portfolio.ask(*(STEER if repo == "other" else ()), repo=repo)
    portfolio.refused("answer", item, "--text", "Yes", "--via", "ea", thread="ea")


@pytest.mark.parametrize("weaker", [STEER, ()])
@pytest.mark.parametrize("thread", ["ea", "orch", "lead"])
def test_an_open_hard_gate_cannot_be_asked_again_as_a_weaker_kind(portfolio, weaker, thread):
    item = portfolio.ask(*RELEASE)
    portfolio.refused("ask", item, "--question", "Which one?", *weaker, thread=thread)


@pytest.mark.parametrize("thread", ["rogue", "stranger", "nobody"])
def test_an_unrelated_thread_cannot_change_a_recorded_decision(portfolio, thread):
    item = portfolio.ask(*RELEASE)
    line = f"ask {item} --question ship --decision prod-release --candidate {OTHER_SHA}"
    assert portfolio("batch", line, thread=thread).code != 0
    assert portfolio.item(item)["decision"]["candidate"] == SHA


@pytest.mark.parametrize("thread", ["rogue", "nobody", "lead"])
def test_only_a_live_lead_or_manager_records_a_first_decision(portfolio, thread):
    item = portfolio.ok("add", "--repo", "app", "--title", "Choose")
    portfolio.edit(lambda data: data["conductors"]["app"].update(seen=STALE))  # `lead` is the stale one.
    portfolio.refused("ask", item, "--question", "Ship?", *RELEASE, thread=thread)


MOVES = {"move": lambda item: ("move", item, "--repo", "other"),
         "rekey": lambda item: ("rekey", "--from", "app", "--to", "other", "--item", item)}


@pytest.mark.parametrize("command", sorted(MOVES))
@pytest.mark.parametrize("thread", ["rogue", "lead", "orch"])
def test_an_item_never_moves_between_projects_without_control_of_both(portfolio, command, thread):
    item = portfolio.ok("add", "--repo", "app", "--title", "Undecided")
    portfolio.refused(*MOVES[command](item), thread=thread)


@pytest.mark.parametrize("command", sorted(MOVES))
def test_an_item_cannot_leave_a_scope_the_user_holds(portfolio, command):
    item = portfolio.ok("add", "--repo", "app", "--title", "Held")
    portfolio.ok("hold", "--repo", "app", "--tier", "owner-constraint", "--reason", "Demo", "--evidence", "m", thread="orch")
    done = portfolio(*MOVES[command](item))
    assert (done.code, "the user's hold h1" in done.err) == (2, True)


@pytest.mark.parametrize("weaker", [STEER, ()])
def test_an_answered_hard_gate_never_becomes_a_weaker_ask(portfolio, weaker):
    item = portfolio.ask(*RELEASE)
    portfolio.ok(*relay(item, "No", "reject"), thread="ea")
    portfolio.refused("ask", item, "--question", "Which one?", *weaker, thread="ea")


def test_a_lead_acts_only_on_a_scope_where_it_is_live(portfolio):
    for key in ("mine", "second"):
        portfolio.ok("hello", "--repo", key, "--session", "t3:mine", "--david", thread="mine")
    item = portfolio.ok("add", "--repo", "second", "--title", "Choose")
    portfolio.ok("ask", item, "--question", "Which?", thread="mine")
    portfolio.edit(lambda data: data["conductors"]["second"].update(seen=STALE))
    assert "stale" in portfolio.refused("answer", item, "--text", "Red", "--via", "orchestrator", thread="mine")
    assert "stale" in portfolio.refused("ask", item, "--question", "Ship?", *RELEASE, thread="mine")


@pytest.mark.parametrize("via", ["page", "terminal", "discord"])
def test_no_t3_thread_answers_as_the_user_even_when_unregistered(portfolio, via):
    portfolio.refused("answer", portfolio.ask(*STEER), "--text", "ok", "--via", via, thread="nobody")


def test_an_operational_decision_is_never_parked(portfolio):
    item = portfolio.ok("add", "--repo", "app", "--title", "Pick a parser")
    done = portfolio("ask", item, "--question", "Which?", "--decision", "engineering", thread="lead")
    assert done.code == 2 and "--note" in done.err
    assert portfolio.item(item)["state"] == "queued"


def test_a_lead_cannot_answer_its_own_ask_but_an_owner_started_lead_can(portfolio):
    portfolio.refused("answer", portfolio.ask(), "--text", "Yes", "--via", "orchestrator", thread="lead")
    portfolio.ok("hello", "--repo", "mine", "--session", "t3:mine", "--david", thread="mine")
    item = portfolio.ok("add", "--repo", "mine", "--title", "Choose")
    portfolio.ok("ask", item, "--question", "Which?", thread="mine")
    portfolio.ok("answer", item, "--text", "Red", "--via", "orchestrator", thread="mine")


# ---- the user's decision, relayed ----------------------------------------------------------------

def approval(portfolio, item, candidate=SHA):  # noqa: F811
    return portfolio("owner-approval", item, "--candidate", candidate, "--decision", "prod-release", thread="lead").code


def test_a_relayed_approval_satisfies_the_gate_for_that_commit_only(portfolio):
    item = portfolio.ask(*RELEASE)
    portfolio.ok(*relay(item), thread="ea")
    assert (approval(portfolio, item), approval(portfolio, item, OTHER_SHA)) == (0, UNAUTHORIZED)
    receipt = portfolio.item(item)["owner_relay"]
    assert (receipt["quote"], receipt["message"], receipt["candidate"]) == ("Yes, ship it", "msg-1", SHA)


def test_a_new_candidate_invalidates_an_earlier_approval(portfolio):
    item = portfolio.ask(*RELEASE)
    portfolio.ok(*relay(item), thread="ea")
    portfolio.ok("ask", item, "--question", "Now this one?", "--decision", "prod-release", "--candidate", OTHER_SHA,
                 thread="lead")
    assert (approval(portfolio, item), approval(portfolio, item, OTHER_SHA)) == (UNAUTHORIZED, UNAUTHORIZED)
    assert portfolio(*relay(item), thread="ea").code == 2


@pytest.mark.parametrize("hard, second_hard", [(True, True), (True, False), (False, True), (False, False)])
def test_owner_message_binds_once_per_item(hard, second_hard):
    data = {}
    bind_message(data, "msg-1", "#1", hard)
    bind_message(data, "msg-1", "#2", second_hard)
    with pytest.raises(Fail, match="message msg-1 was already used for #1"):
        bind_message(data, "msg-1", "#1", hard)
    with pytest.raises(Fail, match="message msg-1 was already used for #2"):
        bind_message(data, "msg-1", "#2", second_hard)


def test_one_owner_message_approves_one_commit_of_one_item(portfolio):
    item = portfolio.ask(*RELEASE)
    portfolio.ok(*relay(item), thread="ea")
    second = portfolio.ask(*RELEASE)  # only after the first is answered: two open asks would be one decision
    portfolio.ok("ask", item, "--question", "Now this one?", "--decision", "prod-release", "--candidate", OTHER_SHA,
                 thread="lead")
    assert "msg-1" in portfolio.refused(*relay(item, candidate=OTHER_SHA), thread="ea")
    assert json.loads(portfolio.ok(*relay(second), thread="ea"))["message"] == "msg-1"
    assert approval(portfolio, second) == 0


def test_a_rejection_cannot_be_relayed_again_as_an_approval(portfolio):
    item = portfolio.ask(*RELEASE)
    portfolio.ok(*relay(item, "No", "reject"), thread="ea")
    portfolio.ok("ask", item, "--question", "Which one?", *RELEASE, thread="lead")
    assert "msg-1" in portfolio.refused(*relay(item, "No", "approve"), thread="ea")


def test_an_approval_is_spent_even_when_the_same_commit_is_asked_again_at_once(portfolio, monkeypatch):
    monkeypatch.setattr("flowstate.now", lambda: "2099-01-01T00:00:00Z")  # Every ask in the same second.
    item = portfolio.ask(*RELEASE)
    portfolio.ok(*relay(item), thread="ea")
    for candidate in (OTHER_SHA, SHA):
        portfolio.ok("ask", item, "--question", "Ship?", "--decision", "prod-release", "--candidate", candidate, thread="lead")
    portfolio.refused(*relay(item), thread="ea")
    assert approval(portfolio, item) == UNAUTHORIZED


def test_a_routing_message_is_not_replayed_after_the_user_changed_the_mode(portfolio):
    words = ("--owner-quote", "Use reserve", *WORDS)
    portfolio.ok("routing-set", "reserve", *words, thread="ea")
    portfolio.ok("routing-set", "normal")
    portfolio.refused("routing-set", "reserve", *words, thread="ea")


def test_an_approval_message_is_not_reused_to_lift_a_hold(portfolio):
    portfolio.ok("hold", "--repo", "app", "--tier", "owner-constraint", "--reason", "Demo", "--evidence", "m", thread="orch")
    portfolio.ok(*relay(portfolio.ask(*RELEASE)), thread="ea")
    portfolio.refused("hold-lift", "h1", "--reason", "Done", "--owner-quote", "Yes, ship it", *WORDS, thread="ea")


def routing_mode(portfolio):
    return portfolio.ok("routing-status")


@pytest.mark.parametrize("thread", ["ea", "rogue", "nobody"])
def test_an_agent_changes_the_routing_mode_only_with_the_users_words(portfolio, thread):
    portfolio.refused("routing-set", "reserve", thread=thread)
    assert routing_mode(portfolio) == "normal"
    words = ("--owner-quote", "Switch to reserve", *WORDS)
    portfolio.ok("routing-set", "reserve", *words, thread=thread)
    assert routing_mode(portfolio) == "reserve"
    portfolio.refused("routing-set", "budget", *words, thread=thread)


@pytest.mark.parametrize("thread", ["orch", "lead"])
def test_a_thread_the_user_does_not_talk_to_never_changes_the_routing_mode(portfolio, thread):
    portfolio.refused("routing-set", "reserve", "--owner-quote", "Switch", *WORDS, thread=thread)


def test_a_relayed_rejection_is_not_an_approval(portfolio):
    item = portfolio.ask(*RELEASE)
    portfolio.ok(*relay(item, "Not yet", "reject"), thread="ea")
    assert approval(portfolio, item) == UNAUTHORIZED


@pytest.mark.parametrize("thread", ["orch", "lead", "rogue", None])
def test_only_the_thread_the_user_talks_to_relays(portfolio, thread):
    portfolio.refused(*relay(portfolio.ask(*RELEASE)), thread=thread)


def test_an_orchestrator_with_no_ea_relays_for_its_own_project(portfolio):
    portfolio.monkeypatch.chdir(portfolio.roots["other"])  # A release is filed from its own project's checkout.
    item = portfolio.ask(*RELEASE, repo="other")
    portfolio.ok(*relay(item), thread="rogue")
    assert approval(portfolio, item) == 0


@pytest.mark.parametrize(("text", "code"), [("approve: Release this commit", 0), ("Yes.", 0),
                                            ("reject: Do not release it", UNAUTHORIZED),
                                            ("Yes, but not this build", UNAUTHORIZED)])
def test_a_direct_answer_approves_only_when_it_is_a_plain_yes(portfolio, text, code):
    item = portfolio.ask(*RELEASE)
    portfolio.ok("answer", item, "--text", text, "--via", "page")
    assert approval(portfolio, item) == code


# ---- rotation ------------------------------------------------------------------------------------

@pytest.fixture
def rotated(portfolio):  # noqa: F811
    """`orch` handed over to `orch2` while it held a ticket grant, a hold and an undelivered report."""
    portfolio.ticket = portfolio.ok("ticket", "open", "--repo", "app", "--title", "T", "--root", "t3:orch", thread="orch")
    portfolio.ok("ticket", "wake", portfolio.ticket, "--session", "t3:lead", thread="lead")
    portfolio.ok("hold", "--repo", "app", *HOLD, thread="orch")
    portfolio.ok("orchestrator-report", portfolio.ticket, "--text", "Blocked", "--handoff", "run-1", "--next-action",
                 "Decide", thread="lead")
    portfolio.before = portfolio.data()
    row = json.loads(portfolio.ok("rotate-orchestrator", "prepare", "--summary", "s", thread="orch"))
    host = ("--path", portfolio.roots["app"], "--environment-id", "env-1", "--project-id", "proj-app")
    portfolio.ok("portfolio-add", *host, thread="ea")
    portfolio.ok("rotate-orchestrator", "transfer", row["id"], "--to", "t3:orch2", *host,
                 "--authorized-by", "msg-rotation", thread="ea")
    return portfolio


def test_rotation_keeps_project_manager_and_provenance(rotated):
    kept = ("role", "reports_to", "project_binding", "root_provenance")
    old, new = rotated.before["coordinators"]["t3:orch"], rotated.data()["coordinators"]["t3:orch2"]
    assert {key: new[key] for key in kept} == {key: old[key] for key in kept}


def test_rotation_keeps_holds_deliveries_and_the_ticket_grant(rotated):
    after = rotated.data()
    assert (after["holds"], after["items"]) == (rotated.before["holds"], rotated.before["items"])
    assert rotated.ok("ticket", "authority", rotated.ticket, "--session", "t3:lead", thread="lead")
    rotated.refused("hold", "--repo", "app", *HOLD, thread="orch")
    rotated.ok("hold-lift", "h1", "--reason", "Room again", thread="orch2")
