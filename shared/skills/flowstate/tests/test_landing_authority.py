"""The landing preflight binds the live grant, destination, evidence and Owner decision."""
import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest
from _ea_helpers import OTHER_SHA, STALE, UNAUTHORIZED, WORKER, portfolio  # noqa: F401
from flowstate_core import ea_events
from flowstate_core.store import project_identity
from flowstate_core.write_guard import EXIT_REFUSED


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_user_config_schema_requires_deployment_targets_and_isolation():
    schema = Path(__file__).parents[1] / "config.schema.json"
    user = json.loads(schema.read_text(encoding="utf-8"))["$defs"]["user"]
    assert "landing" in user["properties"]
    actions = user["properties"]["landing"]["additionalProperties"]["properties"]
    assert set(actions["staging"]["required"]) == {"target", "evidence_dir", "isolated", "auto_promotes"}
    assert set(actions["production"]["required"]) == {"target", "evidence_dir"}


@pytest.fixture
def landing(portfolio):
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "candidate",
                    "--allow-empty"], check=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    project = project_identity()
    config, evidence = Path.home() / ".flowstate/config.json", Path.home() / "evidence"
    target = {"target": "preview", "isolated": True, "auto_promotes": False, "evidence_dir": str(evidence)}
    destinations = {"staging": target, "production": {**target, "target": "live"}}
    write_json(config, {"store": str(portfolio.store), "landing": {project: destinations}})
    return portfolio, sha, project, config, evidence


def check(landing, thread="lead", *, action="staging", repo="app", target="preview", candidate=None, extra=()):
    world, sha, *_ = landing
    return world("landing-authority", "--repo", repo, "--action", action, "--target", target,
                 "--candidate", candidate or sha, *extra, thread=thread)


def evidence_for(landing, deployment="staging", destination="preview", **override):
    _, sha, project, _, directory = landing
    record = {"project": project, "repo": "app", "action": deployment, "target": destination, "candidate": sha,
              "review": "pass", "ci": "pass", "qa": "pass"}
    write_json(directory / deployment / f"{sha}.json", {**record, **override})


@pytest.mark.parametrize("actor", ["lead", "orch"])
def test_explicit_grant_and_exact_isolated_evidence_allow_staging_without_writes(landing, actor):
    evidence_for(landing)
    before = landing[0].path.read_bytes()
    done = check(landing, actor)
    assert done.code == 0, done.err
    assert json.loads(done.out)["candidate"] == landing[1]
    assert landing[0].path.read_bytes() == before


@pytest.mark.parametrize(("actor", "code", "reason"), [
    (None, UNAUTHORIZED, "local"), (WORKER, EXIT_REFUSED, "delegated worker"), ("ea", UNAUTHORIZED, "ea"),
    ("nobody", UNAUTHORIZED, "unregistered"), ("rogue", UNAUTHORIZED, "project"),
])
def test_other_roles_cannot_land(landing, actor, code, reason):
    evidence_for(landing)
    done = check(landing, actor)
    assert (done.code, reason in done.err) == (code, True)


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("seen", STALE, "stale"), ("project_binding", None, "project"), ("predecessor", "t3:nobody", "grant chain"),
    ("predecessor", "t3:rogue", "grant chain"),
])
def test_lead_needs_a_fresh_project_bound_grant(landing, field, value, reason):
    evidence_for(landing)
    landing[0].edit(lambda data: data["conductors"]["app"].update({field: value}))
    done = check(landing)
    assert (done.code, reason in done.err) == (UNAUTHORIZED, True)


def test_an_explicitly_settled_lead_cannot_reuse_a_registry_entry(landing):
    evidence_for(landing)
    landing[0].edit(lambda data: data.setdefault("settled", {}).update({"t3:lead": {"scope": "app"}}))
    done = check(landing)
    assert (done.code, "retired" in done.err) == (UNAUTHORIZED, True)


@pytest.mark.parametrize(("field", "value"), [("isolated", None), ("auto_promotes", True), ("auto_promotes", 0)])
def test_staging_requires_positive_isolation_and_no_auto_promotion(landing, field, value):
    _, _, project, config, _ = landing
    evidence_for(landing)
    data = json.loads(config.read_text(encoding="utf-8"))
    data["landing"][project]["staging"][field] = value
    write_json(config, data)
    done = check(landing)
    assert (done.code, "isolation" in done.err) == (UNAUTHORIZED, True)


