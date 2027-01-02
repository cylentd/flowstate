"""The EA's portfolio, the Orchestrators it starts, the events it receives, and rotation checkpoints."""
import json

import pytest
from _ea_helpers import OTHER_SHA, STALE, WORDS, portfolio  # noqa: F401
from _ea_helpers import HOST, host_ids, launched, mapped, prepare, release_ready, vacant  # noqa: F401

STEER = ("--decision", "priority")
BELOW, AT_PLAN, AT_RUNS = (199, False), (1, True), (200, False)  # (host runs, plan running low)


# ---- portfolio.json ------------------------------------------------------------------------------

def test_the_portfolio_names_each_project_once_with_its_ledger_and_orchestrator(mapped):
    mapped.ok("portfolio-add", "--path", mapped.roots["app"], *host_ids("app"), "--name", "App", thread="ea")
    rows = {row["name"]: row for row in json.loads(mapped.ok("portfolio"))}
    assert {name: row["orchestrator"] for name, row in rows.items()} == {"App": "t3:orch", "other": "t3:rogue"}
    assert {row["ledger"] for row in rows.values()} == {str(mapped.store)}


@pytest.mark.parametrize("thread", ["orch", "lead", "nobody"])
def test_only_the_user_or_the_ea_changes_the_portfolio(mapped, thread):
    mapped.refused("portfolio-add", "--path", mapped.roots["app"], *host_ids("app"), thread=thread)


def test_a_malformed_portfolio_is_refused_by_field(mapped, tmp_path):
    (tmp_path / ".flowstate" / "portfolio.json").write_text('{"projects": [{"name": "app"}]}', encoding="utf-8")
    done = mapped("portfolio")
    assert (done.code, "root, environmentId, projectId, store" in done.err) == (2, True)


@pytest.fixture
def repo_local(mapped, monkeypatch, tmp_path):
    """Each project keeps its own ledger; the same EA is registered in both."""
    monkeypatch.delenv("FLOWSTATE_DIR")
    (tmp_path / ".flowstate" / "config.json").write_text('{"store": "repo"}', encoding="utf-8")
    for name, root in mapped.roots.items():
        monkeypatch.chdir(root)
        mapped.ok("ea", "--session", "EA t3:ea", thread="ea")
        mapped.ok("portfolio-add", "--path", root, *host_ids(name), thread="ea")
    return mapped


def test_repo_local_stores_stay_apart(repo_local, monkeypatch):
    app, other = repo_local.roots["app"], repo_local.roots["other"]
    wrong = repo_local(*prepare(repo_local), thread="ea")  # The working folder is `other`.
    assert (wrong.code, "run this from" in wrong.err) == (2, True)
    monkeypatch.chdir(app)
    repo_local.ok(*prepare(repo_local), thread="ea")
    ledgers = [json.loads((root / ".flowstate" / "ledger.json").read_text(encoding="utf-8")) for root in (app, other)]
    assert ["orchestrator_launches" in ledger for ledger in ledgers] == [True, False]


def test_a_store_the_config_does_not_write_is_refused(vacant, monkeypatch, tmp_path):
    monkeypatch.delenv("FLOWSTATE_DIR")
    (tmp_path / ".flowstate" / "config.json").write_text('{"store": "repo"}', encoding="utf-8")
    vacant.ok("ea", "--session", "EA t3:ea", thread="ea")
    done = vacant(*prepare(vacant), thread="ea")
    assert (done.code, "mapped to a shared store" in done.err) == (2, True)


def test_the_owner_vision_starts_from_the_template_and_is_never_overwritten(mapped, tmp_path):
    assert mapped("owner-vision").code == 2
    assert "Always ask me" in mapped.ok("owner-vision", "--init")
    (tmp_path / ".flowstate" / "owner-vision.md").write_text("App first", encoding="utf-8")
    assert mapped.ok("owner-vision", "--init") == "App first"


# ---- launch-orchestrator -------------------------------------------------------------------------

