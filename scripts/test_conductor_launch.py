"""Tests for conductor-ledger.py coordinator and launch: a Coordinator Owner started launches Leads."""
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).with_name("conductor-ledger.py")


def _run(tmp_path, *args):
    env = dict(os.environ, AGENT_CONDUCTOR_DIR=str(tmp_path), HOME=str(tmp_path), USERPROFILE=str(tmp_path))
    env.pop("T3CODE_THREAD_ID", None)  # Registrations use fixture sessions.
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True,
                          text=True, encoding="utf-8", env=env)


def _ok(tmp_path, *args):
    r = _run(tmp_path, *args)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _ledger(tmp_path):
    return json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))


def _coordinator(tmp_path, tid="c1"):
    _ok(tmp_path, "coordinator", "--session", f"Flowstate t3:{tid}")


def _launch(tmp_path, to, by="c1", repo="demo-app", *extra):
    return _run(tmp_path, "launch", "--by", f"t3:{by}", "--to", f"t3:{to}", "--repo", repo,
                "--note", "brief.md", "--path", "C:/x/demo-app", *extra)


def _hello(tmp_path, tid, scope="demo-app", *extra):
    _ok(tmp_path, "hello", "--repo", scope, "--session", f"t3:{tid}", *extra)


def test_coordinator_stores_a_marked_entry_under_its_t3_token(tmp_path):
    _coordinator(tmp_path)
    entry = _ledger(tmp_path)["coordinators"]["t3:c1"]
    assert entry["session"] == "Flowstate t3:c1"
    assert entry["root"] == "--david"[2:]
    assert entry["seen"].endswith("Z")


def test_coordinator_again_refreshes_seen_and_keeps_one_entry(tmp_path):
    _coordinator(tmp_path)
    data = _ledger(tmp_path)
    data["coordinators"]["t3:c1"]["seen"] = "2020-01-01T00:00:00Z"
    (tmp_path / "ledger.json").write_text(json.dumps(data), encoding="utf-8")
    _coordinator(tmp_path)
    coords = _ledger(tmp_path)["coordinators"]
    assert list(coords) == ["t3:c1"]
    assert coords["t3:c1"]["seen"] != "2020-01-01T00:00:00Z"


def test_coordinator_without_a_t3_token_is_refused(tmp_path):
    r = _run(tmp_path, "coordinator", "--session", "no token here")
    assert r.returncode == 2


def test_coordinator_leaves_who_and_conductors_unchanged(tmp_path):
    _hello(tmp_path, "a")
    before = _ok(tmp_path, "who", "--json")
    _coordinator(tmp_path)
    assert _ok(tmp_path, "who", "--json") == before
    assert list(_ledger(tmp_path)["conductors"]) == ["demo-app"]


def test_launch_registers_the_lead_and_chain_resolves_to_the_coordinator(tmp_path):
    _coordinator(tmp_path)
    r = _launch(tmp_path, "L1", "c1", "demo-app", "--path", "C:/x/demo-app")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "scope demo-app"
    reg = _ledger(tmp_path)["conductors"]["demo-app"]
    assert (reg["session"], reg["predecessor"], reg["handoff_note"]) == ("t3:L1", "t3:c1", "brief.md")
    assert reg["path"] == "C:/x/demo-app"
    assert _ok(tmp_path, "chain", "t3:L1").strip() == "t3:c1"


def test_launch_moves_the_old_registration_to_settled_and_keeps_its_path_and_rotate(tmp_path):
    _hello(tmp_path, "old", "demo-app", "--path", "C:/x/demo-app", "--rotate")
    _coordinator(tmp_path)
    assert _launch(tmp_path, "L1", "c1", "demo-app", "--replace").returncode == 0
    data = _ledger(tmp_path)
    old = data["settled"]["t3:old"]
    assert (old["scope"], old["note"]) == ("demo-app", "brief.md")
    reg = data["conductors"]["demo-app"]
    assert (reg["path"], reg["rotate"]) == ("C:/x/demo-app", True)


def test_launch_by_an_unknown_token_is_refused_and_writes_nothing(tmp_path):
    r = _launch(tmp_path, "L1", "ghost")
    assert r.returncode == 2
    assert "orchestrator" in r.stderr
    assert not (tmp_path / "ledger.json").exists() or "demo-app" not in _ledger(tmp_path)["conductors"]


