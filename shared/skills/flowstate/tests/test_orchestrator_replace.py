"""The user replaces a project's live Orchestrator from their own terminal (#2123).

One typed command names the exact Orchestrator and project. The EA spends it once on one launch, whose
verified thread starts its own chain while asks, holds, deliveries and lineage stay.
"""
import json
import subprocess

import pytest
from _ea_helpers import STALE, UNAUTHORIZED, WORKER, host_ids, mapped, portfolio, prepare  # noqa: F401
from _fresh_helpers import sandbox_env


def approve(world, target="t3:orch", name="app"):
    return json.loads(world.ok("replace-orchestrator", target, "--path", world.roots[name]))


def replace(world, approval, name="app"):
    return ("launch-orchestrator", "prepare", "--path", world.roots[name], "--replace", approval["id"])


def register(row, token="t3:fresh"):
    return ("launch-orchestrator", "register", row["id"], "--to", token, *host_ids("app"))


def launch_row(world, approval):
    return json.loads(world.ok(*replace(world, approval), thread="ea"))


def replaced(world):
    approval = approve(world)
    world.ok(*register(launch_row(world, approval)), thread="ea")
    return approval


def invalid(world, *args, thread="ea"):
    """The error text of a command that must exit 2 and leave the ledger as it was."""
    before = world.path.read_bytes()
    done = world(*args, thread=thread)
    assert (done.code, world.path.read_bytes() == before) == (2, True), (done.code, done.err)
    return done.err


def command(world, target="t3:orch", name="app"):
    return ("replace-orchestrator", target, "--path", world.roots[name])


def age(data):
    data["coordinators"]["t3:orch"].update(seen=STALE)


def second_live(data):
    data["coordinators"]["t3:own"] = dict(data["coordinators"]["t3:orch"], session="t3:own")


@pytest.fixture
def busy(mapped):
    """`app` under live `orch`, with a ticket it granted, an open ask, a hold and a pending delivery."""
    mapped.ticket = mapped.ok("ticket", "open", "--repo", "app", "--title", "T", "--root", "t3:orch", thread="orch")
    mapped.ok("ticket", "wake", mapped.ticket, "--session", "t3:lead", thread="lead")
    mapped.ask()
    mapped.ok("hold", "--repo", "app", "--tier", "owner-constraint", "--reason", "Demo", "--evidence", "msg",
              thread="orch")
    report = mapped.ok("add", "--repo", "app", "--title", "Report")
    mapped.ok("orchestrator-report", report, "--text", "Waiting", "--handoff", "h-1", "--next-action", "Review",
              thread="lead")
    return mapped


# ---- the replacement -----------------------------------------------------------------------------

def test_the_approval_names_the_exact_orchestrator_and_project(mapped):
    approval = approve(mapped)
    project = mapped.data()["coordinators"]["t3:orch"]["project_binding"]
    assert (approval["orchestrator"], approval["project"], approval["status"]) == ("t3:orch", project, "approved")


def test_the_successor_starts_a_new_chain_under_the_ea(busy):
    replaced(busy)
    entry = busy.data()["coordinators"]["t3:fresh"]
    assert (entry["predecessor"], entry["reports_to"]) == ("t3:ea", "t3:ea")
    assert busy.ok("chain", "t3:fresh") == "t3:ea"
    assert busy.ok("orchestrator-for", "--repo", "app") == "orchestrator: t3:fresh"
    assert "t3:orch" not in busy.data()["coordinators"]


def test_the_replaced_orchestrator_keeps_its_lineage_and_the_approval(mapped):
    approval = replaced(mapped)
    old = mapped.data()["settled"]["t3:orch"]
    assert (old["coordinator_successor"], old["replaced_by_approval"]) == ("t3:fresh", approval["id"])