def test_a_launch_uses_the_portfolio_ids_and_one_request_however_often_it_is_prepared(vacant, monkeypatch):
    monkeypatch.chdir(vacant.roots["other"])
    first, again = (json.loads(vacant.ok(*prepare(vacant, message=m), thread="ea")) for m in ("msg-9", "msg-10"))
    assert again == first
    assert (first["environment_id"], first["project_id"], first["root"]) == (*HOST["app"], str(vacant.roots["app"]))


def test_corrected_host_ids_replace_an_unused_launch(vacant):
    first = json.loads(vacant.ok(*prepare(vacant), thread="ea"))
    vacant.ok("portfolio-add", "--path", vacant.roots["app"], "--environment-id", "env-2", "--project-id", "p", thread="ea")
    again = json.loads(vacant.ok(*prepare(vacant), thread="ea"))
    assert (again["environment_id"], again["launch_request_id"] == first["launch_request_id"]) == ("env-2", False)


def test_a_prepared_launch_stops_once_the_user_starts_an_orchestrator(vacant):
    _, register = launched(vacant)
    vacant.ok("orchestrator", "--session", "App t3:own", "--path", vacant.roots["app"], thread="own")
    for command in (prepare(vacant), (*register, *host_ids("app"))):
        assert "t3:own is this project's live" in vacant(*command, thread="ea").err


def test_a_registered_launch_sits_under_the_ea_and_takes_over_the_project(vacant):
    row, register = launched(vacant)
    vacant.ok(*register, *host_ids("app"), thread="ea")
    before = vacant.path.read_bytes()
    vacant.ok(*register, *host_ids("app"), thread="ea")
    assert vacant.path.read_bytes() == before
    entry = vacant.data()["coordinators"]["t3:fresh"]
    assert (entry["reports_to"], entry["root_provenance"]["message"]) == ("t3:ea", "msg-9")
    assert vacant.ok("chain", "t3:fresh") == "t3:ea"
    assert vacant.ok("orchestrator-for", "--repo", "app") == "orchestrator: t3:fresh"


def test_ticket_grants_of_the_stale_orchestrator_survive_the_launch(vacant):
    _, register = launched(vacant)
    vacant.ok(*register, *host_ids("app"), thread="ea")
    assert vacant.ok("ticket", "authority", vacant.ticket, "--session", "t3:lead", thread="lead")


def test_a_thread_in_another_host_project_is_never_registered(vacant):
    _, register = launched(vacant)
    done = vacant(*register, *host_ids("other"), thread="ea")
    assert (done.code, "do not use that thread" in done.err) == (2, True)
    assert "t3:fresh" not in vacant.data()["coordinators"]


@pytest.mark.parametrize("thread", ["orch", "rogue", "lead", "nobody", None])
def test_only_a_live_ea_launches_orchestrators(vacant, thread):
    vacant.refused(*prepare(vacant), thread=thread)


def test_a_project_with_a_live_orchestrator_gets_no_second_one(mapped):
    done = mapped(*prepare(mapped), thread="ea")
    assert (done.code, "adopt --orchestrator t3:orch" in done.err) == (2, True)


def test_a_live_orchestrator_from_before_projects_also_blocks_a_launch(mapped):
    def forget(data):
        data["coordinators"]["t3:orch"].pop("project_binding")
        data["conductors"]["app"].pop("project_binding")
    mapped.edit(forget)
    assert "t3:orch is this project's live" in mapped(*prepare(mapped), thread="ea").err


def test_register_refuses_a_launch_after_the_host_project_changes(vacant):
    _, register = launched(vacant)
    vacant.ok("portfolio-add", "--path", vacant.roots["app"], *host_ids("other"), thread="ea")
    before = vacant.path.read_bytes()
    done = vacant(*register, *host_ids("app"), thread="ea")
    assert done.code == 2 and "portfolio changed" in done.err
    assert vacant.path.read_bytes() == before


