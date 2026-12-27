"""Read-only ownership and host evidence checks for daily reconciliation."""
import json
import sys
from datetime import datetime, timezone

import pytest
from _fresh_helpers import FLOWSTATE

sys.path.insert(0, str(FLOWSTATE / "scripts"))
import thread_tidy  # noqa: E402
from flowstate_core.conductor_registry import ROOT_MARK  # noqa: E402


@pytest.fixture
def case():
    stamp = datetime.now(timezone.utc).isoformat()
    host = dict(environment="remote", thread="child", owner="lead", project="app", revision="turn",
                status="completed", observed=stamp, disposable=True, handoff=True, pinned=False,
                user=False, approval=False, hold=False, pr=False, work=False, tasks=False, settled=False)
    worker = dict(outcome="accepted", closed=stamp, delivered=stamp, delivered_thread="child", report="done",
                  observed=dict(environment="remote", thread="child", scope="app"),
                  remote=dict(requester="lead", assignment=dict(environment="remote", attempt="a", scope="app")))
    ledger = dict(conductors={"app": dict(session="t3:lead", seen=stamp)}, attempts={"a": worker}, items=[])
    return ledger, dict(first=host, fresh=host.copy(), attempt="a", target=["remote", "app", "child"])


def test_remote_handoff_read_only(case, tmp_path, monkeypatch, capsys):
    ledger, evidence = case
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    monkeypatch.setenv("T3CODE_THREAD_ID", "lead")
    path = tmp_path / "ledger.json"
    path.write_text(json.dumps(ledger), encoding="utf-8")
    proof = tmp_path / "proof.json"
    proof.write_text(json.dumps(evidence), encoding="utf-8")
    assert thread_tidy.main([str(proof)]) == 0
    assert json.loads(capsys.readouterr().out) == {"environmentId": "remote", "threadId": "child"}
    assert path.read_text(encoding="utf-8") == json.dumps(ledger)


@pytest.mark.parametrize("field", "pinned user approval hold pr work tasks settled".split())
def test_blockers(case, field):
    ledger, evidence = case
    for_read = dict(evidence["first"], **{field: True})
    assert not thread_tidy.eligible(ledger, dict(evidence, first=for_read, fresh=for_read), "lead")


@pytest.mark.parametrize("change", [dict(status="idle"), dict(environment="local"), dict(handoff=False),
                                    dict(disposable=1), dict(observed="2000-01-01T00:00:00Z"), dict(tasks=None)])
def test_uncertain_even_when_both_reads_agree(case, change):
    ledger, evidence = case
    read = dict(evidence["first"], **change)
    assert not thread_tidy.eligible(ledger, dict(evidence, first=read, fresh=read), "lead")


@pytest.mark.parametrize("registry", ["conductors", "coordinators", "executives"])
def test_registration_wins_over_completed_worker(case, registry):
    ledger, evidence = case
    ledger.setdefault(registry, {})["t3:child"] = dict(session="quiet t3:child")
    assert not thread_tidy.eligible(ledger, evidence, "lead")


def test_changed_turn_wrong_owner_or_incomplete_delivery(case):
    ledger, evidence = case
    assert not thread_tidy.eligible(ledger, evidence, "other")
    assert not thread_tidy.eligible(ledger, dict(evidence, fresh=dict(evidence["fresh"], revision="new")), "lead")
    ledger["attempts"]["a"]["outcome"] = "open"
    assert not thread_tidy.eligible(ledger, evidence, "lead")


def test_predecessor_requires_verified_direct_takeover(case):
    ledger, evidence = case
    ledger["settled"] = {"t3:old": dict(scope="app", settled=evidence["first"]["observed"])}
    read = dict(evidence["first"], thread="old", environment="local", status="idle")
    proof = dict(first=read, fresh=read, takeover=True, target=["local", "app", "old"])
    assert not thread_tidy.eligible(ledger, proof, "lead")
    ledger["conductors"]["app"]["predecessor"] = "t3:old"
    assert not thread_tidy.eligible(ledger, dict(proof, takeover=False), "lead")
    assert thread_tidy.eligible(ledger, proof, "lead")
    assert not thread_tidy.eligible(ledger, dict(proof, target=["other", "app", "old"]), "lead")


def test_scope_hold_blocks_completed_receipt(case):
    ledger, evidence = case
    ledger["holds"] = {"stop": dict(scope="app", tier="owner-constraint")}
    assert not thread_tidy.eligible(ledger, evidence, "lead")


def test_concurrent_attempt_on_same_thread_vetoes_receipt(case):
    ledger, evidence = case
    ledger["attempts"]["other"] = dict(outcome="open", codex_worker={"thread": "child"})
    assert not thread_tidy.eligible(ledger, evidence, "lead")


