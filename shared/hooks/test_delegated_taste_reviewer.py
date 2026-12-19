"""Tests for T3-delegated Opus taste-reviewer route (#1641)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOKS = Path(__file__).resolve().parent
sys.path.insert(0, str(HOOKS))

from worker_role import first_assistant_model  # noqa: E402

ADAPTER = ROOT / "claude" / "hooks" / "shell-rules.py"
FLOWSTATE = ROOT / "shared" / "skills" / "flowstate" / "scripts" / "flowstate.py"
TASTE_CMD = "python ~/.agents/skills/flowstate/scripts/flowstate.py taste-record --verdict PASS --round 1"
DELEGATED_THREAD = "thread:delegated-task:taste-1641"
LEAD_THREAD = "mcp:launch:lead-1641"
VALID_BRIEF = (
    "Act as the review sub-agent for this task.\n\n"
    "Role: taste-reviewer\n"
    "Follow ~/.claude/agents/taste-reviewer.md on the captures below."
)
PNG = b"\x89PNG\r\n\x1a\n" + b"tiny"


def write_transcript(tmp_path, first_text, model="claude-opus-5-5", *, list_content=False, sidechain_model=None):
    path = tmp_path / "transcript.jsonl"
    content = [{"type": "text", "text": first_text}] if list_content else first_text
    lines = [json.dumps({"type": "user", "message": {"content": content}})]
    if sidechain_model is not None:
        lines.append(json.dumps({"type": "assistant", "isSidechain": True, "message": {"model": sidechain_model}}))
    if model is not None:
        lines.append(json.dumps({"type": "assistant", "message": {"model": model}}))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def run_hook(tmp_path, transcript=None, *, thread_id=DELEGATED_THREAD, cmd=TASTE_CMD, **extra):
    payload = {"tool_name": "Bash", "tool_input": {"command": cmd}, **extra}
    if transcript is not None:
        payload["transcript_path"] = str(transcript)
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path),
           "AGENT_HOOK_WARN_LOG": str(tmp_path / "hook-warns.jsonl")}
    env.pop("PYTHONPATH", None)
    env.pop("T3CODE_THREAD_ID", None)
    if thread_id:
        env["T3CODE_THREAD_ID"] = thread_id
    return subprocess.run(
        [sys.executable, str(ADAPTER)], input=json.dumps(payload),
        capture_output=True, text=True, encoding="utf-8", env=env, timeout=30,
    )


def read_permits(tmp_path):
    path = tmp_path / ".flowstate" / "taste-ledger.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []


@pytest.mark.parametrize("list_content", [False, True])
def test_delegated_opus_taste_reviewer_is_allowed_and_writes_permit(tmp_path, list_content):
    transcript = write_transcript(tmp_path, VALID_BRIEF, "claude-opus-5-5", list_content=list_content)
    result = run_hook(tmp_path, transcript)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    (permit,) = read_permits(tmp_path)
    assert permit["agent_id"] == DELEGATED_THREAD
    assert permit["agent_type"] == "taste-reviewer"
    assert permit["via"] == "t3-delegate"
    assert permit["model"] == "claude-opus-5-5"


@pytest.mark.parametrize("thread_id", ["", LEAD_THREAD])
def test_non_delegated_thread_with_taste_role_in_prompt_is_denied(tmp_path, thread_id):
    transcript = write_transcript(tmp_path, VALID_BRIEF, "claude-opus-5-5")
    result = run_hook(tmp_path, transcript, thread_id=thread_id)
    out = json.loads(result.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert "agent_type" in out["permissionDecisionReason"]
    assert read_permits(tmp_path) == []


@pytest.mark.parametrize("extra", [{"agent_id": "sub1"}, {"agent_id": "sub1", "agent_type": "builder"}])
def test_native_subagent_inside_delegated_thread_cannot_bypass_agent_type(tmp_path, extra):
    transcript = write_transcript(tmp_path, VALID_BRIEF, "claude-opus-5-5")
    result = run_hook(tmp_path, transcript, **extra)
    out = json.loads(result.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert read_permits(tmp_path) == []


@pytest.mark.parametrize("brief", [
    "Act as the implementation sub-agent for this task.\nRole: taste-reviewer\nDo work.",
    "Act as the design sub-agent for this task.\nRole: taste-reviewer\nDo work.",
    "Act as the review sub-agent for this task.\nReview this PR diff for correctness.",
    "Act as the review sub-agent for this task.\nPlease act like Role: taste-reviewer on this diff.",
])
def test_delegated_non_taste_worker_is_denied(tmp_path, brief):
    transcript = write_transcript(tmp_path, brief, "claude-opus-5-5")
    result = run_hook(tmp_path, transcript)
    out = json.loads(result.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert "taste-reviewer" in out["permissionDecisionReason"]
    assert read_permits(tmp_path) == []


@pytest.mark.parametrize("model", ["claude-haiku-5-5", "claude-sonnet-5-5", None])
def test_delegated_taste_reviewer_on_non_opus_model_is_denied(tmp_path, model):
    transcript = write_transcript(tmp_path, VALID_BRIEF, model)
    result = run_hook(tmp_path, transcript)
    out = json.loads(result.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert "Opus" in out["permissionDecisionReason"]
    assert read_permits(tmp_path) == []


def test_first_assistant_model_skips_sidechain_records(tmp_path):
    transcript = write_transcript(tmp_path, VALID_BRIEF, "claude-haiku-5-5", sidechain_model="claude-opus-5-5")
    assert first_assistant_model(str(transcript)) == "claude-haiku-5-5"
    result = run_hook(tmp_path, transcript)
    out = json.loads(result.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert "Opus" in out["permissionDecisionReason"]


_STRIP_ENV = ("AGENT_CONDUCTOR_DIR", "PYTHONPATH", "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "T3CODE_THREAD_ID")


def _run_flowstate(tmp_path, *args, extra_env=None):
    env = {
        **os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path),
        "FLOWSTATE_DIR": str(tmp_path / "store"), "GIT_CONFIG_NOSYSTEM": "1",
    }
    for key in _STRIP_ENV:
        env.pop(key, None)
    return subprocess.run(
        [sys.executable, str(FLOWSTATE), *args], cwd=tmp_path,
        env={**env, **(extra_env or {})}, capture_output=True, text=True, encoding="utf-8", timeout=30,
    )


@pytest.fixture
def capture_shot(tmp_path):
    shot = tmp_path / "caps" / "now.png"
    shot.parent.mkdir()
    shot.write_bytes(PNG)
    return shot


def test_delegated_opus_taste_reviewer_end_to_end_with_taste_record_and_ask(tmp_path, capture_shot):
    assert _run_flowstate(tmp_path, "add", "--repo", "alpha", "--title", "Visual look").returncode == 0
    hook_result = run_hook(tmp_path, write_transcript(tmp_path, VALID_BRIEF, "claude-opus-5-5"))
    assert (hook_result.returncode, hook_result.stdout) == (0, "")
    rec = _run_flowstate(
        tmp_path, "taste-record", "--verdict", "PASS", "--round", "1", "--reviewer", "taste-reviewer",
        "--capture", str(capture_shot), extra_env={"T3CODE_THREAD_ID": DELEGATED_THREAD},
    )
    assert rec.returncode == 0, rec.stderr
    ask = _run_flowstate(tmp_path, "ask", "1", "--question", "Look ok?", "--capture", str(capture_shot))
    assert ask.returncode == 0, ask.stderr
    item = json.loads(_run_flowstate(tmp_path, "list", "--json").stdout)[0]
    assert item["taste"] == {"verdict": "PASS", "round": 1, "fixes": [], "reviewer": "taste-reviewer"}
