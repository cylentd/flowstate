"""Coordinator checkpoint, authority transfer and recovery through flowstate.py."""
import json
import subprocess
from contextlib import contextmanager

import pytest
from _fresh_helpers import run, sandbox_env
from test_ledger_commands import ledger_cli  # noqa: F401
from test_live_lead_delivery import SCRIPT, checkout, other_checkout  # noqa: F401

SUMMARY = "Resume after checking pending deliveries."
STALE = "2000-01-01T00:00:00Z"


@pytest.fixture
def rotation_cli(tmp_path, checkout):
    store = tmp_path / "owned-ledger"

    def call(*args, thread=None, cwd=checkout):
        env = sandbox_env(tmp_path)
        env["FLOWSTATE_DIR"] = str(store)
        if thread:
            env["T3CODE_THREAD_ID"] = thread
        return run([SCRIPT, *args], env, cwd)

    return call, store / "ledger.json"


def stdout(result):
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def reply(result):
    return json.loads(stdout(result))


def saved(path):
    return json.loads(path.read_text(encoding="utf-8"))


def prepare(call, thread="old"):
    return reply(call("rotate-coordinator", "prepare", "--summary", SUMMARY, thread=thread))


def transfer(call, checkpoint, target="new", thread="old"):
    return call("rotate-coordinator", "transfer", checkpoint["id"], "--to", f"t3:{target}", thread=thread)


@pytest.fixture
def registered(rotation_cli):
    call, path = rotation_cli
    stdout(call("coordinator", "--session", "Coordinator t3:old"))
    stdout(call("coordinator", "--session", "Coordinator t3:other"))
    return call, path


@pytest.fixture
def routed(registered):
    call, path = registered
    for key, coordinator in (("zulu", "old"), ("alpha", "old"), ("foreign", "other")):
        stdout(call("launch", "--by", f"t3:{coordinator}", "--to", f"t3:{key}", "--repo", key,
                    "--path", ".", "--note", "Review the change"))
    data = saved(path)
    data["conductors"]["alpha"]["coordinator"] = data["coordinator_bindings"].pop("alpha")
    data["items"] = [
        dict(id=1, repo="alpha", state="needs-david", title="Choose", question="Which review lane?"),
        dict(id=2, repo="foreign", state="needs-david", title="Choose", question="Which other release?"),
        dict(id=3, repo="zulu", state="needs-david", title="Choose", question="Which old release?", answer="A"),
    ]
    path.write_text(json.dumps(data), encoding="utf-8")
    return call, path


@pytest.fixture
def prepared(registered):
    call, path = registered
    result = call("rotate-coordinator", "prepare", "--summary", SUMMARY, thread="old")
    return call, path, result


def test_AC_1279_1_prepare_reuses_launch_identity_and_snapshots_bound_asks(routed):
    call, _ = routed
    first, retry = prepare(call), prepare(call)
    assert first["id"] and retry["id"] == first["id"]
    assert first["launch_request_id"] and retry["launch_request_id"] == first["launch_request_id"]
    assert first["summary"] == SUMMARY
    assert first["bound_keys"] == ["alpha", "zulu"]
    asks = json.dumps(first["open_asks"])
    assert "Which review lane?" in asks
    assert "Which other release?" not in asks and "Which old release?" not in asks


@pytest.mark.parametrize(("key", "coordinator"), [("alpha", "new"), ("zulu", "new"), ("foreign", "other")])
def test_AC_1279_1_transfer_updates_only_owned_routes_and_preserves_lead_chain(routed, key, coordinator):
    call, path = routed
    before = saved(path)
    checkpoint = prepare(call)
    reply(transfer(call, checkpoint))
    assert stdout(call("coordinator-for", "--repo", key)) == f"coordinator: t3:{coordinator}"
    assert stdout(call("chain", f"t3:{key}")) == f"t3:{'other' if key == 'foreign' else 'old'}"
    after = saved(path)
    assert after["coordinators"]["t3:other"] == before["coordinators"]["t3:other"]
    assert after["items"] == before["items"]