def test_local_receipt_requires_matching_worker_and_parent(case):
    ledger, evidence = case
    row = ledger["attempts"]["a"]
    del row["remote"]
    row["observed"] = {"scope": "app"}
    evidence.update(parent="lead", localEnvironment="remote")
    assert thread_tidy.eligible(ledger, evidence, "lead")
    row["codex_worker"] = {"thread": "another"}
    assert not thread_tidy.eligible(ledger, evidence, "lead")


@pytest.mark.parametrize("registry,field", [("executives", "ea_successor"), ("coordinators", "coordinator_successor")])
def test_retired_manager_requires_current_successor_and_no_conflicting_role(case, registry, field):
    ledger, evidence = case
    read = dict(evidence["first"], thread="old", status="idle")
    ledger[registry] = {"t3:lead": ledger["conductors"].pop("app")}
    ledger["settled"] = {"t3:old": {field: "t3:lead", "settled": read["observed"]}}
    proof = dict(first=read, fresh=read, takeover=True, target=["remote", "app", "old"])
    assert thread_tidy.eligible(ledger, proof, "lead")
    ledger["conductors"]["app"] = {"session": "quiet t3:old"}
    assert not thread_tidy.eligible(ledger, proof, "lead")


@pytest.mark.parametrize("items,held", [
    ([], False), (["running"], False), (["needs-david"], False),
    (["landed"], True), (["landed", "landed"], False),
])
def test_numeric_remote_task_requires_one_closed_unheld_item(case, items, held):
    ledger, evidence = case
    ledger["attempts"]["a"].update(task="2380", expected={"scope": "app"})
    ledger["items"] = [dict(id=2380, repo="app", state="landed")]
    assert thread_tidy.eligible(ledger, evidence, "lead")
    ledger["items"] = [dict(id=2380, repo="app", state=state) for state in items]
    if held:
        ledger["holds"] = {"pause": dict(item=2380, scope="app", tier="owner-constraint")}
    assert not thread_tidy.eligible(ledger, evidence, "lead")


@pytest.mark.parametrize("local", [True, False])
def test_dispatch_requires_unique_current_lead(case, local):
    ledger, evidence = case
    row = ledger["attempts"]["a"]
    row.update(expected={"scope": "app"}, task="2380", item=2380)
    ledger["items"].append(dict(id=2380, repo="app", state="landed"))
    if local:
        del row["remote"]
        row.update(observed={"scope": "app"}, codex_worker={"thread": "child"})
        evidence.update(parent="lead", localEnvironment="remote")
    assert thread_tidy.eligible(ledger, evidence, "lead")
    row["expected"]["scope"] = "other"
    assert not thread_tidy.eligible(ledger, evidence, "lead")
    row["expected"]["scope"] = "app"
    ledger["conductors"]["app"]["session"] = "t3:lead t3:other"
    assert not thread_tidy.eligible(ledger, evidence, "lead")


def test_binding_and_requester_do_not_grant_lead_role(case):
    ledger, evidence = case
    ledger["coordinators"] = {"t3:lead": dict(ledger["conductors"].pop("app"), root=ROOT_MARK)}
    ledger["coordinator_bindings"] = {"app": "t3:lead"}
    assert not thread_tidy.eligible(ledger, evidence, "lead")
    ledger["conductors"]["app"] = dict(session="t3:other", seen=evidence["fresh"]["observed"])
    assert not thread_tidy.eligible(ledger, evidence, "lead")


def test_bound_manager_stays_open_even_with_missing_registration(case):
    ledger, evidence = case
    ledger["coordinator_bindings"] = {"app": "t3:child"}
    assert not thread_tidy.eligible(ledger, evidence, "lead")


@pytest.mark.parametrize("key,entry", [
    ("APP", {"session": "t3:other"}), ("elsewhere", {}), ("elsewhere", {"session": ""}),
    ("elsewhere", {"session": "terminal", "coordinator": "t3:child"}),
])
def test_ambiguous_or_incomplete_registrations(case, key, entry):
    ledger, evidence = case
    ledger["conductors"][key] = entry
    assert not thread_tidy.eligible(ledger, evidence, "lead")


@pytest.mark.parametrize("manager", [
    {"session": "t3:manager", "reports_to": "t3:child"}, {}, {"session": "t3:other"},
])
def test_manager_route_must_exclude_target(case, manager):
    ledger, evidence = case
    ledger["coordinators"] = {"t3:manager": manager}
    assert not thread_tidy.eligible(ledger, evidence, "lead")


def test_local_parent_must_match(case):
    ledger, evidence = case
    del ledger["attempts"]["a"]["remote"]
    evidence.update(parent="other", localEnvironment="remote")
    assert not thread_tidy.eligible(ledger, evidence, "lead")


