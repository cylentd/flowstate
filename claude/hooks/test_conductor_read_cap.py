"""Tests for conductor-read-cap.py, the PreToolUse hook that caps a conductor's inline reads."""
import json
import os
import subprocess
import sys
from pathlib import Path

HOOK = Path(__file__).with_name("conductor-read-cap.py")
BIG_BYTES = 60_000
SMALL_BYTES = 1_000


def run_hook(tmp_path, tool_input, env_extra=None, caller=None):
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONDUCTOR", "T3CODE_THREAD_ID")}
    env["AGENT_CONDUCTOR_DIR"] = str(tmp_path / "conductor")
    env.update(env_extra or {})
    payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Read",
                          "tool_input": tool_input, **(caller or {})})
    return subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True,
                          text=True, encoding="utf-8", env=env, timeout=30)


def make_file(tmp_path, size):
    p = tmp_path / "f.txt"
    p.write_text("x" * size, encoding="utf-8")
    return str(p)


def denied(r):
    return bool(r.stdout.strip()) and json.loads(r.stdout)["hookSpecificOutput"][
        "permissionDecision"] == "deny"


CONDUCTOR = {"CLAUDE_CONDUCTOR": "demo-app"}


def test_conductor_big_unranged_read_is_denied_with_the_way_out(tmp_path):
    r = run_hook(tmp_path, {"file_path": make_file(tmp_path, BIG_BYTES)}, CONDUCTOR)
    assert r.returncode == 0
    assert denied(r)
    reason = json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
    assert "researcher" in reason
    assert "60 KB" in reason


def test_conductor_small_file_passes(tmp_path):
    r = run_hook(tmp_path, {"file_path": make_file(tmp_path, SMALL_BYTES)}, CONDUCTOR)
    assert r.stdout.strip() == ""


def test_conductor_ranged_read_of_a_big_file_passes(tmp_path):
    r = run_hook(tmp_path, {"file_path": make_file(tmp_path, BIG_BYTES), "offset": 10,
                            "limit": 200}, CONDUCTOR)
    assert r.stdout.strip() == ""


def test_conductor_limit_over_the_line_cap_is_denied(tmp_path):
    r = run_hook(tmp_path, {"file_path": make_file(tmp_path, SMALL_BYTES), "limit": 2000},
                 CONDUCTOR)
    assert denied(r)


def test_non_conductor_big_read_passes(tmp_path):
    r = run_hook(tmp_path, {"file_path": make_file(tmp_path, BIG_BYTES)})
    assert r.stdout.strip() == ""


def test_t3_conductor_from_the_ledger_is_capped_and_a_worker_is_not(tmp_path):
    d = tmp_path / "conductor"
    d.mkdir()
    (d / "ledger.json").write_text(json.dumps(
        {"items": [], "conductors": {"demo-app": {"session": "demo-app-1 t3:abc"}}}), encoding="utf-8")
    path = make_file(tmp_path, BIG_BYTES)
    assert denied(run_hook(tmp_path, {"file_path": path}, {"T3CODE_THREAD_ID": "abc"}))
    worker = "thread:delegated-task:abc"
    assert not denied(run_hook(tmp_path, {"file_path": path}, {"T3CODE_THREAD_ID": worker}))


def test_missing_file_and_bad_stdin_pass(tmp_path):
    r = run_hook(tmp_path, {"file_path": str(tmp_path / "nope.txt")}, CONDUCTOR)
    assert r.returncode == 0
    assert r.stdout.strip() == ""
    bad = subprocess.run([sys.executable, str(HOOK)], input="not json", capture_output=True,
                         text=True, encoding="utf-8", timeout=30)
    assert bad.returncode == 0
    assert bad.stdout.strip() == ""


def test_registered_ea_reads_large_files_in_ranges(tmp_path):
    d = tmp_path / "conductor"
    d.mkdir()
    (d / "ledger.json").write_text(json.dumps(
        {"items": [], "executives": {"t3:ea": {"role": "ea"}}}), encoding="utf-8")
    env = {"T3CODE_THREAD_ID": "ea", "FLOWSTATE_DIR": str(d)}
    path = make_file(tmp_path, BIG_BYTES)

    result = run_hook(tmp_path, {"file_path": path}, env)

    assert denied(result)
    reason = json.loads(result.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
    assert "Executive Assistant" in reason and "researcher" not in reason
    assert not denied(run_hook(tmp_path, {"file_path": path, "limit": 100}, env))
