"""Tests for the Lead number: each scope counts its Leads so a restart thread gets a unique title
"Lead · <scope> #<n>" (Owner, 2026-11-25). Spec: shared/skills/lead/continuous.md, Rotation."""
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).with_name("conductor-ledger.py")


def _ok(tmp_path, *args):
    env = dict(os.environ, AGENT_CONDUCTOR_DIR=str(tmp_path))
    env.pop("T3CODE_THREAD_ID", None)  # Registrations use fixture sessions.
    r = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True,
                       text=True, encoding="utf-8", env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _reg(tmp_path, scope="demo-app"):
    return json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))["conductors"][scope]


def _who(tmp_path, scope="demo-app"):
    rows = json.loads(_ok(tmp_path, "who", "--json", "--all"))
    return next(r for r in rows if r["repo"] == scope)


def _handoff(tmp_path, old, new):
    return _ok(tmp_path, "handoff", "--from", f"t3:{old}", "--to", f"t3:{new}", "--note", "h.md")


def test_a_first_registration_is_lead_1(tmp_path):
    _ok(tmp_path, "hello", "--repo", "demo-app", "--session", "t3:a", "--david")
    assert _who(tmp_path)["lead"] == 1


def test_each_handoff_adds_one_and_prints_the_successors_number(tmp_path):
    _ok(tmp_path, "hello", "--repo", "demo-app", "--session", "t3:a", "--david")
    assert "lead 2" in _handoff(tmp_path, "a", "b").splitlines()
    assert "lead 3" in _handoff(tmp_path, "b", "c").splitlines()
    assert _reg(tmp_path)["lead"] == 3


def test_a_registration_from_before_numbering_counts_as_1(tmp_path):
    (tmp_path / "ledger.json").write_text(json.dumps({
        "items": [], "conductors": {"demo-app": {"session": "t3:a", "seen": "2026-11-25T00:00:00Z",
                                               "root": "--david"[2:]}}}), encoding="utf-8")
    assert _who(tmp_path)["lead"] == 1
    assert "lead 2" in _handoff(tmp_path, "a", "b").splitlines()


def test_a_resent_hello_keeps_the_number(tmp_path):
    _ok(tmp_path, "hello", "--repo", "demo-app", "--session", "t3:a", "--david")
    _handoff(tmp_path, "a", "b")
    _ok(tmp_path, "hello", "--repo", "demo-app", "--session", "lead-b t3:b")
    assert _reg(tmp_path)["lead"] == 2


def test_a_corrupt_lead_value_counts_as_1_instead_of_crashing(tmp_path):
    (tmp_path / "ledger.json").write_text(json.dumps({
        "items": [], "conductors": {"demo-app": {"session": "t3:a", "seen": "2026-11-25T00:00:00Z",
                                               "root": "--david"[2:], "lead": "x"}}}), encoding="utf-8")
    assert _who(tmp_path)["lead"] == 1
    assert "lead 2" in _handoff(tmp_path, "a", "b").splitlines()


def test_scopes_count_separately(tmp_path):
    _ok(tmp_path, "hello", "--repo", "demo-app", "--session", "t3:a", "--david")
    _ok(tmp_path, "hello", "--repo", "plush-combat", "--session", "t3:x", "--david")
    _handoff(tmp_path, "a", "b")
    assert _who(tmp_path, "plush-combat")["lead"] == 1


def test_a_coordinator_launch_continues_the_scopes_count(tmp_path):
    _ok(tmp_path, "coordinator", "--session", "po t3:c1")
    _ok(tmp_path, "launch", "--by", "t3:c1", "--to", "t3:L1", "--repo", "demo-app",
        "--path", "C:/x/demo-app", "--note", "brief.md")
    assert _reg(tmp_path)["lead"] == 1
    _ok(tmp_path, "launch", "--by", "t3:c1", "--to", "t3:L2", "--repo", "demo-app",
        "--replace", "--note", "brief.md")
    assert _who(tmp_path)["lead"] == 2
