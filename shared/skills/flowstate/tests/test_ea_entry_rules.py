"""EA host entry contract and the ledger checks behind successor registration."""
import json
from pathlib import Path
from shutil import copyfile
import subprocess
import sys

import pytest
from _ea_helpers import HOST, STALE, WORKER, mapped, portfolio  # noqa: F401
from _fresh_helpers import sandbox_env
from flowstate_core.constants import STANDING_ROTATION
from flowstate_core.write_guard import EXIT_REFUSED

SKILLS = Path(__file__).resolve().parents[2]
SUCCESSOR = "mcp:launch:successor"
EA_FILES = ("flowstate/SKILL.md", "ea/SKILL.md", "flowstate/adapters/t3-ea.md")


def successor(world, *, sender="t3:ea", message="owner-request", thread=SUCCESSOR):
    return world("ea", "--session", f"EA t3:{thread}", "--replace", "--from-ea", sender,
                 "--authorized-by", message, thread=thread)


def test_ordinary_entry_keeps_the_exact_direct_user_command(mapped):
    adapter = (SKILLS / "flowstate/adapters/t3-ea.md").read_text(encoding="utf-8")
    assert 'createdBy: "user"' in adapter and 'exact `/flowstate ea`' in adapter
    assert mapped.ok("ea", "--session", "EA t3:ea", thread="ea") == "ea t3:ea"