@pytest.mark.parametrize("bound", [False, True])
def test_transfer_warns_only_for_missing_successor_wake(routed, tmp_path, bound):
    call, path = routed
    config = tmp_path / ".flowstate" / "config.json"
    config.parent.mkdir(exist_ok=True)
    config.write_text(json.dumps({"looks_url": "https://example.test/looks/"}), encoding="utf-8")
    if bound:
        wake = path.parent / "wake"
        wake.mkdir(exist_ok=True)
        for suffix, value in (("thread", "new"), ("url", "https://relay.t3.codes/x"), ("task", "task-1")):
            (wake / f"orchestrator-new.{suffix}").write_text(value, encoding="utf-8")
    result = transfer(call, prepare(call))
    assert saved(path)["coordinators"]["t3:new"]["predecessor"] == "t3:old"
    assert stdout(call("coordinator-for", "--repo", "alpha")) == "coordinator: t3:new"
    assert reply(result)["new"] == "t3:new"
    assert ("rebind wake key orchestrator-new" in result.stderr) is not bound


def test_AC_1279_1_transfer_respects_a_binding_changed_since_prepare(routed):
    call, _ = routed
    checkpoint = prepare(call)
    stdout(call("coordinator", "--session", "Coordinator t3:other", "--repo", "zulu", thread="other"))
    reply(transfer(call, checkpoint))
    assert stdout(call("coordinator-for", "--repo", "zulu")) == "coordinator: t3:other"


def test_AC_1279_1_transfer_includes_key_acquired_after_prepare(routed):
    call, _ = routed
    checkpoint = prepare(call)
    stdout(call("coordinator", "--session", "Coordinator t3:old", "--repo", "foreign", thread="old"))
    reply(transfer(call, checkpoint))
    assert stdout(call("coordinator-for", "--repo", "foreign")) == "coordinator: t3:new"
    assert stdout(call("chain", "t3:foreign")) == "t3:other"


def test_AC_1279_1_transfer_same_target_replays_without_writing(prepared):
    call, path, plan = prepared
    checkpoint = reply(plan)
    first = reply(transfer(call, checkpoint))
    before = path.read_bytes()
    assert reply(transfer(call, checkpoint)) == first
    assert path.read_bytes() == before
    assert stdout(call("chain", "t3:new")) == "t3:old"


@pytest.mark.parametrize(("caller", "target", "already_moved"), [
    ("other", "new", False),
    ("old", "other", False),
    ("old", "alternate", True),
])
def test_AC_1279_1_refused_transfer_preserves_ledger(prepared, caller, target, already_moved):
    call, path, plan = prepared
    checkpoint = reply(plan)
    if already_moved:
        reply(transfer(call, checkpoint))
    before = path.read_bytes()
    refused = transfer(call, checkpoint, target, caller)
    assert refused.returncode != 0 and refused.stderr
    assert path.read_bytes() == before


@pytest.fixture
def isolated_main(ledger_cli, checkout, monkeypatch):
    def invoke(path, thread, args):
        monkeypatch.chdir(checkout)
        monkeypatch.setenv("FLOWSTATE_DIR", str(path.parent))
        monkeypatch.setenv("T3CODE_THREAD_ID", thread)
        return ledger_cli.main(args)

    return invoke


@pytest.fixture
def failed_ledger_replace(ledger_cli, monkeypatch):
    def fail_replace(_staging, _ledger):
        raise OSError("injected store replace failure")

    monkeypatch.setattr(ledger_cli.ledger_io.os, "replace", fail_replace)


def test_AC_1279_1_failed_transfer_write_leaves_all_routes_intact(
    routed, isolated_main, failed_ledger_replace, capsys,
):
    call, path = routed
    checkpoint = prepare(call)
    before = path.read_bytes()
    args = ["rotate-coordinator", "transfer", checkpoint["id"], "--to", "t3:new"]
    assert isolated_main(path, "old", args) == 1
    assert "injected store replace failure" in capsys.readouterr().err
    assert path.read_bytes() == before


@pytest.fixture
def expires_at_lock(ledger_cli, monkeypatch):
    original_lock = ledger_cli.locked

    @contextmanager
    def lock():
        with original_lock():
            data = ledger_cli.load()
            data["coordinators"]["t3:old"]["seen"] = STALE
            ledger_cli.save(data)
            yield

    monkeypatch.setattr(ledger_cli, "locked", lock)
    return ledger_cli