def test_asks_holds_deliveries_and_ticket_grants_survive(busy):
    before = busy.data()
    replaced(busy)
    after = busy.data()
    assert (after["holds"], after["items"]) == (before["holds"], before["items"])
    assert busy.ok("ticket", "authority", busy.ticket, "--session", "t3:lead", thread="lead") == "authority ok root=t3:orch"


def test_a_legacy_orchestrator_with_no_project_binding_is_replaced(mapped):
    mapped.edit(lambda data: data["coordinators"]["t3:orch"].pop("project_binding"))
    replaced(mapped)
    assert mapped.ok("orchestrator-for", "--repo", "app") == "orchestrator: t3:fresh"


def test_a_retried_prepare_returns_the_same_launch_without_writing(mapped):
    approval = approve(mapped)
    first = mapped.ok(*replace(mapped, approval), thread="ea")
    before = mapped.path.read_bytes()
    assert mapped.ok(*replace(mapped, approval), thread="ea") == first
    assert mapped.path.read_bytes() == before


def test_the_launched_successor_proves_its_registration(mapped):
    approval = replaced(mapped)
    assert json.loads(mapped.ok("launch-orchestrator", "receipt", thread="fresh"))["id"] == approval["id"]


def test_a_pending_rotation_of_the_replaced_orchestrator_is_closed(mapped):
    mapped.ok("rotate-orchestrator", "prepare", "--summary", "Next", thread="orch")
    replaced(mapped)
    rows = mapped.data()["coordinator_rotations"].values()
    assert [row["status"] for row in rows] == ["superseded"]


# ---- who and what may be replaced ----------------------------------------------------------------

@pytest.mark.parametrize("thread", ["ea", "orch", "lead", "rogue", "nobody", WORKER])
def test_only_the_users_terminal_approves(mapped, thread):
    before = mapped.path.read_bytes()
    done = mapped(*command(mapped), thread=thread)
    assert done.code != 0
    assert mapped.path.read_bytes() == before


def test_an_agent_thread_is_refused_as_unauthorized(mapped):
    assert "own terminal" in mapped.refused(*command(mapped), thread="ea")


@pytest.mark.parametrize("thread", ["orch", "lead", "rogue", "nobody", None])
def test_only_a_live_ea_spends_the_approval(mapped, thread):
    mapped.refused(*replace(mapped, approve(mapped)), thread=thread)


@pytest.mark.parametrize(("target", "name"), [("t3:rogue", "app"), ("t3:orch", "other"), ("t3:lead", "app")])
def test_an_orchestrator_of_another_project_is_refused(mapped, target, name):
    assert "live Orchestrator" in invalid(mapped, *command(mapped, target, name), thread=None)


@pytest.mark.parametrize("change", [age, second_live])
def test_a_stale_or_contested_orchestrator_is_refused(mapped, change):
    mapped.edit(change)
    assert "live Orchestrator" in invalid(mapped, *command(mapped), thread=None)


def hold_other(data):
    data["coordinator_bindings"]["other"] = "t3:orch"


@pytest.mark.parametrize("change", [hold_other, lambda data: (
    hold_other(data), data["conductors"]["other"].pop("project_binding"))], ids=["bound", "unbound"])
def test_an_orchestrator_holding_two_projects_is_refused(mapped, change):
    mapped.edit(change)
    assert "more than one project" in invalid(mapped, *command(mapped), thread=None)


def test_a_scope_whose_project_cannot_be_told_is_refused(mapped):
    mapped.edit(lambda data: data["conductors"]["app"].update(path="/nonexistent", project_binding=None))
    assert "cannot tell" in invalid(mapped, *command(mapped), thread=None)


def test_a_ticket_grant_in_a_second_project_is_refused(mapped):
    ticket = mapped.ok("ticket", "open", "--repo", "app", "--title", "T", "--root", "t3:orch", thread="orch")
    mapped.edit(lambda data: next(i for i in data["items"] if i["id"] == int(ticket)).update(repo="other"))
    assert "more than one project" in invalid(mapped, *command(mapped), thread=None)


