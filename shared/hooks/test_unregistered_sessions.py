"""Worker routing binds only sessions registered with Flowstate (Owner, 2026-12-22).

Run: python -m pytest shared/hooks/test_unregistered_sessions.py -q
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import agent_gate  # noqa: E402
import t3_tool_gate  # noqa: E402
from flowstate.scripts.flowstate_core.conductor_registry import ROOT_MARK  # noqa: E402

AGENT_ADAPTER = Path(HERE).parents[1] / "claude" / "hooks" / "agent-gate.py"
NOW = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
FRESH, OLD = NOW.isoformat(), "2026-01-01T00:00:00+00:00"
LEDGER = {
    "conductors": {"app": {"session": "Name t3:lead", "seen": FRESH}, "old-app": {"session": "t3:stale", "seen": OLD}},
    "coordinators": {"t3:orch": {"root": ROOT_MARK, "seen": FRESH}, "t3:unmarked": {"seen": FRESH}},
    "settled": {"t3:retired": {"scope": "app", "settled": OLD}},
}
REGISTERED = ["lead", "stale", "orch", "unmarked", "retired"]
POLICY = {"modes": {"budget": {
    "allow": {"codex": {"models": ["gpt-6.3-astra"], "roles": ["review"]}},
    "native_claude": ["taste-reviewer", "art-director"],
}}}
WORKER = "thread:delegated-task:abc"
BRIEF = "Act as the implementation sub-agent for this task."
FROM_THREAD = '[T3 Code: the agent in T3 thread "mcp:launch:abc" sent this message, not the user.]'
FROM_LINKED = ('[T3 Code: the agent in T3 thread "mcp:launch:abc" on linked environment "env-1" '
               "sent this message, not the user.]")
FROM_TOOLS = "[T3 Code: this message came through T3 Code's tools, not from the user typing in this chat.]"
ASTRA = {"providerInstanceId": "codex", "model": "gpt-6.3-astra"}
ROLE_DENIED = "role 'general' is not allowed for 'codex'"
BUILDER = {"subagent_type": "builder", "model": "sonnet", "description": "Build the parser", "prompt": "Build it."}


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """A user with budget mode on and the review-only Codex policy, plus the ledger above."""
    for name in ("HOME", "USERPROFILE", "FLOWSTATE_DIR"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv("AGENT_HOOK_WARN_LOG", str(tmp_path / "warns.jsonl"))
    for name in ("CLAUDE_CONDUCTOR", "T3CODE_THREAD_ID"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".flowstate").mkdir()
    (tmp_path / ".flowstate" / "routing.json").write_text(json.dumps(POLICY), encoding="utf-8")
    (tmp_path / "ledger.json").write_text(json.dumps(LEDGER), encoding="utf-8")
    use_mode(tmp_path, "budget")
    return tmp_path


def use_mode(home, mode):
    (home / ".flowstate" / "config.json").write_text(json.dumps({"worker_routing_mode": mode}), encoding="utf-8")


def delegate(thread="mine", target=ASTRA, role="general", *, load=lambda: LEDGER, first="Upload my files", payload=None):
    tool_input = {"role": role, "task": "Upload the files", "target": target}
    call = dict(payload or {}, tool_name="mcp__t3-code__delegate_task", tool_input=tool_input)
    return t3_tool_gate.decide(call, thread, load, lambda: first, NOW.date(), NOW)


def native(home, thread, payload=None, **env):
    """The Agent hook exactly as Claude Code runs it; None when the call is allowed."""
    env = dict(os.environ, **({"T3CODE_THREAD_ID": thread} if thread else {}), **env)
    call = dict({"tool_name": "Agent", "tool_input": BUILDER}, **(payload or {}))
    done = subprocess.run([sys.executable, str(AGENT_ADAPTER)], input=json.dumps(call), capture_output=True,
                          text=True, encoding="utf-8", env=env, check=True)
    return json.loads(done.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if done.stdout else None


def test_unregistered_session_may_delegate_outside_the_routing_policy():
    assert delegate() == ("allow", "")


@pytest.mark.parametrize("thread", REGISTERED)
def test_registered_stale_or_retired_thread_keeps_the_routing_policy(thread):
    kind, text = delegate(thread)
    assert kind == "deny" and ROLE_DENIED in text


@pytest.mark.parametrize("thread, first, payload", [
    (WORKER, "Upload my files", {}), ("mine", BRIEF, {}), ("mine", "Upload my files", {"agent_id": "a1"}),
])
def test_worker_still_cannot_delegate(thread, first, payload):
    kind, text = delegate(thread, first=first, payload=payload)
    assert kind == "deny" and "only the parent delegates" in text


@pytest.mark.parametrize("sender", [FROM_THREAD, FROM_LINKED, FROM_TOOLS])
def test_worker_whose_brief_names_its_sender_still_cannot_delegate(home, sender):
    first = f"{sender}\n\n{BRIEF}"
    transcript = home / "transcript.jsonl"
    transcript.write_text(json.dumps({"type": "user", "message": {"content": first}}), encoding="utf-8")
    kind, text = delegate(first=first)
    assert kind == "deny" and "only the parent delegates" in text
    assert "native Claude is reserved" in native(home, "mine", {"transcript_path": str(transcript)})


@pytest.mark.parametrize("gap", [" ", "\n"])
def test_launched_session_that_only_mentions_sub_agents_may_delegate(gap):
    first = f"{FROM_THREAD}\n\nAct as the project owner.{gap}Use a sub-agent when it helps."
    assert delegate(first=first) == ("allow", "")


@pytest.mark.parametrize("content", [None, "{broken", "[]", "{}"])
def test_ledger_that_cannot_prove_the_thread_is_unregistered_keeps_the_policy(home, content):
    ledger = home / "ledger.json"
    ledger.unlink() if content is None else ledger.write_text(content, encoding="utf-8")
    kind, text = delegate(load=lambda: json.loads(ledger.read_text(encoding="utf-8")))
    assert kind == "deny" and ROLE_DENIED in text


@pytest.mark.parametrize("ledger", [
    {"conductors": {}, "executives": {"t3:mine": {}}},
    {"conductors": {}, "coordinators": {"t3:mine": {}}},
    {"conductors": {}, "settled": {"t3:mine": {}}},
    {"conductors": {"app": {}}},
    {"conductors": {"app": {"session": None, "seen": FRESH}}},
    {"conductors": {"app": "t3:lead"}},
    {"conductors": {"": {"session": "t3:mine", "seen": FRESH}}},
    {"conductors": {}, "settled": []},
    {"conductors": {}, "coordinators": False},
    {"conductors": {}, "executives": None},
    {"conductors": {}, "executives": ["t3:mine"]},
    {"conductors": {}, "settled": {"t3:mine": "retired"}},
])
def test_broken_registration_record_keeps_the_policy(ledger):
    kind, text = delegate(load=lambda: ledger)
    assert kind == "deny" and ROLE_DENIED in text


def test_t3_call_without_a_thread_id_keeps_the_policy():
    kind, text = delegate("")
    assert kind == "deny" and ROLE_DENIED in text


@pytest.mark.parametrize("model", ["claude-fable-5-2", " fable "])
def test_unregistered_session_still_needs_a_fable_grant(model):
    kind, text = delegate(target={"providerInstanceId": "claudeAgent", "model": model}, role="design")
    assert kind == "deny" and text


@pytest.mark.parametrize("target", [{}, {"providerInstanceId": "codex", "model": "  "}])
def test_unregistered_session_is_told_to_name_the_model(target):
    assert delegate(target=target) == ("deny", t3_tool_gate.MODEL_UNNAMED)


@pytest.mark.parametrize("role, target", [
    ("general", {"providerInstanceId": "claudeAgent", "model": "claude-opus-5-6"}),
    ("design", {"providerInstanceId": "codex", "model": "gpt-6.2-sol"}),
])
def test_normal_mode_role_rules_bind_a_lead_but_not_an_unregistered_session(home, role, target):
    use_mode(home, "normal")
    assert (delegate("mine", target, role)[0], delegate("lead", target, role)[0]) == ("allow", "deny")


def test_unregistered_session_may_start_any_native_agent(home):
    assert native(home, "mine") is None


@pytest.mark.parametrize("thread, payload, env", [
    *[(thread, {}, {}) for thread in REGISTERED],
    (WORKER, {}, {}),
    ("mine", {"agent_id": "a1"}, {}),
    ("mine", {}, {"CLAUDE_CONDUCTOR": "app"}),
    ("", {}, {}),
])
def test_native_policy_binds_registered_worker_and_unidentified_sessions(home, thread, payload, env):
    assert "native Claude is reserved" in native(home, thread, payload, **env)


@pytest.mark.parametrize("thread", ["", "mine", "lead"])
@pytest.mark.parametrize("content", [b"null\n", b"\xff\xfe\n"])
def test_native_policy_binds_when_the_transcript_is_damaged(home, thread, content):
    (home / "transcript.jsonl").write_bytes(content)
    refusal = native(home, thread, {"transcript_path": str(home / "transcript.jsonl")})
    assert "native Claude is reserved" in refusal


def test_native_policy_binds_when_the_ledger_is_unreadable(home):
    (home / "ledger.json").write_text("{broken", encoding="utf-8")
    assert "native Claude is reserved" in native(home, "mine")


@pytest.mark.parametrize("call, reason", [
    ({"description": "Build the parser", "model": "opus"}, None),
    ({"description": "Find the parser", "model": "haiku"}, None),
    ({"description": "Build the parser"}, agent_gate.MODEL_UNSET),
])
def test_unregistered_native_call_only_has_to_name_a_model(call, reason):
    assert agent_gate.decide(call, unregistered=True) == reason


def test_unregistered_native_fable_call_keeps_the_policy():
    call = dict(BUILDER, subagent_type="designer", model="fable")
    assert "native Claude is reserved" in agent_gate.decide(call, unregistered=True)