def test_AC_1279_1_transfer_checks_predecessor_liveness_after_lock_entry(
    prepared, expires_at_lock, checkout, monkeypatch, capsys,
):
    _, path, plan = prepared
    checkpoint = reply(plan)
    expected = saved(path)
    expected["coordinators"]["t3:old"]["seen"] = STALE
    monkeypatch.chdir(checkout)
    monkeypatch.setenv("FLOWSTATE_DIR", str(path.parent))
    monkeypatch.setenv("T3CODE_THREAD_ID", "old")
    args = ["rotate-coordinator", "transfer", checkpoint["id"], "--to", "t3:new"]
    assert expires_at_lock.main(args) != 0
    assert "stale" in capsys.readouterr().err.lower()
    assert saved(path) == expected


def ticket_open(call, actor, key):
    return call("ticket", "open", "--repo", key, "--title", "Review", "--root", f"t3:{actor}", thread=actor)


def test_AC_1279_1_existing_ticket_authority_survives_and_predecessor_cannot_open_more(routed):
    call, path = routed
    ticket = stdout(ticket_open(call, "old", "alpha"))
    stdout(call("ticket", "wake", ticket, "--session", "t3:alpha", thread="alpha"))
    reply(transfer(call, prepare(call)))
    authority = call("ticket", "authority", ticket, "--session", "t3:alpha", thread="alpha")
    assert stdout(authority).startswith("authority ok root=")
    before = path.read_bytes()
    refused = ticket_open(call, "old", "alpha")
    assert refused.returncode != 0 and "t3:old" in refused.stderr
    assert path.read_bytes() == before
    stdout(ticket_open(call, "new", "alpha"))


def test_AC_1279_1_retired_coordinator_cannot_launch_a_lead(prepared):
    call, path, plan = prepared
    reply(transfer(call, reply(plan)))
    before = path.read_bytes()
    refused = call("launch", "--by", "t3:old", "--to", "t3:candidate", "--repo", "unused",
                   "--path", ".", "--note", "Review the change", thread="old")
    assert refused.returncode != 0 and "t3:old" in refused.stderr
    assert path.read_bytes() == before


def test_AC_1279_2_claim_from_a_linked_worktree_ignores_another_projects_checkpoint(
    registered, checkout, other_checkout, tmp_path,
):
    call, _ = registered
    tree = tmp_path / "linked"
    subprocess.run(["git", "worktree", "add", "--detach", str(tree)], cwd=checkout, check=True,
                   env=sandbox_env(tmp_path), capture_output=True)
    own = prepare(call)
    foreign = reply(call("rotate-coordinator", "prepare", "--summary", "Other project",
                         thread="other", cwd=other_checkout))
    claimed = reply(call("rotate-coordinator", "claim", thread="new", cwd=tree))
    assert claimed["id"] == own["id"] and claimed["id"] != foreign["id"]
    assert stdout(call("chain", "t3:new")) == "t3:old"
    assert reply(call("rotate-coordinator", "claim", thread="foreign-new", cwd=other_checkout))["id"] == foreign["id"]


def test_AC_1279_2_claim_recovers_checkpoint_contents_and_bindings(routed):
    call, path = routed
    data = saved(path)
    data["landing_window"] = {"holder": "alpha", "queue": ["zulu"]}
    path.write_text(json.dumps(data), encoding="utf-8")
    prepare(call)
    claimed = reply(call("rotate-coordinator", "claim", thread="new"))
    assert claimed["summary"] == SUMMARY
    assert claimed["bound_keys"] == ["alpha", "zulu"]
    assert "Which review lane?" in json.dumps(claimed["open_asks"])
    assert "window" not in claimed
    assert stdout(call("coordinator-for", "--repo", "alpha")) == "coordinator: t3:new"
    assert stdout(call("coordinator-for", "--repo", "zulu")) == "coordinator: t3:new"


def test_AC_1279_2_missing_and_ambiguous_checkpoints_have_distinct_outcomes(registered):
    call, path = registered
    before = path.read_bytes()
    missing = call("rotate-coordinator", "claim", thread="new")
    assert path.read_bytes() == before
    prepare(call)
    prepare(call, "other")
    before = path.read_bytes()
    ambiguous = call("rotate-coordinator", "claim", thread="new")
    assert ambiguous.returncode != 0 and "ambig" in ambiguous.stderr.lower()
    assert "checkpoint" in (missing.stdout + missing.stderr).lower()
    assert "ambig" not in (missing.stdout + missing.stderr).lower()
    assert path.read_bytes() == before