@pytest.mark.parametrize("report,allowed", [("  done \n\n", True), (" \n", False), (42, False)])
def test_worker_report_content(case, report, allowed):
    ledger, proof = case
    ledger["attempts"]["a"]["report"] = report
    assert thread_tidy.eligible(ledger, proof, "lead") is allowed


@pytest.mark.parametrize("field", ["coordinator", "reports_to"])
def test_lead_management_route_protects_target(case, field):
    ledger, proof = case
    ledger["conductors"]["app"][field] = "t3:child"
    assert not thread_tidy.eligible(ledger, proof, "lead")


@pytest.fixture
def retirement(case):
    ledger, evidence = case
    read = dict(evidence["first"], thread="old", status="idle")
    ledger["conductors"]["app"]["predecessor"] = "t3:old"
    ledger["settled"] = {"t3:old": dict(settled=read["observed"])}
    return ledger, dict(first=read, fresh=read, takeover=True, target=["remote", "app", "old"])


@pytest.mark.parametrize("change", [
    dict(restored=None, bound=False), dict(bound=False), dict(new="t3:other"), dict(scope="other"),
    dict(old="t3:other"), dict(id="other"), dict(abandoned=True), dict(restored_in_place=True),
])
def test_lead_rotation_requires_complete_matching_receipt(retirement, change):
    ledger, proof = retirement
    ledger["settled"]["t3:old"].update(scope="app", rotation="r")
    row = dict(id="r", old="t3:old", new="t3:lead", scope="app", wake_task="task")
    ledger["lead_rotations"] = {"r": row}
    row.update(restored=proof["first"]["observed"], bound=True)
    row.update(change)
    assert not thread_tidy.eligible(ledger, proof, "lead")


@pytest.mark.parametrize("wake", [dict(wake_task=None), dict(wake_task="task", bound=True)])
def test_restored_lead_rotation(retirement, wake):
    ledger, proof = retirement
    ledger["settled"]["t3:old"].update(scope="app", rotation="r")
    assert not thread_tidy.eligible(ledger, proof, "lead")
    row = dict(id="r", old="t3:old", new="t3:lead", scope="app", restored=proof["first"]["observed"], **wake)
    ledger["lead_rotations"] = {"r": row}
    assert thread_tidy.eligible(ledger, proof, "lead")
    ledger["lead_rotations"]["duplicate"] = dict(row, id="duplicate")
    assert not thread_tidy.eligible(ledger, proof, "lead")


@pytest.mark.parametrize("change", [dict(status="prepared"), dict(authorized_by=""), dict(new="t3:other"),
                                    dict(project="other"), dict(environment_id="other"), dict(project_id="other")])
def test_managed_rotation_requires_verified_transfer(retirement, change):
    ledger, proof = retirement
    manager = ledger["conductors"].pop("app")
    manager.update(project_binding="repo", reports_to="t3:ea")
    ledger["coordinators"] = {"t3:lead": manager}
    ledger["settled"]["t3:old"].update(project_binding="repo", reports_to="t3:ea", coordinator_successor="t3:lead")
    assert not thread_tidy.eligible(ledger, proof, "lead")
    row = dict(id="r", old="t3:old", new="t3:lead", project="repo", authorized_by="message", status="transferred")
    ledger["coordinator_rotations"] = {"r": row}
    assert thread_tidy.eligible(ledger, proof, "lead")
    row.update(change)
    assert not thread_tidy.eligible(ledger, proof, "lead")


def test_managed_launch_can_replace_a_retired_orchestrator(retirement):
    ledger, proof = retirement
    manager = ledger["conductors"].pop("app")
    manager.update(project_binding="repo", reports_to="t3:ea", predecessor="t3:ea")
    ledger["coordinators"] = {"t3:lead": manager}
    ledger["settled"]["t3:old"].update(project_binding="repo", reports_to="t3:ea", coordinator_successor="t3:lead")
    row = dict(id="l", new="t3:lead", project="repo", authorized_by="message", status="registered",
               environment_id="remote", project_id="app")
    ledger["orchestrator_launches"] = {"l": row}
    assert thread_tidy.eligible(ledger, proof, "lead")
    row["replaces"] = "t3:other"
    assert not thread_tidy.eligible(ledger, proof, "lead")


def test_missing_rotation_pointer_cannot_hide_pending_transfer(retirement):
    ledger, proof = retirement
    ledger["settled"]["t3:old"].update(scope="app")
    ledger["lead_rotations"] = {"r": dict(id="r", old="t3:old", new="t3:lead", scope="app", wake_task=None)}
    assert not thread_tidy.eligible(ledger, proof, "lead")