@pytest.mark.parametrize(("spelled", "why"), [("Other", "more than one project"), ("ghost", "cannot tell")])
def test_a_ticket_grant_is_placed_by_its_registered_scope_or_refused(mapped, spelled, why):
    ticket = mapped.ok("ticket", "open", "--repo", "app", "--title", "T", "--root", "t3:orch", thread="orch")
    mapped.edit(lambda data: next(i for i in data["items"] if i["id"] == int(ticket)).update(repo=spelled))
    assert why in invalid(mapped, *command(mapped), thread=None)


def test_a_mixed_case_scope_with_its_own_ticket_is_replaced(mapped):
    ticket = mapped.ok("ticket", "open", "--repo", "app", "--title", "T", "--root", "t3:orch", thread="orch")
    mapped.edit(lambda data: (
        next(i for i in data["items"] if i["id"] == int(ticket)).update(repo="App"),
        data["conductors"].update(App=data["conductors"].pop("app"))))
    assert approve(mapped)["status"] == "approved"


@pytest.mark.parametrize("step", ["prepare", "register"])
def test_a_launch_another_ea_prepared_is_refused(mapped, step):
    approval = approve(mapped)
    row = launch_row(mapped, approval)
    mapped.edit(lambda data: data["orchestrator_launches"][row["id"]].update(by="t3:earlier-ea"))
    args = replace(mapped, approval) if step == "prepare" else register(row)
    assert "another Executive Assistant" in invalid(mapped, *args)


def test_another_retired_grant_chain_does_not_block_the_replacement(mapped):
    ticket = mapped.ok("ticket", "open", "--repo", "app", "--title", "T", "--root", "t3:orch", thread="orch")
    mapped.edit(lambda data: (
        next(i for i in data["items"] if i["id"] == int(ticket))["authority"].update(root="t3:gone"),
        data.setdefault("settled", {}).update({"t3:gone": {"coordinator_successor": "t3:gone2"}})))
    approve(mapped)


def test_a_second_project_taken_on_after_the_approval_is_refused(mapped):
    row = launch_row(mapped, approve(mapped))
    mapped.edit(hold_other)
    assert "more than one project" in invalid(mapped, *register(row))


# ---- single use, stale, replayed, racing ---------------------------------------------------------

def test_an_approval_for_one_project_never_launches_another(mapped):
    assert "another project" in invalid(mapped, *replace(mapped, approve(mapped), name="other"))


def test_an_unknown_approval_is_refused(mapped):
    assert "no replacement approval" in invalid(mapped, *replace(mapped, {"id": "nope"}))


def test_a_spent_approval_cannot_be_replayed(mapped):
    approval = replaced(mapped)
    assert "already used" in invalid(mapped, *replace(mapped, approval))


def test_a_registered_replacement_takes_no_second_thread(mapped):
    row = launch_row(mapped, approve(mapped))
    mapped.ok(*register(row), thread="ea")
    assert "already registered" in invalid(mapped, *register(row, "t3:another"))


def test_an_old_approval_expires(mapped):
    approval = approve(mapped)
    mapped.edit(lambda data: data["orchestrator_replacements"][approval["id"]].update(approved=STALE))
    assert "expired" in invalid(mapped, *replace(mapped, approval))


@pytest.mark.parametrize("change", [age, second_live])
@pytest.mark.parametrize("step", ["prepare", "register"])
def test_an_orchestrator_that_changed_since_approval_is_refused(mapped, change, step):
    approval = approve(mapped)
    args = replace(mapped, approval) if step == "prepare" else register(launch_row(mapped, approval))
    mapped.edit(change)
    assert "live Orchestrator" in invalid(mapped, *args)


def test_a_later_approval_supersedes_an_earlier_launch(mapped):
    first = launch_row(mapped, approve(mapped))
    second = launch_row(mapped, approve(mapped))
    assert "superseded" in invalid(mapped, *register(first))
    mapped.ok(*register(second), thread="ea")