@pytest.mark.parametrize("claimant", ["alpha", "thread:delegated-task:review", "stale-checkpoint"])
def test_AC_1279_2_claim_refuses_existing_lead_worker_or_stale_predecessor(routed, claimant):
    call, path = routed
    prepare(call)
    if claimant == "stale-checkpoint":
        data = saved(path)
        data["coordinators"]["t3:old"]["seen"] = STALE
        path.write_text(json.dumps(data), encoding="utf-8")
    before = path.read_bytes()
    refused = call("rotate-coordinator", "claim", thread=claimant)
    assert refused.returncode != 0
    assert path.read_bytes() == before


def test_AC_1279_2_successor_resumes_and_renews_its_original_chain(prepared):
    call, path, plan = prepared
    checkpoint = reply(plan)
    reply(transfer(call, checkpoint))
    assert reply(call("rotate-coordinator", "resume", checkpoint["id"], thread="new"))["id"] == checkpoint["id"]
    stdout(call("coordinator", "--session", "Renewed t3:new", thread="new"))
    assert stdout(call("chain", "t3:new")) == "t3:old"
    before = path.read_bytes()
    retired = call("coordinator", "--session", "Retired t3:old", thread="old")
    assert retired.returncode != 0 and "t3:old" in retired.stderr
    assert path.read_bytes() == before


def test_rotate_coordinator_includes_anti_stall_handoff_rules(prepared):
    call, _, plan = prepared
    checkpoint = reply(plan)
    for stage in (checkpoint, reply(transfer(call, checkpoint)),
                  reply(call("rotate-coordinator", "resume", checkpoint["id"], thread="new"))):
        rules = "\n".join(stage.get("handoff_rules") or [])
        assert "auto-dispatch idle leads" in rules.lower()
        assert "flowstate.py ask" in rules
        assert "schedule_task" in rules and "quota reset + 2m" in rules


@pytest.mark.parametrize("action", ["claim", "transfer"])
def test_rotate_coordinator_backfills_handoff_rules_on_legacy_checkpoint(prepared, action):
    call, path, plan = prepared
    checkpoint = reply(plan)
    data = saved(path)
    data["coordinator_rotations"][checkpoint["id"]].pop("handoff_rules", None)
    path.write_text(json.dumps(data), encoding="utf-8")
    out = call("rotate-coordinator", "claim", thread="new") if action == "claim" else transfer(call, checkpoint)
    result = reply(out)
    rules = "\n".join(result.get("handoff_rules") or [])
    assert "auto-dispatch idle leads" in rules.lower() and "flowstate.py ask" in rules
    assert "schedule_task" in rules and "quota reset + 2m" in rules
    assert saved(path)["coordinator_rotations"][checkpoint["id"]].get("handoff_rules") == result["handoff_rules"]


def test_rotate_coordinator_includes_echo_intent_first_handoff_rule(prepared):
    call, _, plan = prepared
    checkpoint = reply(plan)
    for stage in (checkpoint, reply(transfer(call, checkpoint)),
                  reply(call("rotate-coordinator", "resume", checkpoint["id"], thread="new"))):
        rules = "\n".join(stage.get("handoff_rules") or []).lower()
        assert "echo intent first" in rules
        assert "confirm alignment" in rules and "goals.md" in rules
        assert "mechanical" in rules


def test_rotate_coordinator_claim_includes_echo_intent_first_handoff_rule(prepared):
    call, _, _ = prepared
    claimed = reply(call("rotate-coordinator", "claim", thread="new"))
    rules = "\n".join(claimed.get("handoff_rules") or []).lower()
    assert "echo intent first" in rules
    assert "confirm alignment" in rules and "mechanical" in rules


def test_coordinator_skill_documents_echo_intent_first_rule():
    from pathlib import Path
    skills_dir = Path(__file__).resolve().parents[2]
    skill_text = (skills_dir / "coordinator" / "SKILL.md").read_text(encoding="utf-8").lower()
    adapter_text = (skills_dir / "flowstate" / "adapters" / "t3-coordinator.md").read_text(encoding="utf-8").lower()
    assert "echo intent first" in skill_text
    assert "product, ux, or visual direction" in skill_text
    assert "confirm alignment" in skill_text and "goals.md" in skill_text
    assert "mechanical" in skill_text
    assert "echo intent first" in adapter_text