def test_launch_by_a_coordinator_without_the_mark_is_refused(tmp_path):
    (tmp_path / "ledger.json").write_text(json.dumps({
        "items": [], "conductors": {},
        "coordinators": {"t3:c1": {"session": "t3:c1", "seen": "2026-11-24T00:00:00Z"}},
    }), encoding="utf-8")
    r = _launch(tmp_path, "L1")
    assert r.returncode == 2
    assert "demo-app" not in _ledger(tmp_path)["conductors"]


def test_launch_to_a_token_that_is_already_live_is_refused(tmp_path):
    _hello(tmp_path, "L1", "other")
    _coordinator(tmp_path)
    before = _ledger(tmp_path)
    r = _launch(tmp_path, "L1")
    assert r.returncode == 2
    assert "already" in r.stderr
    assert _ledger(tmp_path) == before


def test_chain_of_a_lead_under_an_unmarked_coordinator_is_refused(tmp_path):
    _coordinator(tmp_path)
    _launch(tmp_path, "L1")
    data = _ledger(tmp_path)
    del data["coordinators"]["t3:c1"]["root"]
    (tmp_path / "ledger.json").write_text(json.dumps(data), encoding="utf-8")
    r = _run(tmp_path, "chain", "t3:L1")
    assert r.returncode == 2
    assert "did not mark" in r.stderr


def test_chain_refuses_a_lead_whose_coordinator_is_gone(tmp_path):
    _coordinator(tmp_path)
    _launch(tmp_path, "L1")
    data = _ledger(tmp_path)
    del data["coordinators"]["t3:c1"]
    (tmp_path / "ledger.json").write_text(json.dumps(data), encoding="utf-8")
    assert _run(tmp_path, "chain", "t3:L1").returncode == 2


def test_chain_refuses_a_cycle_through_a_coordinator_entry(tmp_path):
    (tmp_path / "ledger.json").write_text(json.dumps({
        "items": [], "conductors": {"demo-app": {"session": "t3:L1", "seen": "x", "predecessor": "t3:c1"}},
        "coordinators": {"t3:c1": {"session": "t3:c1", "seen": "x", "root": "--david"[2:],
                                   "predecessor": "t3:L1"}},
    }), encoding="utf-8")
    r = _run(tmp_path, "chain", "t3:L1")
    assert r.returncode == 2
    assert "cycle" in r.stderr


def test_a_successor_handoff_from_a_launched_lead_still_chains_to_the_coordinator(tmp_path):
    _coordinator(tmp_path)
    _launch(tmp_path, "L1")
    _ok(tmp_path, "handoff", "--from", "t3:L1", "--to", "t3:L2", "--note", "h.md")
    assert _ok(tmp_path, "chain", "t3:L2").strip() == "t3:c1"


def test_a_second_launch_for_the_same_key_chains_and_settles_the_first_lead(tmp_path):
    _coordinator(tmp_path)
    _launch(tmp_path, "L1")
    _launch(tmp_path, "L2", "c1", "demo-app", "--replace")
    data = _ledger(tmp_path)
    assert data["conductors"]["demo-app"]["session"] == "t3:L2"
    assert "t3:L1" in data["settled"]
    assert _ok(tmp_path, "chain", "t3:L2").strip() == "t3:c1"


def test_launch_refuses_to_replace_a_live_registration_without_replace(tmp_path):
    _hello(tmp_path, "old")
    _coordinator(tmp_path)
    before = _ledger(tmp_path)
    r = _launch(tmp_path, "L1")
    assert r.returncode == 2
    assert "--replace" in r.stderr
    assert _ledger(tmp_path) == before


def test_launch_with_replace_takes_over_a_live_registration(tmp_path):
    _hello(tmp_path, "old")
    _coordinator(tmp_path)
    assert _launch(tmp_path, "L1", "c1", "demo-app", "--replace").returncode == 0
    assert _ledger(tmp_path)["conductors"]["demo-app"]["session"] == "t3:L1"


