"""Registration and authority at shared ledger scope boundaries."""
import pytest

from _ea_helpers import STALE, WORKER, portfolio  # noqa: F401


@pytest.mark.parametrize(("caller", "command"), [
    (WORKER, ("handoff", "--from", "t3:mine", "--to", "t3:next", "--note", "Rotate")),
    ("stray", ("hello", "--repo", "mine", "--session", "t3:stray")),
    ("rogue", ("move", "1", "--repo", "other")),
    ("retired", ("rekey", "--from", "mine", "--to", "renamed")),
])
@pytest.mark.parametrize("root", [(), ("--david",)])
def test_unbound_live_lead_keeps_control_of_its_scope(portfolio, caller, command, root):
    portfolio.ok("hello", "--repo", "mine", "--session", "t3:mine", *root, thread="mine")
    portfolio.ok("add", "--repo", "mine", "--title", "Work")
    portfolio.edit(lambda data: data.setdefault("settled", {}).update({"t3:retired": {"scope": "old"}}))
    assert "may not" in portfolio.refused(*command, thread=caller)


@pytest.mark.parametrize(("successor", "error"), [
    ("t3:next t3:stranger", "exactly one"),
    ("t3:orch", "already a registered"),
    ("t3:ea", "already a registered"),
    ("t3:gone", "settled"),
])
def test_handoff_requires_a_single_available_successor(portfolio, successor, error):
    portfolio.edit(lambda data: data.setdefault("settled", {}).update({"t3:gone": {"scope": "other"}}))
    before = portfolio.path.read_bytes()
    done = portfolio("handoff", "--from", "t3:lead", "--to", successor, "--note", "Rotate", thread="lead")
    assert (done.code, error in done.err, portfolio.path.read_bytes() == before) == (2, True, True)


@pytest.mark.parametrize(("session", "thread", "error"), [
    ("t3:orch", "lead", "may not register"),
    ("t3:orch", "orch", "already a registered"),
    ("t3:ea", None, "already a registered"),
    ("t3:new t3:stranger", "new", "exactly one"),
])
def test_hello_checks_identity_and_role_on_a_new_scope(portfolio, session, thread, error):
    assert error in portfolio.refused("hello", "--repo", "extra", "--session", session, thread=thread)


def test_a_retired_thread_cannot_register_itself_on_a_new_scope(portfolio):
    portfolio.ok("handoff", "--from", "t3:lead", "--to", "t3:next", "--note", "Rotate")
    assert "is retired" in portfolio.refused("hello", "--repo", "extra", "--session", "t3:lead", thread="lead")


@pytest.mark.parametrize("command", ["move", "rekey-item", "rekey", "handoff"])
def test_live_registration_on_another_key_does_not_authorize_a_stale_scope(portfolio, command):
    portfolio.ok("hello", "--repo", "temp", "--session", "Lead t3:lead", thread="lead")
    item = portfolio.ok("add", "--repo", "app", "--title", "Undecided")
    portfolio.edit(lambda data: data["conductors"]["app"].update(seen=STALE))
    commands = {
        "move": ("move", item, "--repo", "temp"),
        "rekey-item": ("rekey", "--from", "app", "--to", "temp", "--item", item),
        "rekey": ("rekey", "--from", "app", "--to", "renamed"),
        "handoff": ("handoff", "--from", "t3:lead", "--to", "t3:next", "--scope", "app", "--note", "Rotate"),
    }
    assert "registration for app is stale" in portfolio.refused(*commands[command], thread="lead")
    portfolio.ok("hello", "--repo", "app", "--session", "Lead t3:lead", thread="lead")


def test_launch_cannot_reuse_a_stale_lead_from_another_project(portfolio):
    portfolio.edit(lambda data: data["conductors"]["other"].update(seen=STALE))
    before = portfolio.path.read_bytes()
    done = portfolio("launch", "--by", "t3:orch", "--to", "t3:stranger", "--repo", "app", "--replace",
                     "--note", "Rotate", thread="orch")
    assert (done.code, "another project" in done.err, portfolio.path.read_bytes() == before) == (2, True, True)


def test_an_earlier_root_registration_does_not_hide_a_launched_lead(portfolio):
    portfolio.ok("hello", "--repo", "temp", "--session", "t3:next", "--david")
    portfolio.edit(lambda data: data.update(conductors={
        "temp": dict(data["conductors"]["temp"], seen=STALE), **{
            key: data["conductors"][key] for key in ("app", "other")
        }
    }))
    portfolio.ok("launch", "--by", "t3:orch", "--to", "t3:next", "--repo", "app", "--replace",
                 "--note", "Rotate", thread="orch")
    before = portfolio.path.read_bytes()
    done = portfolio("orchestrator", "--session", "t3:next", thread="next")
    assert (done.code, "is the Lead of app" in done.err, portfolio.path.read_bytes() == before) == (2, True, True)


def test_case_variant_does_not_lose_the_scope_project_binding(portfolio):
    item = portfolio.ok("add", "--repo", "app", "--title", "Undecided")
    portfolio.edit(lambda data: data["items"][0].update(repo="APP"))
    assert "another Orchestrator or project" in portfolio.refused(
        "move", item, "--repo", "temp", thread="rogue")
