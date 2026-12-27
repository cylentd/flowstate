"""The dispatch gates in `plans` routing mode. Run: python -m pytest shared/hooks/test_plan_gates.py -q"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT_ADAPTER = Path(HERE).parents[1] / "claude" / "hooks" / "agent-gate.py"
sys.path.insert(0, HERE)
import agent_gate  # noqa: E402
import t3_tool_gate  # noqa: E402
from worker_request_fixture import worker_request  # noqa: E402

NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
LEDGER = {"conductors": {"app": {"session": "t3:lead", "seen": NOW.isoformat()}}}
SOL, ASTRA = ("codex", "gpt-6.2-sol"), ("codex", "gpt-6.3-astra")
SONNET, OPUS = ("claudeAgent", "claude-sonnet-5-6"), ("claudeAgent", "claude-opus-5-6")
NEON = ("antigravity", "gemini-4-neon")


@pytest.fixture(autouse=True)
def plans(tmp_path, monkeypatch):
    """Plans mode on the shared default policy. Call it to mark plans low or out."""
    for name in ("HOME", "USERPROFILE", "FLOWSTATE_DIR"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv("AGENT_HOOK_WARN_LOG", str(tmp_path / "warns.jsonl"))
    monkeypatch.delenv("CLAUDE_CONDUCTOR", raising=False)
    (tmp_path / ".flowstate").mkdir()
    (tmp_path / ".flowstate" / "config.json").write_text('{"worker_routing_mode": "plans"}', encoding="utf-8")
    until = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

    def mark(**states):
        rows = {plan: {"state": state, "until": until} for plan, state in states.items()}
        (tmp_path / ".flowstate" / "plans.json").write_text(json.dumps(rows), encoding="utf-8")
    return mark


def delegate(role, route, thread="lead", *, task="Do it", effort=None, effort_key="reasoningEffort"):
    task, ledger = worker_request(task, LEDGER)
    provider, model = route
    target = {"providerInstanceId": provider, "model": model}
    if effort:
        target["options"] = {effort_key: effort}
    tool_input = {"role": role, "task": task, "target": target}
    call = {"tool_name": "mcp__t3-code__delegate_task", "tool_input": tool_input}
    return t3_tool_gate.decide(call, thread, lambda: ledger, lambda: "", NOW.date(), NOW)


@pytest.mark.parametrize("role, route", [
    ("implementation", SONNET), ("implementation", ASTRA), ("design", ASTRA), ("design", OPUS),
    ("review", NEON), ("review", ASTRA), ("review", OPUS),
])
def test_healthy_plans_allow_the_best_routes(role, route):
    options = dict(effort="medium", effort_key="thought_level") if route == NEON else {}
    assert delegate(role, route, **options) == ("allow", "")


def test_gemini_without_thought_level_names_the_fix():
    kind, text = delegate("review", NEON)
    assert kind == "deny" and "thought_level" in text and "medium" in text


def test_the_second_build_rank_is_best_once_claude_and_codex_are_out(plans):
    kind, text = delegate("implementation", NEON, effort="medium", effort_key="thought_level")
    assert (kind, "claude-sonnet-5-6" in text, "gpt-6.3-astra" in text) == ("warn", True, True)
    plans(claude="out", codex="out")
    assert delegate("implementation", NEON, effort="medium", effort_key="thought_level") == ("allow", "")


def test_off_list_route_on_a_healthy_plan_warns_and_names_the_preferred_one():
    for route in (OPUS, SOL):
        kind, text = delegate("implementation", route)
        assert kind == "warn" and "claude-sonnet-5-6" in text and "denied from" not in text


def test_low_plan_keeps_reviews_and_hands_off_builds(plans):
    plans(codex="low")
    kind, text = delegate("implementation", SOL)
    assert (kind, "claude-sonnet-5-6" in text) == ("deny", True)
    plans(codex="low", claude="out")
    kind, text = delegate("implementation", SOL)
    assert (kind, "gemini-4-neon" in text) == ("deny", True)
    assert delegate("review", ASTRA) == ("allow", "")


def test_plan_that_is_out_is_refused_for_every_role(plans):
    plans(codex="out")
    kind, text = delegate("review", ASTRA)
    assert kind == "deny" and "gemini-4-neon" in text


QUESTION = "Advisory opinion: the fix failed twice.\nRead only."


@pytest.mark.parametrize("role", ["research", "general"])
def test_low_codex_still_gives_one_advisory_opinion(plans, role):
    plans(codex="low")
    assert delegate(role, ASTRA, task=QUESTION, effort="medium") == ("allow", "")


@pytest.mark.parametrize("role, route, task, effort", [
    ("research", ASTRA, "Do it", "medium"), ("research", ASTRA, QUESTION, "high"),
    ("research", ASTRA, QUESTION, None), ("research", SOL, QUESTION, "medium"),
    ("implementation", ASTRA, QUESTION, "medium"),
])
def test_low_codex_stays_closed_to_anything_else(plans, role, route, task, effort):
    plans(codex="low")
    assert delegate(role, route, task=task, effort=effort)[0] == "deny"


def test_opinion_falls_back_to_opus_when_codex_is_out(plans):
    plans(codex="out")
    kind, text = delegate("research", ASTRA, task=QUESTION, effort="medium")
    assert (kind, "claude-opus-5-6" in text, "haiku" in text) == ("deny", True, False)


@pytest.mark.parametrize("claude", ["ok", "low"])
def test_opus_opinion_gets_no_advice_to_use_a_lookup_model(plans, claude):
    plans(codex="out", claude=claude)
    assert delegate("research", OPUS, task=QUESTION, effort="medium", effort_key="effort") == ("allow", "")


def test_fable_still_needs_a_grant():
    kind, text = delegate("design", ("claudeAgent", "claude-fable-5-2"))
    assert kind == "deny" and "Fable grant" in text


def test_unregistered_session_ignores_plan_state(plans):
    plans(codex="out")
    assert delegate("general", ASTRA, thread="mine") == ("allow", "")


BUILDER = {"subagent_type": "builder", "model": "sonnet", "description": "Build it", "prompt": "Build it"}
FABLE = {"subagent_type": "designer", "model": "fable", "description": "Design it", "prompt": "Design it"}
REVIEWER = {"subagent_type": "reviewer", "description": "Review it", "prompt": "Review it"}


@pytest.mark.parametrize("state, builder_ok, reviewer_ok", [
    ("ok", True, True), ("low", False, True), ("out", False, False),
])
def test_native_claude_agents_follow_the_claude_plan(plans, state, builder_ok, reviewer_ok):
    plans(claude=state)
    assert (agent_gate.decide(BUILDER) is None, agent_gate.decide(REVIEWER) is None) == (builder_ok, reviewer_ok)


def native(tool_input, thread="lead", **payload):
    """The Agent hook exactly as Claude Code runs it; '' when the call is allowed."""
    call = dict(payload, tool_name="Agent", tool_input=tool_input)
    done = subprocess.run([sys.executable, str(AGENT_ADAPTER)], input=json.dumps(call), capture_output=True, text=True,
                          encoding="utf-8", env=dict(os.environ, T3CODE_THREAD_ID=thread), check=True)
    return json.loads(done.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if done.stdout else ""


@pytest.mark.parametrize("thread, payload, denied", [
    ("lead", {}, False), ("thread:delegated-task:abc", {}, True), ("lead", {"agent_id": "child"}, True),
])
def test_only_the_parent_starts_native_agents(thread, payload, denied):
    assert ("only the parent delegates" in native(BUILDER, thread, **payload)) == denied


def test_worker_known_only_by_its_brief_may_not_start_native_agents(tmp_path):
    brief = {"type": "user", "message": {"content": "Act as the implementation sub-agent for this task."}}
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text(json.dumps(brief), encoding="utf-8")
    assert "only the parent delegates" in native(BUILDER, "mine", transcript_path=str(transcript))


def test_unexpected_error_in_the_plan_check_refuses_the_agent(monkeypatch):
    monkeypatch.setattr("worker_routing_hook.worker_routing.plan_note", Mock(side_effect=OSError("boom")))
    assert "routing-set" in agent_gate.decide(BUILDER)


@pytest.mark.parametrize("saved", [
    {"claude": {"state": "out", "until": "oops"}}, {"claude": {"state": "out"}}, {"claude": "out"}, ["claude"],
    {"claude": None},
])
def test_broken_plan_file_refuses_native_agents_and_names_the_file(tmp_path, saved):
    (tmp_path / ".flowstate" / "plans.json").write_text(json.dumps(saved), encoding="utf-8")
    assert "plans.json" in native(BUILDER) and "plans.json" in native(FABLE)


def test_fable_is_refused_when_the_native_gate_itself_fails():
    assert "Fable grant could not be verified" in native(dict(FABLE, subagent_type=5))


def test_native_generic_agent_still_has_to_name_a_model():
    assert agent_gate.decide({"description": "Build it", "prompt": "Build it"}) == agent_gate.MODEL_UNSET