def test_the_launched_thread_proves_its_own_registration(vacant):
    row, register = launched(vacant)
    assert vacant("launch-orchestrator", "receipt", thread="fresh").code == 2
    vacant.ok(*register, *host_ids("app"), thread="ea")
    assert json.loads(vacant.ok("launch-orchestrator", "receipt", thread="fresh"))["id"] == row["id"]
    assert vacant("launch-orchestrator", "receipt", thread="orch").code == 2


def test_adopting_an_orchestrator_keeps_its_root(mapped):
    mapped.ok("launch-orchestrator", "adopt", "--orchestrator", "t3:rogue", "--path", mapped.roots["other"], thread="ea")
    assert mapped.data()["coordinators"]["t3:rogue"]["reports_to"] == "t3:ea"
    assert mapped.ok("chain", "t3:rogue") == "t3:rogue"


# ---- events --------------------------------------------------------------------------------------

def report(event="rel-1", kind="terminal", text="App 2.1 is on staging"):
    return ("ea-report", "--event", event, "--kind", kind, "--text", text)


def test_shared_store_counts_unread_events_only_for_the_reporting_project(mapped):
    mapped.ok(*report(), thread="orch")
    counts = {row["name"]: row["unread_events"] for row in json.loads(mapped.ok("portfolio"))}
    assert counts == {"app": 1, "other": 0}


def test_an_event_is_sent_once_and_leaves_the_inbox_when_acknowledged(mapped):
    for text in ("App 2.1 is on staging", "Reworded"):
        mapped.ok(*report(text=text), thread="orch")
    assert mapped.sent.call_count == 1 and mapped.sent.call_args.args[0] == "ea"
    assert [row["text"] for row in json.loads(mapped.ok("ea-inbox", thread="ea"))["events"]] == ["App 2.1 is on staging"]
    mapped.ok("ea-ack", "rel-1", thread="ea")
    assert json.loads(mapped.ok("ea-inbox", thread="ea"))["events"] == []
    mapped.ok(*report(), thread="orch")
    assert mapped.sent.call_count == 1


def test_an_absent_ea_stops_neither_the_report_nor_the_leads_work(mapped):
    mapped.ok("add", "--repo", "app", "--title", "Ready work")
    mapped.edit(lambda data: data["executives"]["t3:ea"].update(seen=STALE))
    assert "waits in ea-inbox" in json.loads(mapped.ok(*report(), thread="orch"))["detail"]
    mapped.ok("set", "1", "--state", "running", thread="lead")
    mapped.sent.assert_not_called()
    mapped.ok("ea", "--session", "EA t3:ea", thread="ea")
    assert len(json.loads(mapped.ok("ea-inbox", thread="ea"))["events"]) == 1


def test_an_uncertain_send_is_not_repeated(mapped):
    mapped.sent.return_value = ("uncertain", "timed out")
    for _ in range(2):
        assert json.loads(mapped.ok(*report(), thread="orch"))["status"] == "uncertain"
    assert mapped.sent.call_count == 1


def test_routine_progress_has_no_event_kind(mapped):
    with pytest.raises(SystemExit):
        mapped(*report(kind="progress"), thread="orch")


def test_an_event_id_belongs_to_one_project(mapped):
    mapped.ok(*report(), thread="orch")
    mapped.ok("launch-orchestrator", "adopt", "--orchestrator", "t3:rogue", "--path", mapped.roots["other"], thread="ea")
    assert "another project" in mapped(*report(), thread="rogue").err


@pytest.mark.parametrize("thread", ["lead", "nobody", "ea"])
def test_only_an_orchestrator_reports_to_the_ea(mapped, thread):
    mapped.refused(*report(), thread=thread)


def test_sweeps_with_an_open_challenge_send_nothing(mapped):
    item = mapped.ask(*STEER)
    challenge = ("challenge", item, "--decision-id", "d1", "--conflict", "c", "--evidence", "e", "--alternative", "a",
                 "--override-cost", "o", "--evidence-ref", "bench.json")
    mapped.ok(*challenge, thread="orch")
    before = mapped.path.read_bytes()
    for _ in range(3):
        mapped("idle-check", thread="orch")
        mapped.ok(*challenge, thread="orch")
    assert mapped.path.read_bytes() == before
    mapped.sent.assert_not_called()


