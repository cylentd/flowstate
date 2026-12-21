"""Tests for conductor-ledger.py handoff and chain: a conductor rotates to a successor thread."""
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).with_name("conductor-ledger.py")
REGISTRY = Path(__file__).with_name("conductor_registry.py")
MAX_LINES = 500  # the repo's file budget, architecture.md


def _run(tmp_path, *args):
    env = dict(os.environ, AGENT_CONDUCTOR_DIR=str(tmp_path))
    env.pop("T3CODE_THREAD_ID", None)  # Registrations use fixture sessions.
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True,
                          text=True, encoding="utf-8", env=env)


def _ok(tmp_path, *args):
    r = _run(tmp_path, *args)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _ledger(tmp_path):
    return json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))


def _hello(tmp_path, tid, *extra, scope="demo-app"):
    """A Owner-rooted registration (--david)."""
    _ok(tmp_path, "hello", "--repo", scope, "--session", f"t3:{tid}", "--david", *extra)


def _hello_unmarked(tmp_path, tid, scope="demo-app"):
    _ok(tmp_path, "hello", "--repo", scope, "--session", f"t3:{tid}")


def _handoff(tmp_path, old, new, note="handoff.md"):
    return _run(tmp_path, "handoff", "--from", f"t3:{old}", "--to", f"t3:{new}", "--note", note)


def test_handoff_moves_the_scope_to_the_successor_and_records_the_predecessor(tmp_path):
    _hello(tmp_path, "a")
    r = _handoff(tmp_path, "a", "b")
    assert r.returncode == 0, r.stderr
    reg = _ledger(tmp_path)["conductors"]["demo-app"]
    assert reg["session"] == "t3:b"
    assert reg["predecessor"] == "t3:a"


def test_handoff_settles_the_old_registration_with_a_timestamp_and_the_note(tmp_path):
    _hello(tmp_path, "a")
    _handoff(tmp_path, "a", "b", note="notes/h.md")
    old = _ledger(tmp_path)["settled"]["t3:a"]
    assert old["scope"] == "demo-app"
    assert old["settled"].endswith("Z")
    assert old["note"] == "notes/h.md"


def test_handoff_prints_the_old_heartbeat_id_for_the_successor_to_delete(tmp_path):
    _hello(tmp_path, "a", "--heartbeat", "task-77")
    r = _handoff(tmp_path, "a", "b")
    assert "heartbeat task-77" in r.stdout


def test_handoff_without_a_heartbeat_prints_none(tmp_path):
    _hello(tmp_path, "a")
    assert "heartbeat none" in _handoff(tmp_path, "a", "b").stdout


def test_handoff_refuses_when_from_is_not_the_live_registration(tmp_path):
    _hello(tmp_path, "a")
    _handoff(tmp_path, "a", "b")
    before = _ledger(tmp_path)
    r = _handoff(tmp_path, "a", "c")
    assert r.returncode == 2
    assert "not the live" in r.stderr
    assert _ledger(tmp_path) == before


def test_handoff_refuses_a_from_that_was_never_registered(tmp_path):
    r = _handoff(tmp_path, "ghost", "b")
    assert r.returncode == 2


def test_handoff_carries_the_rotate_flag_to_the_successor(tmp_path):
    _hello(tmp_path, "a", "--rotate")
    _handoff(tmp_path, "a", "b")
    assert _ledger(tmp_path)["conductors"]["demo-app"]["rotate"] is True


def test_handoff_keeps_the_scope_path(tmp_path):
    _hello(tmp_path, "a", "--path", "C:/x/demo-app")
    _handoff(tmp_path, "a", "b")
    assert _ledger(tmp_path)["conductors"]["demo-app"]["path"] == "C:/x/demo-app"


def test_handoff_refuses_a_to_token_that_is_already_live(tmp_path):
    _hello(tmp_path, "a")
    _hello(tmp_path, "b", scope="other")
    before = _ledger(tmp_path)
    r = _handoff(tmp_path, "a", "b")
    assert r.returncode == 2
    assert "already" in r.stderr
    assert _ledger(tmp_path) == before


def test_handoff_never_marks_the_successor_a_root(tmp_path):
    _hello(tmp_path, "a")
    _handoff(tmp_path, "a", "b")
    assert "root" not in _ledger(tmp_path)["conductors"]["demo-app"]


def test_chain_refuses_a_root_owner_did_not_mark(tmp_path):
    _hello_unmarked(tmp_path, "a")
    r = _run(tmp_path, "chain", "t3:a")
    assert r.returncode == 2
    assert "did not mark" in r.stderr


def test_chain_refuses_a_successor_of_an_unmarked_root(tmp_path):
    _hello_unmarked(tmp_path, "a")
    _handoff(tmp_path, "a", "b")
    assert _run(tmp_path, "chain", "t3:b").returncode == 2


def test_hello_owner_records_the_root_mark(tmp_path):
    _hello(tmp_path, "a")
    assert _ledger(tmp_path)["conductors"]["demo-app"]["root"] == "--david"[2:]