def test_a_fresh_thread_is_required(mapped):
    row = launch_row(mapped, approve(mapped))
    assert "launch a fresh thread" in invalid(mapped, *register(row, "t3:lead"))


def test_a_thread_in_another_host_project_is_refused(mapped):
    row = launch_row(mapped, approve(mapped))
    wrong = ("launch-orchestrator", "register", row["id"], "--to", "t3:fresh", *host_ids("other"))
    assert "do not use that thread" in invalid(mapped, *wrong)


def test_ordinary_launch_still_refuses_a_live_orchestrator(mapped):
    approve(mapped)
    assert "adopt --orchestrator t3:orch" in invalid(mapped, *prepare(mapped))


def test_ordinary_launch_never_reuses_a_replacement_launch(mapped):
    row = launch_row(mapped, approve(mapped))
    mapped.edit(age)
    assert json.loads(mapped.ok(*prepare(mapped), thread="ea"))["id"] != row["id"]


def test_prepare_takes_a_message_or_an_approval_not_both(mapped):
    with pytest.raises(SystemExit):
        mapped(*replace(mapped, approve(mapped)), "--authorized-by", "msg-9", thread="ea")


# ---- a missing Lead binding stays missing ---------------------------------------------------------

@pytest.fixture
def restricted(mapped):
    """Replaced while the Lead's scope named no project, so it may not land."""
    mapped.edit(lambda data: data["conductors"]["app"].pop("project_binding"))
    replaced(mapped)
    return mapped


def bound(world, key="app"):
    return world.data()["conductors"][key].get("project_binding")


def renew(world):
    return world.ok("orchestrator", "--session", "App t3:fresh", "--path", world.roots["app"], "--repo", "app",
                    thread="fresh")


def test_replacement_leaves_a_missing_binding_missing(restricted):
    assert bound(restricted) is None
    assert restricted.ok("orchestrator-for", "--repo", "app") == "orchestrator: t3:fresh"


def test_orchestrator_renewal_does_not_bind_the_restricted_scope(restricted):
    renew(restricted)
    assert bound(restricted) is None


def test_adoption_does_not_bind_the_restricted_scope(restricted):
    restricted.ok("launch-orchestrator", "adopt", "--orchestrator", "t3:fresh", "--path", restricted.roots["app"],
                  thread="ea")
    assert bound(restricted) is None


@pytest.mark.parametrize(("session", "thread"), [("L t3:lead", "lead"), ("L t3:lead2", None)])
def test_a_lead_registration_keeps_the_restriction(restricted, session, thread):
    restricted.ok("hello", "--repo", "app", "--session", session, "--path", restricted.roots["app"], thread=thread)
    renew(restricted)
    assert bound(restricted) is None


def test_a_lead_handoff_keeps_the_restriction(restricted):
    restricted.ok("handoff", "--from", "t3:lead", "--to", "t3:lead2", "--scope", "app", "--note", "n", thread="lead")
    renew(restricted)
    assert bound(restricted) is None


def test_a_later_ordinary_orchestrator_launch_does_not_bind_the_restricted_scope(restricted):
    restricted.edit(lambda data: data["coordinators"]["t3:fresh"].update(seen=STALE))
    row = json.loads(restricted.ok(*prepare(restricted), thread="ea"))
    restricted.ok(*register(row, "t3:next"), thread="ea")
    assert bound(restricted) is None


def test_an_ordinary_lead_launch_grants_the_binding_as_before(restricted):
    restricted.ok("launch", "--by", "t3:fresh", "--to", "t3:lead2", "--repo", "app", "--path",
                  restricted.roots["app"], "--note", "Brief", "--replace", thread="fresh")
    assert bound(restricted) == restricted.data()["coordinators"]["t3:fresh"]["project_binding"]