@pytest.mark.usefixtures("release_ready")
def test_the_inbox_separates_what_the_ea_may_answer_from_what_the_user_must(mapped):
    steer, gate = mapped.ask(*STEER), mapped.ask("--decision", "prod-release", "--candidate", OTHER_SHA)
    mapped.ask(*STEER, repo="other")  # Its Orchestrator does not report to this EA.
    box = json.loads(mapped.ok("ea-inbox", thread="ea"))
    assert ([row["id"] for row in box["ea_may_answer"]], [row["id"] for row in box["ask_the_user"]]) == (
        [int(steer)], [int(gate)])


def test_the_inbox_is_bounded(mapped):
    def flood(data):
        data["ea_events"] = {f"e{n}": {"id": f"e{n}", "status": "sent"} for n in range(25)}
    mapped.edit(flood)
    box = json.loads(mapped.ok("ea-inbox", thread="ea"))
    assert (len(box["events"]), box["more"]) == (20, {"events": 5})


def test_a_brief_repeats_a_decision_until_it_is_marked_delivered(mapped):
    first, second = mapped.ask(*STEER), mapped.ask(*STEER, "--question", "Which next?")  # two decisions
    mapped.ok("answer", first, "--text", "App first", "--via", "ea", thread="ea")
    told = json.loads(mapped.ok("ea-brief", thread="ea"))
    assert (told["through"], told["decided"]) == (1, [f"#{first} answered: App first"])
    mapped.ok("answer", second, "--text", "Then other", "--via", "ea", thread="ea")
    left = json.loads(mapped.ok("ea-brief", "--done", 1, thread="ea"))
    assert left["decided"] == [f"#{second} answered: Then other"]


# ---- rotation checkpoints ------------------------------------------------------------------------

def due(at, summary="Resume the release"):
    runs, plan_low = at
    command = ("rotate-orchestrator", "check", "--run-count", runs, "--summary", summary)
    return (*command, "--plan-low") if plan_low else command


def test_below_both_thresholds_nothing_is_written(mapped):
    before = mapped.path.read_bytes()
    assert json.loads(mapped.ok(*due(BELOW), thread="orch")) == {"status": "below-threshold"}
    assert mapped.path.read_bytes() == before


@pytest.mark.parametrize("at", [AT_PLAN, AT_RUNS])
def test_at_a_threshold_one_event_is_queued_and_the_orchestrator_keeps_its_role(mapped, at):
    first = json.loads(mapped.ok(*due(at), thread="orch"))
    later = json.loads(mapped.ok(*due(at, "Newer summary"), thread="orch"))
    assert (later["id"], later["summary"]) == (first["id"], "Newer summary")
    assert mapped.sent.call_count == 1
    mapped.ok("hold", "--repo", "app", "--tier", "operational", "--reason", "Quota", "--evidence", "429", thread="orch")


def test_a_checkpoint_without_an_ea_is_prepared_and_sends_nothing(mapped, monkeypatch):
    monkeypatch.chdir(mapped.roots["other"])
    assert json.loads(mapped.ok(*due(AT_RUNS), thread="rogue"))["status"] == "prepared"
    assert "ea_events" not in mapped.data()


def transfer(world, row, message="msg-9"):
    return ("rotate-orchestrator", "transfer", row["id"], "--to", "t3:orch2", "--path", world.roots["app"],
            "--authorized-by", message)


@pytest.mark.parametrize("command", [due(AT_PLAN), ("rotate-orchestrator", "prepare", "--summary", "Next")])
@pytest.mark.parametrize("binding", ["missing", "foreign"])
def test_a_managed_checkpoint_requires_the_callers_own_project(mapped, monkeypatch, command, binding):
    if binding == "missing":
        mapped.edit(lambda data: data["coordinators"]["t3:orch"].pop("project_binding"))
    else:
        monkeypatch.chdir(mapped.roots["other"])
    before = mapped.path.read_bytes()
    done = mapped(*command, thread="orch")
    assert (done.code, "project binding" in done.err) == (2, True)
    assert mapped.path.read_bytes() == before
    mapped.sent.assert_not_called()