def test_staging_cannot_name_the_configured_production_target(landing):
    _, _, project, config, _ = landing
    evidence_for(landing)
    data = json.loads(config.read_text(encoding="utf-8"))
    data["landing"][project]["production"]["target"] = "preview"
    write_json(config, data)
    done = check(landing)
    assert (done.code, "production target" in done.err) == (UNAUTHORIZED, True)


@pytest.mark.parametrize("field", ["review", "ci", "qa", "candidate", "repo", "project", "action", "target"])
def test_staging_requires_passes_bound_to_this_landing(landing, field):
    evidence_for(landing, **{field: "wrong"})
    done = check(landing)
    assert (done.code, field in done.err) == (UNAUTHORIZED, True)


def test_staging_requires_a_receipt_from_the_configured_directory(landing):
    done = check(landing)
    assert (done.code, "evidence" in done.err) == (UNAUTHORIZED, True)


def test_staging_refuses_a_different_target(landing):
    evidence_for(landing)
    done = check(landing, target="live")
    assert (done.code, "target" in done.err) == (UNAUTHORIZED, True)


def test_landing_cannot_use_an_alternate_ledger(landing, monkeypatch, tmp_path):
    evidence_for(landing)
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path / "alternate"))
    done = check(landing)
    assert (done.code, "configured ledger" in done.err) == (UNAUTHORIZED, True)


def test_lead_handoff_retains_the_scope_grant(landing):
    world = landing[0]
    evidence_for(landing)
    world.ok("handoff", "--from", "t3:lead", "--to", "t3:new-lead", "--scope", "app", "--note", "Rotate", thread="lead")
    assert check(landing, "new-lead").code == 0
    assert check(landing, "lead").code == UNAUTHORIZED


def test_ea_launched_orchestrator_lands_using_the_registered_grant(landing):
    world = landing[0]
    evidence_for(landing)
    world.edit(lambda data: data["coordinators"]["t3:orch"].update(seen=STALE))
    world.ok("portfolio-add", "--path", world.roots["app"], "--environment-id", "host", "--project-id", "project")
    launch = world.ok("launch-orchestrator", "prepare", "--path", world.roots["app"], "--authorized-by", "start", thread="ea")
    world.ok("launch-orchestrator", "register", json.loads(launch)["id"], "--to", "t3:new-orch", "--environment-id", "host",
             "--project-id", "project", thread="ea")
    done = check(landing, "new-orch")
    assert done.code == 0, done.err


def test_a_reporting_line_is_no_substitute_for_a_registered_ea_launch(landing):
    evidence_for(landing)

    def remove_root(data):
        entry = data["coordinators"]["t3:orch"]
        entry.pop("root")
        entry["predecessor"] = "t3:ea"

    landing[0].edit(remove_root)
    done = check(landing, "orch")
    assert (done.code, "no Owner-authorized Orchestrator launch" in done.err) == (UNAUTHORIZED, True)


def retired_ancestor(landing, **fields):
    """Put a retired, EA-launched registration with no `role` above the live Orchestrator."""
    def change(data):
        live = data["coordinators"]["t3:orch"]
        live.pop("root", None)
        live["predecessor"] = "t3:old"
        data.setdefault("settled", {})["t3:old"] = {"predecessor": "t3:ea", "coordinator_successor": "t3:orch", **fields}
        data.setdefault("orchestrator_launches", {})["old"] = {
            "status": "registered", "project": landing[2], "new": "t3:old", "by": "t3:ea", "authorized_by": "start"}

    landing[0].edit(change)


@pytest.mark.parametrize("actor", ["lead", "orch"])
def test_a_live_orchestrator_registration_without_a_role_is_an_orchestrator(landing, actor):
    evidence_for(landing)
    landing[0].edit(lambda data: data["coordinators"]["t3:orch"].pop("role", None))
    done = check(landing, actor)
    assert done.code == 0, done.err


def test_a_retired_registration_with_a_successor_and_no_role_is_an_orchestrator(landing):
    evidence_for(landing)
    retired_ancestor(landing, project_binding=landing[2])
    done = check(landing)
    assert done.code == 0, done.err


@pytest.mark.parametrize("binding", [{}, {"project_binding": None}], ids=["missing", "null"])
def test_a_retired_ancestor_without_a_project_binding_does_not_cross_projects(landing, binding):
    evidence_for(landing)
    retired_ancestor(landing, role="orchestrator", **binding)
    done = check(landing)
    assert done.code == 0, done.err