@pytest.mark.parametrize(("message", "rule"), [
    ("original-request", "explicitly requests a new EA thread"),
    ("successor-takeover", "explicitly takes over in the successor itself"),
])
def test_successor_records_the_verified_owner_request_and_live_ea(mapped, message, rule):
    result = successor(mapped, message=message)
    assert result.code == 0, result.err
    provenance = mapped.data()["executives"][f"t3:{SUCCESSOR}"]["root_provenance"]
    assert (provenance["from"], provenance["message"]) == ("t3:ea", message)
    assert rule in (SKILLS / "flowstate/adapters/t3-ea.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("sender", ["t3:orch", "t3:replacement", "t3:ea"])
def test_non_live_ea_launchers_are_refused(mapped, sender):
    mapped.ok("ea", "--session", "EA t3:replacement", "--replace", thread="replacement")
    if sender == "t3:replacement":
        mapped.edit(lambda data: data["executives"][sender].update(seen=STALE))
    before = mapped.path.read_bytes()
    assert "live mapped EA" in successor(mapped, sender=sender).err
    assert mapped.path.read_bytes() == before


def test_replaying_a_successor_request_is_refused(mapped):
    assert successor(mapped).code == 0
    before = mapped.path.read_bytes()
    result = successor(mapped, sender=f"t3:{SUCCESSOR}", thread="mcp:launch:another")
    assert "already used" in result.err
    assert mapped.path.read_bytes() == before


def test_agent_launch_cannot_use_the_ordinary_replacement_path(mapped):
    result = mapped("ea", "--session", f"EA t3:{SUCCESSOR}", "--replace", thread=SUCCESSOR)
    assert "verified successor" in result.err


@pytest.mark.parametrize("required", [
    "parentThreadId: null", "relationshipToParent: null", "delegatedFrom: null",
    'createdBy: "agent"', "senderThreadId", "non-guest", "forwarded", "quoted",
])
def test_adapter_requires_host_provenance_before_registration(required):
    assert required in (SKILLS / "flowstate/adapters/t3-ea.md").read_text(encoding="utf-8")


def test_successor_entry_is_exclusive_to_ea():
    flowstate = (SKILLS / "flowstate/SKILL.md").read_text(encoding="utf-8")
    ea = (SKILLS / "ea/SKILL.md").read_text(encoding="utf-8")
    orchestrator = (SKILLS / "flowstate/adapters/t3-coordinator.md").read_text(encoding="utf-8")
    lead = (SKILLS / "flowstate/adapters/t3-start.md").read_text(encoding="utf-8")
    assert "verified EA successor" in flowstate and "verified EA successor" in ea
    assert 'createdBy` is `"user"' in orchestrator and "no-checkpoint" in orchestrator
    assert 'createdBy: "user"' in lead and "parentThreadId: null" in lead


@pytest.fixture(scope="module")
def isolated_ea_install(tmp_path_factory):
    temp = tmp_path_factory.mktemp("ea-install")
    home, checkout = temp / "home", temp / "flowstate"
    home.mkdir()
    env = sandbox_env(home)
    subprocess.run(["git", "clone", "--quiet", "--local", "--no-hardlinks", str(SKILLS.parents[1]), str(checkout)],
                   env=env, check=True)
    for entry in EA_FILES:
        copyfile(SKILLS / entry, checkout / "shared/skills" / entry)
    result = subprocess.run([sys.executable, str(checkout / "install.py"), "--user-home", str(home),
                             "--repo", str(checkout)], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    return home / ".agents/skills"


@pytest.mark.parametrize("entry", EA_FILES)
def test_isolated_install_exposes_the_current_ea_entry_rules(isolated_ea_install, entry):
    installed = isolated_ea_install / entry
    assert installed.read_bytes() == (SKILLS / entry).read_bytes()


def test_live_ea_prepares_one_successor_launch_and_reuses_same_request(mapped):
    first = json.loads(mapped.ok("launch-ea", "prepare", "--authorized-by", "owner-msg", thread="ea"))
    before = mapped.path.read_bytes()
    again = json.loads(mapped.ok("launch-ea", "prepare", "--authorized-by", "owner-msg", thread="ea"))
    assert again == first and mapped.path.read_bytes() == before
    assert (first["status"], first["predecessor"], first["authorized_by"]) == ("prepared", "t3:ea", "owner-msg")
    assert (first["environment_id"], first["project_id"]) == HOST["app"]
    assert first["launch_request_id"].startswith("ea-launch-")


@pytest.mark.parametrize(("thread", "state", "message", "code"), [
    ("ea", "live", "   ", 2), ("orch", "live", "m1", 7), ("lead", "live", "m1", 7),
    ("nobody", "live", "m1", 7), (None, "live", "m1", 7), (WORKER, "live", "m1", EXIT_REFUSED),
    ("ea", "stale", "m1", 7), ("ea", "retired", "m1", 7),
])
def test_launch_ea_prepare_denies_blank_message_or_invalid_caller(mapped, thread, state, message, code):
    if state == "stale":
        mapped.edit(lambda data: data["executives"]["t3:ea"].update(seen=STALE))
    elif state == "retired":
        mapped.ok("ea", "--session", "EA t3:ea2", "--replace", thread="ea2")
    before = mapped.path.read_bytes()
    done = mapped("launch-ea", "prepare", "--authorized-by", message, thread=thread)
    assert (done.code, mapped.path.read_bytes() == before) == (code, True)


def test_launch_ea_prepare_denies_same_message_for_second_project(mapped):
    mapped.ok("launch-ea", "prepare", "--authorized-by", "owner-msg", thread="ea")
    before = mapped.path.read_bytes()
    done = mapped("launch-ea", "prepare", "--path", mapped.roots["other"], "--authorized-by", "owner-msg", thread="ea")
    assert (done.code, mapped.path.read_bytes() == before) == (2, True)
    assert "already prepared" in done.err


@pytest.fixture
def gate(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(SKILLS.parent / "hooks"))
    monkeypatch.setenv("AGENT_HOOK_WARN_LOG", str(tmp_path / "warns.jsonl"))
    import t3_tool_gate
    return t3_tool_gate


def launch_call(row):
    return {"tool_name": "mcp__t3-code__t3_thread_launch", "tool_input": {
        "clientRequestId": row["launch_request_id"], "environmentId": row["environment_id"],
        "projectId": row["project_id"]}}


def test_new_owner_message_supersedes_unregistered_prepared_row(mapped, gate):
    first = json.loads(mapped.ok("launch-ea", "prepare", "--authorized-by", "owner-msg", thread="ea"))
    second = json.loads(mapped.ok("launch-ea", "prepare", "--authorized-by", "owner-msg-2", thread="ea"))
    assert mapped.data()["ea_launches"][first["id"]]["status"] == "superseded"
    assert (second["status"], second["authorized_by"]) == ("prepared", "owner-msg-2")
    assert json.loads(mapped.ok("launch-ea", "prepare", "--authorized-by", "owner-msg-2", thread="ea")) == second
    assert gate.decide(launch_call(first), "ea", mapped.data, lambda: "")[0] == "deny"
    assert gate.decide(launch_call(second), "ea", mapped.data, lambda: "") == ("allow", "")


@pytest.fixture
def repo_stores(tmp_path, monkeypatch, capsys):
    from _ea_helpers import Portfolio, host_ids

    world = Portfolio(tmp_path, monkeypatch, capsys)
    monkeypatch.delenv("FLOWSTATE_DIR", raising=False)
    config = tmp_path / ".flowstate/config.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps({"store": "repo"}), encoding="utf-8")
    for name, root in world.roots.items():
        monkeypatch.chdir(root)
        world.ok("ea", "--session", "EA t3:ea", thread="ea")
        world.ok("portfolio-add", "--path", root, *host_ids(name), thread="ea")
    monkeypatch.chdir(world.roots["app"])
    return world


def _store_data(root):
    return json.loads((root / ".flowstate/ledger.json").read_text(encoding="utf-8"))


def test_ea_keeps_one_prepared_successor_across_repo_stores_and_hook_reads_them(repo_stores, gate, monkeypatch):
    first = json.loads(repo_stores.ok("launch-ea", "prepare", "--authorized-by", "owner-msg", thread="ea"))
    monkeypatch.chdir(repo_stores.roots["other"])
    same = repo_stores("launch-ea", "prepare", "--authorized-by", "owner-msg", thread="ea")
    assert same.code == 2 and "already prepared" in same.err
    assert gate.decide(launch_call(first), "ea", lambda: _store_data(repo_stores.roots["other"]), lambda: "") == ("allow", "")
    second = json.loads(repo_stores.ok("launch-ea", "prepare", "--authorized-by", "owner-msg-2", thread="ea"))
    assert _store_data(repo_stores.roots["app"])["ea_launches"][first["id"]]["status"] == "superseded"
    monkeypatch.chdir(repo_stores.roots["app"])
    assert gate.decide(launch_call(first), "ea", lambda: _store_data(repo_stores.roots["app"]), lambda: "")[0] == "deny"
    assert gate.decide(launch_call(second), "ea", lambda: _store_data(repo_stores.roots["app"]), lambda: "") == ("allow", "")


def test_a_standing_successor_enters_every_repo_store_the_predecessor_led(repo_stores, monkeypatch):
    repo_stores.ok("launch-ea", "prepare", "--authorized-by", STANDING_ROTATION, thread="ea")
    assert successor(repo_stores, message=STANDING_ROTATION).code == 0
    monkeypatch.chdir(repo_stores.roots["other"])  # No launch row here: it lives in the preparing store.
    done = successor(repo_stores, message=STANDING_ROTATION)
    assert done.code == 0, done.err


RIVAL = "mcp:launch:rival"


@pytest.mark.parametrize("message", ["owner-msg", STANDING_ROTATION])
@pytest.mark.parametrize(("first", "second"), [("app", "other"), ("other", "app")])
def test_the_first_successor_holds_the_prepared_launch_in_every_store(repo_stores, monkeypatch, first, second, message):
    repo_stores.ok("launch-ea", "prepare", "--authorized-by", message, thread="ea")
    monkeypatch.chdir(repo_stores.roots[first])
    assert successor(repo_stores, message=message).code == 0
    monkeypatch.chdir(repo_stores.roots[second])
    rival, holder = successor(repo_stores, message=message, thread=RIVAL), successor(repo_stores, message=message)
    assert (rival.code, holder.code) == (7, 0), rival.err + holder.err
    saved = _store_data(repo_stores.roots["app"])["ea_launches"].values()
    assert [(row["status"], row["new"]) for row in saved] == [("registered", f"t3:{SUCCESSOR}")]


def test_a_claimed_launch_refuses_a_rival_with_another_owner_message(repo_stores, monkeypatch):
    repo_stores.ok("launch-ea", "prepare", "--authorized-by", STANDING_ROTATION, thread="ea")
    monkeypatch.chdir(repo_stores.roots["other"])
    assert successor(repo_stores, message=STANDING_ROTATION).code == 0
    monkeypatch.chdir(repo_stores.roots["app"])
    rival = successor(repo_stores, message="takeover-msg", thread=RIVAL)
    assert (rival.code, "already holds" in rival.err) == (7, True), rival.err


@pytest.mark.parametrize("message", ["owner-msg-2", STANDING_ROTATION])
def test_a_claimed_launch_cannot_be_prepared_again(repo_stores, monkeypatch, message):
    repo_stores.ok("launch-ea", "prepare", "--authorized-by", STANDING_ROTATION, thread="ea")
    monkeypatch.chdir(repo_stores.roots["other"])
    assert successor(repo_stores, message=STANDING_ROTATION).code == 0
    monkeypatch.chdir(repo_stores.roots["app"])
    before = _store_data(repo_stores.roots["app"])
    done = repo_stores("launch-ea", "prepare", "--authorized-by", message, thread="ea")
    assert (done.code, _store_data(repo_stores.roots["app"])) == (2, before)


def test_unreadable_preparing_store_blocks_successor_entry(repo_stores, monkeypatch):
    repo_stores.ok("launch-ea", "prepare", "--authorized-by", "owner-msg", thread="ea")
    (repo_stores.roots["app"] / ".flowstate/ledger.json").write_text("{", encoding="utf-8")
    monkeypatch.chdir(repo_stores.roots["other"])
    before = _store_data(repo_stores.roots["other"])
    assert successor(repo_stores, message="owner-msg").code != 0
    assert _store_data(repo_stores.roots["other"]) == before


def test_unreadable_peer_store_blocks_successor_launch_and_preparation(repo_stores, gate):
    first = json.loads(repo_stores.ok("launch-ea", "prepare", "--authorized-by", "owner-msg", thread="ea"))
    (repo_stores.roots["other"] / ".flowstate/ledger.json").write_text("{", encoding="utf-8")
    app = lambda: _store_data(repo_stores.roots["app"])
    assert gate.decide(launch_call(first), "ea", app, lambda: "")[0] == "deny"
    assert repo_stores("launch-ea", "prepare", "--authorized-by", "owner-msg-2", thread="ea").code != 0
    assert list(app()["ea_launches"]) == [first["id"]]


def test_unreadable_current_ledger_blocks_successor_launch(repo_stores, gate):
    first = json.loads(repo_stores.ok("launch-ea", "prepare", "--authorized-by", "owner-msg", thread="ea"))
    ledger = repo_stores.roots["app"] / ".flowstate/ledger.json"
    ledger.write_text("{", encoding="utf-8")
    assert gate.decide(launch_call(first), "ea", lambda: _store_data(repo_stores.roots["app"]), lambda: "")[0] == "deny"


def test_mismatched_peer_store_blocks_successor_launch_and_preparation(repo_stores, gate, tmp_path):
    first = json.loads(repo_stores.ok("launch-ea", "prepare", "--authorized-by", "owner-msg", thread="ea"))
    path = tmp_path / ".flowstate/portfolio.json"
    projects = json.loads(path.read_text(encoding="utf-8"))["projects"]
    projects[-1]["store"] = "shared"
    path.write_text(json.dumps({"projects": projects}), encoding="utf-8")
    app = lambda: _store_data(repo_stores.roots["app"])
    assert gate.decide(launch_call(first), "ea", app, lambda: "")[0] == "deny"
    assert repo_stores("launch-ea", "prepare", "--authorized-by", "owner-msg-2", thread="ea").code != 0
    assert list(app()["ea_launches"]) == [first["id"]]


def test_prepared_successor_registers_and_blocks_second_successor(mapped):
    row = json.loads(mapped.ok("launch-ea", "prepare", "--authorized-by", "owner-msg", thread="ea"))
    assert successor(mapped, message="owner-msg").code == 0
    saved = mapped.data()["ea_launches"][row["id"]]
    assert (saved["status"], saved["new"]) == ("registered", f"t3:{SUCCESSOR}")
    mapped.refused("launch-ea", "prepare", "--authorized-by", "owner-msg-2", thread="ea")
    again = mapped("launch-ea", "prepare", "--authorized-by", "owner-msg", thread=SUCCESSOR)
    assert again.code in (2, 7) and "already" in again.err
    assert "already used" in successor(mapped, sender=f"t3:{SUCCESSOR}", message="owner-msg",
                                       thread="mcp:launch:second").err


@pytest.mark.parametrize("required", ["launch-ea prepare", "launch_request_id", "t3_thread_launch",
                                      "omit message and attachments"])
def test_t3_ea_adapter_documents_predecessor_successor_launch(required):
    assert required in (SKILLS / "flowstate/adapters/t3-ea.md").read_text(encoding="utf-8")


def test_prepared_launch_row_passes_t3_tool_gate_until_successor_registers(mapped, gate):
    row = json.loads(mapped.ok("launch-ea", "prepare", "--authorized-by", "owner-msg", thread="ea"))
    payload = launch_call(row)
    assert gate.decide(payload, "ea", mapped.data, lambda: "") == ("allow", "")
    assert successor(mapped, message="owner-msg").code == 0
    assert gate.decide(payload, "ea", mapped.data, lambda: "")[0] == "deny"
    assert gate.decide(payload, SUCCESSOR, mapped.data, lambda: "")[0] == "deny"