@pytest.mark.parametrize("action", ["claim", "transfer"])
def test_a_managed_checkpoint_can_only_move_through_the_ea(mapped, action):
    row = json.loads(mapped.ok(*due(AT_PLAN), thread="orch"))
    before = mapped.path.read_bytes()
    if action == "claim":
        done = mapped("rotate-orchestrator", "claim", thread="orch2")
    else:
        done = mapped("rotate-orchestrator", "transfer", row["id"], "--to", "t3:orch2", thread="orch")
    assert (done.code, "Executive Assistant" in done.err) == (2, True)
    assert mapped.path.read_bytes() == before


def test_adoption_also_protects_a_preexisting_checkpoint(mapped, monkeypatch):
    monkeypatch.chdir(mapped.roots["other"])
    mapped.ok(*due(AT_RUNS), thread="rogue")
    mapped.ok("launch-orchestrator", "adopt", "--orchestrator", "t3:rogue", "--path", mapped.roots["other"], thread="ea")
    before = mapped.path.read_bytes()
    done = mapped("rotate-orchestrator", "claim", thread="stranger2")
    assert (done.code, "Executive Assistant" in done.err) == (2, True)
    assert mapped.path.read_bytes() == before


def test_ea_transfer_checks_the_portfolio_store(mapped, tmp_path):
    row = json.loads(mapped.ok(*due(AT_PLAN), thread="orch"))
    mapping = tmp_path / ".flowstate" / "portfolio.json"
    data = json.loads(mapping.read_text(encoding="utf-8"))
    next(entry for entry in data["projects"] if entry["name"] == "app")["store"] = "repo"
    mapping.write_text(json.dumps(data), encoding="utf-8")
    before = mapped.path.read_bytes()
    done = mapped(*transfer(mapped, row), *host_ids("app"), thread="ea")
    assert (done.code, "mapped to a repo store" in done.err) == (2, True)
    assert mapped.path.read_bytes() == before


def test_a_queued_rotation_cannot_replace_the_projects_new_live_orchestrator(mapped):
    row = json.loads(mapped.ok(*due(AT_PLAN), thread="orch"))
    mapped.edit(lambda data: data["coordinators"]["t3:orch"].update(seen=STALE))
    mapped.ok("orchestrator", "--session", "App t3:own", "--path", mapped.roots["app"], thread="own")
    before = mapped.path.read_bytes()
    done = mapped(*transfer(mapped, row), *host_ids("app"), thread="ea")
    assert (done.code, "t3:own is the live Orchestrator" in done.err) == (2, True)
    assert mapped.path.read_bytes() == before


def test_a_launched_rotation_successor_can_verify_its_receipt(mapped):
    row = json.loads(mapped.ok(*due(AT_PLAN), thread="orch"))
    moved = json.loads(mapped.ok(*transfer(mapped, row), *host_ids("app"), thread="ea"))
    receipt = json.loads(mapped.ok("launch-orchestrator", "receipt", thread="orch2"))
    assert receipt == moved
    assert (receipt["authorized_by"], receipt["environment_id"], receipt["project_id"]) == ("msg-9", *HOST["app"])
    assert json.loads(mapped.ok("rotate-orchestrator", "resume", row["id"], thread="orch2")) == moved
    assert mapped("rotate-orchestrator", "resume", row["id"], thread="orch").code == 2


def test_retrying_an_ea_transfer_returns_the_original_receipt_without_writing(mapped):
    row = json.loads(mapped.ok(*due(AT_PLAN), thread="orch"))
    command = (*transfer(mapped, row), *host_ids("app"))
    moved = mapped.ok(*command, thread="ea")
    before = mapped.path.read_bytes()
    assert mapped.ok(*command, thread="ea") == moved
    assert mapped.path.read_bytes() == before


