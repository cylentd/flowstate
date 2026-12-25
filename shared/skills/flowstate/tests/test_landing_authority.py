"""The landing preflight binds the live grant, destination, evidence and Owner decision."""
import json
import subprocess
from pathlib import Path

import pytest
from _ea_helpers import OTHER_SHA, STALE, UNAUTHORIZED, WORKER, portfolio  # noqa: F401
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
    item = world.ask("--decision", "prod-release", "--candidate", candidate or sha, repo=repo)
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
    extra = release(landing, candidate, repo=repo, answer=answer)
    done = check(landing, action="production", target="live", extra=extra)
    assert (done.code, reason in done.err) == (UNAUTHORIZED, True)


def test_moving_a_release_item_does_not_move_its_approval(landing):
    evidence_for(landing, "production", "live")
    extra = release(landing, repo="other")
    landing[0].ok("move", extra[1], "--repo", "app")
    done = check(landing, action="production", target="live", extra=extra)
    assert (done.code, "ask was bound" in done.err) == (UNAUTHORIZED, True)


def test_config_reference_says_who_records_evidence_without_a_gate_runner():
    text = (Path(__file__).parents[1] / "reference/config.md").read_text(encoding="utf-8")
    assert "Without one, the Lead that ran the gates records it, with real results only." in text
    assert 'to `"pass"` only when their checks pass' in text