def test_launch_replaces_a_stale_registration_without_replace(tmp_path):
    _hello(tmp_path, "old")
    data = _ledger(tmp_path)
    data["conductors"]["demo-app"]["seen"] = "2020-01-01T00:00:00Z"
    (tmp_path / "ledger.json").write_text(json.dumps(data), encoding="utf-8")
    _coordinator(tmp_path)
    assert _launch(tmp_path, "L1").returncode == 0
    data = _ledger(tmp_path)
    assert data["conductors"]["demo-app"]["session"] == "t3:L1"
    assert "t3:old" in data["settled"]


def test_launch_to_two_tokens_is_refused(tmp_path):
    _coordinator(tmp_path)
    r = _run(tmp_path, "launch", "--by", "t3:c1", "--to", "t3:a t3:b", "--repo", "demo-app",
             "--note", "n", "--path", "C:/x")
    assert r.returncode == 2
    assert "demo-app" not in _ledger(tmp_path)["conductors"]


def test_launch_to_a_token_without_the_t3_prefix_is_refused(tmp_path):
    _coordinator(tmp_path)
    r = _run(tmp_path, "launch", "--by", "t3:c1", "--to", "Name", "--repo", "demo-app",
             "--note", "n", "--path", "C:/x")
    assert r.returncode == 2


def test_launch_to_a_worker_thread_is_refused(tmp_path):
    _coordinator(tmp_path)
    r = _launch(tmp_path, "thread:delegated-task:w1")
    assert r.returncode == 2
    assert "worker" in r.stderr


def test_launch_by_a_worker_thread_is_refused(tmp_path):
    (tmp_path / "ledger.json").write_text(json.dumps({
        "items": [], "conductors": {},
        "coordinators": {"t3:thread:delegated-task:w1": {"session": "x", "seen": "x", "root": "--david"[2:]}},
    }), encoding="utf-8")
    r = _launch(tmp_path, "L1", "thread:delegated-task:w1")
    assert r.returncode == 2
    assert "worker" in r.stderr


def test_launch_to_the_coordinator_itself_is_refused(tmp_path):
    _coordinator(tmp_path)
    r = _launch(tmp_path, "c1")
    assert r.returncode == 2
    assert "demo-app" not in _ledger(tmp_path)["conductors"]


def test_launch_to_another_registered_coordinator_is_refused(tmp_path):
    _coordinator(tmp_path)
    _coordinator(tmp_path, "c2")
    r = _launch(tmp_path, "c2")
    assert r.returncode == 2
    assert "orchestrator" in r.stderr
    assert "demo-app" not in _ledger(tmp_path)["conductors"]


def test_launch_to_a_bare_t3_prefix_is_refused(tmp_path):
    _coordinator(tmp_path)
    r = _run(tmp_path, "launch", "--by", "t3:c1", "--to", "t3:", "--repo", "demo-app",
             "--note", "n", "--path", "C:/x")
    assert r.returncode == 2
    assert "demo-app" not in _ledger(tmp_path)["conductors"]


def test_coordinator_with_two_t3_tokens_is_refused(tmp_path):
    assert _run(tmp_path, "coordinator", "--session", "N t3:a t3:b").returncode == 2


def test_coordinator_that_is_a_worker_thread_is_refused(tmp_path):
    r = _run(tmp_path, "coordinator", "--session", "N t3:thread:delegated-task:w1")
    assert r.returncode == 2
    assert "worker" in r.stderr


def test_launch_without_a_registration_or_path_is_refused(tmp_path):
    _coordinator(tmp_path)
    r = _run(tmp_path, "launch", "--by", "t3:c1", "--to", "t3:L1", "--repo", "demo-app", "--note", "n")
    assert r.returncode == 2
    assert "--path" in r.stderr


def test_a_launched_leads_hello_keeps_predecessor_and_note_and_adds_its_name(tmp_path):
    _coordinator(tmp_path)
    _launch(tmp_path, "L1")
    _ok(tmp_path, "hello", "--repo", "demo-app", "--session", "Lead t3:L1")
    reg = _ledger(tmp_path)["conductors"]["demo-app"]
    assert (reg["session"], reg["predecessor"], reg["handoff_note"]) == ("Lead t3:L1", "t3:c1", "brief.md")
    assert _ok(tmp_path, "chain", "t3:L1").strip() == "t3:c1"