def test_a_transfer_retry_checks_that_the_host_mapping_still_matches(mapped):
    row = json.loads(mapped.ok(*due(AT_PLAN), thread="orch"))
    command = (*transfer(mapped, row), *host_ids("app"))
    mapped.ok(*command, thread="ea")
    mapped.ok("portfolio-add", "--path", mapped.roots["app"], *host_ids("other"), thread="ea")
    before = mapped.path.read_bytes()
    done = mapped(*command, thread="ea")
    assert (done.code, "portfolio changed" in done.err) == (2, True)
    assert mapped.path.read_bytes() == before


def test_a_fresh_launch_retires_the_old_checkpoints_predecessor(mapped):
    row = json.loads(mapped.ok(*due(AT_PLAN), thread="orch"))
    mapped.edit(lambda data: data["coordinators"]["t3:orch"].update(seen=STALE))
    launch, register = launched(mapped)
    mapped.ok(*register, *host_ids("app"), thread="ea")
    before = mapped.path.read_bytes()
    done = mapped(*transfer(mapped, row, "msg-10"), *host_ids("app"), thread="ea")
    assert (done.code, "is not a current Orchestrator" in done.err) == (2, True)
    assert mapped.path.read_bytes() == before
    assert json.loads(mapped.ok("launch-orchestrator", "receipt", thread="fresh"))["id"] == launch["id"]


@pytest.mark.parametrize("action", ["claim", "transfer"])
def test_repo_local_legacy_rotation_still_works(repo_local, action):
    repo_local.ok("orchestrator", "--session", "Legacy t3:old", thread="old")
    row = json.loads(repo_local.ok(*due(AT_PLAN), thread="old"))
    command = ("claim",) if action == "claim" else ("transfer", row["id"], "--to", "t3:next")
    moved = json.loads(repo_local.ok("rotate-orchestrator", *command, thread="next" if action == "claim" else "old"))
    assert (moved["status"], moved["new"]) == ("transferred", "t3:next")
    assert repo_local.ok("chain", "t3:next") == "t3:old"


@pytest.mark.parametrize(("target", "reason"), [("t3:lead", "already registered"), ("t3:lead ", "already registered"),
                                               ("t3:orch t3:fresh", "exactly one"),
                                               ("t3:thread:delegated-task:w1", "worker thread")])
def test_rotation_rejects_nonfresh_multiple_and_worker_successors(mapped, target, reason):
    row = json.loads(mapped.ok(*due(AT_PLAN), thread="orch"))
    before = mapped.path.read_bytes()
    done = mapped("rotate-orchestrator", "transfer", row["id"], "--to", target, "--authorized-by", "msg-9",
                  *host_ids("app"), thread="ea")
    assert (done.code, reason in done.err) == (2, True)
    assert mapped.path.read_bytes() == before


def test_a_stale_ea_cannot_transfer_a_checkpoint(mapped):
    row = json.loads(mapped.ok(*due(AT_PLAN), thread="orch"))
    mapped.edit(lambda data: data["executives"]["t3:ea"].update(seen=STALE))
    done = mapped.refused(*transfer(mapped, row), *host_ids("app"), thread="ea")
    assert "stale registration" in done


def test_resume_rejects_an_older_managed_transfer_without_ea_authorization(mapped):
    row = json.loads(mapped.ok(*due(AT_PLAN), thread="orch"))
    mapped.ok(*transfer(mapped, row), *host_ids("app"), thread="ea")
    mapped.edit(lambda data: data["coordinator_rotations"][row["id"]].pop("authorized_by"))
    before = mapped.path.read_bytes()
    done = mapped("rotate-orchestrator", "resume", row["id"], thread="orch2")
    assert (done.code, "verified Executive Assistant launch" in done.err) == (2, True)
    assert mapped("launch-orchestrator", "receipt", thread="orch2").code == 2
    assert mapped.path.read_bytes() == before