@pytest.mark.parametrize("fields", [{"project_binding": "elsewhere"}, {"scope": "other"}], ids=["project", "scope"])
def test_a_retired_ancestor_of_another_project_or_scope_is_refused(landing, fields):
    evidence_for(landing)
    retired_ancestor(landing, **fields)
    done = check(landing)
    assert (done.code, "different scope or project" in done.err) == (UNAUTHORIZED, True)


def release(landing, candidate=None, *, repo="app", answer="Yes"):
    world, sha, *_ = landing
    evidence_for(landing, "production", "live")
    item = world.ask("--decision", "prod-release", "--candidate", candidate or sha, repo=repo)
    if answer:
        world.ok("answer", item, "--text", answer, "--via", "terminal")
    return "--item", item


def historical_release(landing, candidate=None, *, repo="app", answer="Yes"):
    """A release ask stored before filing was gated: the shape the old binding wrote, never a way to file one."""
    world, sha, *_ = landing
    item = world.ask("--decision", "limit-change", "--candidate", candidate or sha, repo=repo)

    def stored(data):
        decision = next(row for row in data["items"] if row["id"] == int(item))["decision"]
        project = data["conductors"][repo]["project_binding"]
        decision.update(kind="prod-release", landing_scope=repo, landing_project=project)

    world.edit(stored)
    if answer:
        world.ok("answer", item, "--text", answer, "--via", "terminal")
    return "--item", item


def test_production_requires_and_accepts_the_exact_owner_release(landing):
    evidence_for(landing, "production", "live")
    extra = release(landing)
    done = check(landing, action="production", target="live", extra=extra)
    assert done.code == 0, done.err
    assert json.loads(done.out)["item"] == int(extra[1])


def test_production_accepts_an_owner_release_relayed_by_the_ea(landing):
    evidence_for(landing, "production", "live")
    world, sha, *_ = landing
    extra = release(landing, answer=None)
    world.ok("relay-owner", extra[1], "--quote", "Yes, release it", "--message", "message", "--verdict", "approve",
             "--candidate", sha, thread="ea")
    done = check(landing, action="production", target="live", extra=extra)
    assert done.code == 0, done.err


def test_production_requires_an_explicit_item(landing):
    evidence_for(landing, "production", "live")
    done = check(landing, action="production", target="live")
    assert (done.code, "needs --item" in done.err) == (UNAUTHORIZED, True)


def test_production_rejects_approval_for_a_different_hard_gate(landing):
    evidence_for(landing, "production", "live")
    world, sha, *_ = landing
    item = world.ask("--decision", "limit-change", "--candidate", sha)
    world.ok("answer", item, "--text", "Yes", "--via", "terminal")
    done = check(landing, action="production", target="live", extra=("--item", item))
    assert (done.code, "ask is about limit-change" in done.err) == (UNAUTHORIZED, True)


@pytest.mark.parametrize(("repo", "candidate", "answer", "reason"), [
    ("app", None, "No", "plain approval"), ("app", None, None, "has not answered"),
    ("app", OTHER_SHA, "Yes", "ask is about"), ("other", None, "Yes", "scope"),
])
def test_production_refuses_other_approval(landing, repo, candidate, answer, reason):
    evidence_for(landing, "production", "live")
    extra = historical_release(landing, candidate, repo=repo, answer=answer)
    done = check(landing, action="production", target="live", extra=extra)
    assert (done.code, reason in done.err) == (UNAUTHORIZED, True)


def test_moving_a_release_item_does_not_move_its_approval(landing):
    evidence_for(landing, "production", "live")
    extra = historical_release(landing, repo="other")
    landing[0].ok("move", extra[1], "--repo", "app")
    done = check(landing, action="production", target="live", extra=extra)
    assert (done.code, "ask was bound" in done.err) == (UNAUTHORIZED, True)


@pytest.fixture
def filing(landing, monkeypatch):
    """A mapped project with one open release ask, which a refused filing would replace."""
    world = landing[0]
    sent = Mock(return_value=("sent", None))
    monkeypatch.setattr(ea_events, "send_handoff", sent)
    world.ok("portfolio-add", "--path", world.roots["app"], "--environment-id", "host", "--project-id", "project",
             thread="ea")
    earlier = release(landing, answer=None)[1]
    (landing[4] / "production" / f"{landing[1]}.json").unlink()
    item = world.ok("add", "--repo", "app", "--title", "Release")
    sent.reset_mock()
    return item, earlier, sent