def test_a_re_sent_hello_keeps_rotation_state_for_the_same_thread(tmp_path):
    _hello(tmp_path, "a", "--rotate", "--path", "C:/x/demo-app", "--heartbeat", "hb-1")
    _handoff(tmp_path, "a", "b")
    _ok(tmp_path, "hello", "--repo", "demo-app", "--session", "t3:b")
    reg = _ledger(tmp_path)["conductors"]["demo-app"]
    assert (reg["rotate"], reg["path"], reg["predecessor"]) == (True, "C:/x/demo-app", "t3:a")


def test_a_re_sent_hello_keeps_the_heartbeat_and_the_root_mark(tmp_path):
    _hello(tmp_path, "a", "--heartbeat", "hb-1")
    _ok(tmp_path, "hello", "--repo", "demo-app", "--session", "Name t3:a")
    reg = _ledger(tmp_path)["conductors"]["demo-app"]
    assert (reg["heartbeat"], reg["root"], reg["session"]) == ("hb-1", "--david"[2:], "Name t3:a")


def test_a_successor_can_record_its_own_heartbeat_with_hello(tmp_path):
    _hello(tmp_path, "a")
    _handoff(tmp_path, "a", "b")
    _ok(tmp_path, "hello", "--repo", "demo-app", "--session", "N t3:b", "--heartbeat", "hb-2")
    reg = _ledger(tmp_path)["conductors"]["demo-app"]
    assert (reg["heartbeat"], reg["predecessor"]) == ("hb-2", "t3:a")


def test_hello_for_a_different_thread_replaces_the_entry_whole(tmp_path):
    _hello(tmp_path, "a", "--rotate")
    _ok(tmp_path, "hello", "--repo", "demo-app", "--session", "t3:z")
    assert set(_ledger(tmp_path)["conductors"]["demo-app"]) == {"session", "seen"}


def test_the_ledger_script_stays_under_the_file_budget():
    assert len(SCRIPT.read_text(encoding="utf-8").splitlines()) < MAX_LINES


def test_chain_of_a_registration_nobody_handed_off_is_itself(tmp_path):
    _hello(tmp_path, "a")
    assert _ok(tmp_path, "chain", "t3:a").strip() == "t3:a"


def test_chain_walks_back_through_every_handoff_to_the_root(tmp_path):
    _hello(tmp_path, "a")
    _handoff(tmp_path, "a", "b")
    _handoff(tmp_path, "b", "c")
    assert _ok(tmp_path, "chain", "t3:c").strip() == "t3:a"


def test_chain_of_an_unknown_id_exits_2(tmp_path):
    _hello(tmp_path, "a")
    assert _run(tmp_path, "chain", "t3:nobody").returncode == 2


def test_chain_refuses_a_cycle(tmp_path):
    ledger = {"items": [], "conductors": {"demo-app": {"session": "t3:a", "seen": "x",
                                                      "predecessor": "t3:b"}},
              "settled": {"t3:b": {"scope": "demo-app", "predecessor": "t3:a"}}}
    (tmp_path / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    r = _run(tmp_path, "chain", "t3:a")
    assert r.returncode == 2
    assert "cycle" in r.stderr


def test_chain_refuses_a_live_successor_whose_root_is_unmarked(tmp_path):
    _hello_unmarked(tmp_path, "a")
    _handoff(tmp_path, "a", "b")
    r = _run(tmp_path, "chain", "t3:b")
    assert (r.returncode, r.stderr.strip()) == (
        2, "conductor-ledger: t3:a is a chain root the user did not mark (hello --david)")


def test_chain_refuses_a_live_successor_whose_predecessor_is_unknown(tmp_path):
    ledger = {"items": [], "conductors": {"demo-app": {"session": "t3:b", "seen": "x",
                                                      "predecessor": "t3:gone"}}}
    (tmp_path / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    r = _run(tmp_path, "chain", "t3:b")
    assert (r.returncode, r.stderr.strip()) == (2, "conductor-ledger: t3:gone is not a known registration")


def test_chain_reaches_the_marked_root_across_sixty_handoffs(tmp_path):
    settled = {f"t3:{i}": {"scope": "demo-app", "predecessor": f"t3:{i + 1}"} for i in range(1, 60)}
    settled["t3:60"] = {"scope": "demo-app", "root": "--david"[2:]}
    ledger = {"items": [], "conductors": {"demo-app": {"session": "t3:0", "seen": "x",
                                                      "predecessor": "t3:1"}}, "settled": settled}
    (tmp_path / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    assert _ok(tmp_path, "chain", "t3:0").strip() == "t3:60"


def test_chain_refuses_one_longer_than_the_cap(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("conductor_registry_mod", REGISTRY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    n = mod.MAX_CHAIN + 5
    settled = {f"t3:{i}": {"scope": "demo-app", "predecessor": f"t3:{i + 1}"} for i in range(1, n)}
    settled[f"t3:{n}"] = {"scope": "demo-app"}
    ledger = {"items": [], "conductors": {"demo-app": {"session": "t3:0", "seen": "x",
                                                      "predecessor": "t3:1"}}, "settled": settled}
    (tmp_path / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    r = _run(tmp_path, "chain", "t3:0")
    assert r.returncode == 2
    assert "longer than" in r.stderr