def test_ea_rotation_keeps_the_inherited_authority_and_lead_route(vacant):
    _, register = launched(vacant)
    vacant.ok(*register, *host_ids("app"), thread="ea")
    vacant.edit(lambda data: data["conductors"]["app"].update(reports_to="t3:fresh", coordinator="t3:fresh"))
    before = vacant.data()
    row = json.loads(vacant.ok(*due(AT_PLAN), thread="fresh"))
    vacant.ok(*transfer(vacant, row, "msg-10"), *host_ids("app"), thread="ea")
    after = vacant.data()
    old, new = before["coordinators"]["t3:fresh"], after["coordinators"]["t3:orch2"]
    fields = ("reports_to", "project_binding", "root_provenance", "role")
    assert tuple(new[field] for field in fields) == ("t3:ea", old["project_binding"], old["root_provenance"], "orchestrator")
    assert after["conductors"]["app"] == dict(before["conductors"]["app"], reports_to="t3:orch2", coordinator="t3:orch2")
    assert after["coordinator_bindings"] == dict(before["coordinator_bindings"], app="t3:orch2")
    assert vacant.ok("chain", "t3:orch2") == "t3:ea"
    assert vacant.ok("ticket", "authority", vacant.ticket, "--session", "t3:lead", thread="lead") == "authority ok root=t3:orch"


def test_ea_rotation_keeps_structured_holds_and_pending_deliveries(mapped):
    row = json.loads(mapped.ok(*due(AT_PLAN), thread="orch"))
    item = mapped.ok("add", "--repo", "app", "--title", "Report")
    mapped.ok("hold", "--repo", "app", "--tier", "owner-constraint", "--reason", "Demo", "--evidence", "msg", thread="orch")
    mapped.ok("orchestrator-report", item, "--text", "Waiting", "--handoff", "h-1", "--next-action", "Review", thread="lead")
    before = mapped.data()
    moved = json.loads(mapped.ok(*transfer(mapped, row), *host_ids("app"), thread="ea"))
    assert (moved["holds"], moved["pending_deliveries"]) == (["h1"], [{"item": int(item), "handoff": "h-1"}])
    assert mapped.data()["holds"] == before["holds"]
    assert mapped.data()["items"] == before["items"]


@pytest.mark.parametrize(("message", "host"), [("", "app"), ("msg-9", "other")])
def test_the_ea_transfers_only_for_the_users_message_and_in_the_right_host_project(mapped, message, host):
    row = json.loads(mapped.ok(*due(AT_PLAN), thread="orch"))
    before = mapped.path.read_bytes()
    assert mapped(*transfer(mapped, row, message), *host_ids(host), thread="ea").code == 2
    assert mapped.path.read_bytes() == before


def test_the_ea_transfers_a_queued_checkpoint_with_what_changed_since(mapped, monkeypatch):
    row = json.loads(mapped.ok(*due(AT_PLAN), thread="orch"))
    item = mapped.ask(*STEER)
    mapped.ok("hold", "--repo", "app", "--tier", "owner-constraint", "--reason", "Demo", "--evidence", "msg", thread="orch")
    mapped.edit(lambda data: data["coordinators"]["t3:orch"].update(seen=STALE))
    monkeypatch.chdir(mapped.roots["other"])
    moved = json.loads(mapped.ok(*transfer(mapped, row), *host_ids("app"), thread="ea"))
    assert (moved["holds"], [ask["id"] for ask in moved["open_asks"]]) == (["h1"], [int(item)])
    assert mapped.ok("orchestrator-for", "--repo", "app") == "orchestrator: t3:orch2"


def test_the_ea_cannot_transfer_an_orchestrator_that_does_not_report_to_it(mapped, monkeypatch):
    monkeypatch.chdir(mapped.roots["other"])
    row = json.loads(mapped.ok(*due(AT_RUNS), thread="rogue"))
    done = mapped("rotate-orchestrator", "transfer", row["id"], "--to", "t3:new", thread="ea")
    assert (done.code, "does not belong to the caller" in done.err) == (2, True)