def file_release(landing, filing, thread="lead", candidate=None):
    """The refused or accepted filing, and whether it left the ledger alone and sent nothing."""
    world, sha, *_ = landing
    item, earlier, sent = filing
    before = world.path.read_bytes()
    done = world("ask", item, "--question", "Release it?", "--decision", "prod-release", "--candidate", candidate or sha,
                 "--replaces", earlier, thread=thread)
    return done, world.path.read_bytes() == before and not sent.called


def refused_filing(landing, filing, reason, **how):
    done, untouched = file_release(landing, filing, **how)
    assert (done.code, reason in done.err, untouched) == (UNAUTHORIZED, True, True), (done.code, done.err)


def test_release_filing_requires_evidence(landing, filing):
    refused_filing(landing, filing, "evidence")


@pytest.mark.parametrize(("field", "value"), [
    ("review", "fail"), ("ci", "fail"), ("qa", "fail"), ("review", None), ("candidate", OTHER_SHA), ("repo", "other"),
    ("project", "elsewhere"), ("action", "staging"), ("target", "preview"),
])
def test_release_filing_requires_passes_bound_to_this_release(landing, filing, field, value):
    evidence_for(landing, "production", "live", **{field: value})
    refused_filing(landing, filing, field)


def test_release_filing_requires_the_commit_locally_despite_evidence(landing, filing):
    evidence_for((landing[0], OTHER_SHA, *landing[2:]), "production", "live")
    refused_filing(landing, filing, "commit", candidate=OTHER_SHA)


@pytest.mark.parametrize("missing", ["landing", "project", "production", "target"])
def test_release_filing_requires_a_configured_production_target(landing, filing, missing):
    _, _, project, config, _ = landing
    evidence_for(landing, "production", "live")
    data = json.loads(config.read_text(encoding="utf-8"))
    holder = {"landing": data, "project": data["landing"], "production": data["landing"][project],
              "target": data["landing"][project]["production"]}[missing]
    del holder[project if missing == "project" else missing]
    write_json(config, data)
    refused_filing(landing, filing, "target is absent")


def test_release_filing_refuses_another_projects_checkout(landing, filing, monkeypatch):
    evidence_for(landing, "production", "live")
    monkeypatch.chdir(landing[0].roots["other"])
    refused_filing(landing, filing, "project")


def test_release_filing_requires_the_configured_ledger(landing, filing):
    _, _, _, config, _ = landing
    evidence_for(landing, "production", "live")
    data = json.loads(config.read_text(encoding="utf-8"))
    write_json(config, {**data, "store": str(config.parent / "elsewhere")})
    refused_filing(landing, filing, "configured ledger")


@pytest.mark.parametrize(("thread", "reason"), [(None, "local"), ("ea", "ea")])
def test_release_filing_requires_a_landing_role(landing, filing, thread, reason):
    evidence_for(landing, "production", "live")
    refused_filing(landing, filing, reason, thread=thread)


def test_release_filing_requires_the_grant_chain(landing, filing):
    evidence_for(landing, "production", "live")
    landing[0].edit(lambda data: data["conductors"]["app"].update(predecessor="t3:rogue"))
    refused_filing(landing, filing, "grant chain")


def land_item(landing, item):
    return check(landing, action="production", target="live", extra=("--item", item))


@pytest.mark.parametrize("actor", ["lead", "orch"])
def test_a_ready_release_is_asked_but_never_approved_and_landing_rechecks(landing, filing, actor):
    evidence_for(landing, "production", "live")
    done, _ = file_release(landing, filing, thread=actor)
    assert done.code == 0, done.err
    world, item = landing[0], filing[0]
    decision = world.item(item)["decision"]
    assert (decision["landing_scope"], decision["landing_project"]) == ("app", landing[2])
    assert "has not answered" in land_item(landing, item).err
    world.ok("answer", item, "--text", "Yes", "--via", "terminal")
    assert land_item(landing, item).code == 0
    (landing[4] / "production" / f"{landing[1]}.json").unlink()
    later = land_item(landing, item)
    assert (later.code, "evidence" in later.err) == (UNAUTHORIZED, True)


def test_config_reference_says_who_records_evidence_without_a_gate_runner():
    text = (Path(__file__).parents[1] / "reference/config.md").read_text(encoding="utf-8")
    assert "Without one, the Lead that ran the gates records it, with real results only." in text
    assert 'to `"pass"` only when their checks pass' in text
