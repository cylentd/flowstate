"""handoff for a thread that holds two scope keys: each key moves to its own successor."""
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).with_name("conductor-ledger.py")


def _run(tmp_path, *args):
    env = dict(os.environ, AGENT_CONDUCTOR_DIR=str(tmp_path))
    env.pop("T3CODE_THREAD_ID", None)  # Registrations use fixture sessions.
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True,
                          text=True, encoding="utf-8", env=env)


def _ok(tmp_path, *args):
    r = _run(tmp_path, *args)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _conductors(tmp_path):
    return json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))["conductors"]


def _two_keys(tmp_path):
    for scope in ("plush-valley", "plush-world"):
        _ok(tmp_path, "hello", "--repo", scope, "--session", "t3:a", "--david", "--rotate")


def test_handoff_without_scope_refuses_a_thread_holding_two_keys(tmp_path):
    _two_keys(tmp_path)
    r = _run(tmp_path, "handoff", "--from", "t3:a", "--to", "t3:b", "--note", "h")
    assert r.returncode == 2
    assert "--scope" in r.stderr
    assert _conductors(tmp_path)["plush-world"]["session"] == "t3:a"


def test_handoff_with_scope_moves_only_that_key(tmp_path):
    _two_keys(tmp_path)
    _ok(tmp_path, "handoff", "--from", "t3:a", "--to", "t3:b", "--note", "h", "--scope", "plush-world")
    c = _conductors(tmp_path)
    assert c["plush-world"]["session"] == "t3:b"
    assert c["plush-valley"]["session"] == "t3:a"


def test_each_key_reaches_its_own_successor_and_both_chains_resolve(tmp_path):
    _two_keys(tmp_path)
    _ok(tmp_path, "handoff", "--from", "t3:a", "--to", "t3:b", "--note", "h", "--scope", "plush-world")
    _ok(tmp_path, "handoff", "--from", "t3:a", "--to", "t3:c", "--note", "h", "--scope", "plush-valley")
    c = _conductors(tmp_path)
    assert c["plush-world"]["session"] == "t3:b"
    assert c["plush-valley"]["session"] == "t3:c"
    assert _ok(tmp_path, "chain", "t3:b").strip() == "t3:a"
    assert _ok(tmp_path, "chain", "t3:c").strip() == "t3:a"


def test_handoff_refuses_a_scope_the_from_thread_does_not_hold(tmp_path):
    _two_keys(tmp_path)
    _ok(tmp_path, "hello", "--repo", "demo-app", "--session", "t3:z", "--david")
    r = _run(tmp_path, "handoff", "--from", "t3:a", "--to", "t3:b", "--note", "h", "--scope", "demo-app")
    assert r.returncode == 2
    assert _conductors(tmp_path)["demo-app"]["session"] == "t3:z"


def test_each_successor_keeps_its_own_recovery_note(tmp_path):
    _two_keys(tmp_path)
    for scope, successor, note in [('plush-world', 't3:b', 'review blocked'),
                                   ('plush-valley', 't3:c', 'ready')]:
        _ok(tmp_path, 'handoff', '--from', 't3:a', '--to', successor, '--note', note, '--scope', scope)
    _ok(tmp_path, 'hello', '--repo', 'plush-world', '--session', 't3:b')
    entries = {row['repo']: row for row in json.loads(_ok(tmp_path, 'who', '--json'))}
    assert entries['plush-world'].get('handoff_note') == 'review blocked'
    assert entries['plush-valley'].get('handoff_note') == 'ready'
