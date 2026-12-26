"""Tests for t3_tool_gate (plan 852 unit U4). Run: python -m pytest test_t3_tool_gate.py -q"""
import json
import os
import subprocess
import sys
from datetime import date, datetime, timedelta

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "skills"))
from flowstate.scripts.flowstate_core.conductor_registry import hand_off, register_coordinator  # noqa: E402
from t3_tool_gate import ENFORCE_FROM, decide  # noqa: E402

ADAPTER = os.path.join(HERE, "..", "..", "claude", "hooks", "t3-tool-gate.py")
BEFORE = ENFORCE_FROM - timedelta(days=1)
AFTER = ENFORCE_FROM
NOW_DT = datetime.fromisoformat("2026-11-30T00:00:00+00:00")  # fixed clock injected into decide
NOW = NOW_DT.isoformat()
OLD_SEEN = "2026-01-01T00:00:00+00:00"
WORKER_THREAD = "thread:delegated-task:abc"
T3_FIRST = "Act as the implementation sub-agent for this task.\nDo the thing."
LEAD_FIRST = "You are the Lead for agent-config."
DELEGATE_TOOLS = ["delegate_task", "t3_thread_launch", "create_threads"]


@pytest.fixture(autouse=True)
def warn_log(tmp_path, monkeypatch):
    path = tmp_path / "hook-warns.jsonl"
    monkeypatch.setenv("AGENT_HOOK_WARN_LOG", str(path))
    return path


def ledger(now=NOW):
    """Lead A handed off to B (B live, A settled); Lead C is live but stale; D is a coordinator."""
    data = {"conductors": {"agent-config": {"session": "t3:A", "seen": now, "root": "--david"[2:]},
                           "old-repo": {"session": "t3:C", "seen": OLD_SEEN}},
            "settled": {}, "coordinators": {}, "items": []}
    hand_off(data, "t3:A", "t3:B", "context full", now)
    with pytest.MonkeyPatch.context() as registration:
        registration.setenv("T3CODE_THREAD_ID", "D")
        register_coordinator(data, "t3:D", now)
    return data


def run(tool, tool_input, *, thread="", first=LEAD_FIRST, today=AFTER, payload=None, data=None, now=NOW_DT):
    payload = dict(payload or {}, tool_name=f"mcp__t3-code__{tool}", tool_input=tool_input)
    data = ledger() if data is None else data
    return decide(payload, thread, lambda: data, lambda: first, today, now)


@pytest.mark.parametrize("tool", DELEGATE_TOOLS)
def test_worker_delegate_is_denied_after_cutoff(tool):
    kind, text = run(tool, {}, thread=WORKER_THREAD, first=T3_FIRST)
    assert kind == "deny"
    assert "only the parent delegates" in text


def test_worker_delegate_only_warns_before_cutoff():
    kind, text = run("delegate_task", {}, thread=WORKER_THREAD, first=T3_FIRST, today=BEFORE)
    assert kind == "warn"
    assert text.startswith(f"Warning, denied from {ENFORCE_FROM.isoformat()}:")


def test_native_subagent_delegate_is_denied():
    kind, _ = run("t3_thread_launch", {}, thread="B-top-level", payload={"agent_id": "x"})
    assert kind == "deny"


@pytest.mark.parametrize("tool", ["delegate_task", "create_threads", "t3_thread_launch"])
def test_ea_cannot_dispatch_or_launch_without_a_matching_request(tool):
    data = ledger()
    data["executives"] = {"t3:ea": {"role": "ea", "seen": NOW}}

    kind, text = run(tool, {}, data=data, thread="ea")

    assert kind == "deny" and "Executive Assistant" in text


@pytest.mark.parametrize(("extras", "kind"), [
    ({}, "allow"), ({"projectId": "other"}, "deny"), ({"environmentId": "other"}, "deny"),
    ({"message": "Start work"}, "deny"), ({"attachments": ["file"]}, "deny"),
])
def test_ea_launch_matches_its_prepared_project_and_starts_idle(extras, kind):
    data = ledger()
    data["executives"] = {"t3:ea": {"role": "ea", "seen": NOW}}
    data["orchestrator_launches"] = {"id": dict(
        launch_request_id="request", status="prepared", by="t3:ea", authorized_by="message",
        environment_id="local", project_id="app")}
    launch = {"clientRequestId": "request", "environmentId": "local", "projectId": "app", **extras}

    assert run("t3_thread_launch", launch, data=data, thread="ea")[0] == kind


@pytest.mark.parametrize(("manager", "kind"), [("t3:ea", "allow"), ("t3:other", "deny")])
def test_ea_launches_a_rotation_only_for_its_own_orchestrator(monkeypatch, manager, kind):
    data = ledger()
    data["executives"] = {"t3:ea": {"role": "ea", "seen": NOW}}
    data["coordinators"]["t3:D"]["reports_to"] = manager
    data["coordinator_rotations"] = {"id": dict(launch_request_id="rotation", status="prepared",
                                               old="t3:D", project="app")}
    from flowstate.scripts.flowstate_core import portfolio
    monkeypatch.setattr(portfolio, "find", lambda _: dict(environmentId="local", projectId="app"))
    launch = {"clientRequestId": "rotation", "environmentId": "local", "projectId": "app"}

    assert run("t3_thread_launch", launch, data=data, thread="ea")[0] == kind


@pytest.mark.parametrize(("extras", "kind"), [
    ({}, "allow"), ({"projectId": "other"}, "deny"), ({"environmentId": "other"}, "deny"),
    ({"message": "Start"}, "deny"), ({"attachments": ["file"]}, "deny"),
    ({"delegatedFrom": "t3:ea"}, "deny"), ({"clientRequestId": "second-request"}, "deny"),
])
def test_ea_successor_launch_matches_prepared_row_and_starts_idle(extras, kind):
    data = ledger()
    data["executives"] = {"t3:ea": {"role": "ea", "seen": NOW}}
    data["ea_launches"] = {"id": dict(
        launch_request_id="ea-launch-1", status="prepared", predecessor="t3:ea",
        authorized_by="owner-msg", environment_id="local", project_id="app")}
    launch = {"clientRequestId": "ea-launch-1", "environmentId": "local", "projectId": "app", **extras}

    assert run("t3_thread_launch", launch, data=data, thread="ea")[0] == kind


@pytest.mark.parametrize("caller", ["D", "B", "outsider"])
def test_non_ea_cannot_launch_using_ea_prepared_row(caller):
    data = ledger()
    data["executives"] = {"t3:ea": {"role": "ea", "seen": NOW}}
    data["ea_launches"] = {"id": dict(
        launch_request_id="ea-launch-1", status="prepared", predecessor="t3:ea",
        authorized_by="owner-msg", environment_id="local", project_id="app")}
    launch = {"clientRequestId": "ea-launch-1", "environmentId": "local", "projectId": "app"}

    kind, text = run("t3_thread_launch", launch, data=data, thread=caller)
    assert kind == "deny" and "Executive Assistant" in text


@pytest.mark.parametrize(("row_patch", "caller_state"), [
    ({"authorized_by": ""}, "live"), ({"status": "registered"}, "live"),
    ({"status": "superseded"}, "live"), ({"predecessor": "t3:other-ea"}, "live"),
    ({}, "stale"), ({}, "retired"),
])
def test_ea_successor_launch_denies_invalid_row_or_caller(row_patch, caller_state):
    data = ledger()
    if caller_state == "retired":
        data["settled"]["t3:ea"] = {"role": "ea", "ea_successor": "t3:next"}
    else:
        data["executives"] = {"t3:ea": {"role": "ea", "seen": OLD_SEEN if caller_state == "stale" else NOW}}
    row = {"launch_request_id": "ea-launch-1", "status": "prepared", "predecessor": "t3:ea",
           "authorized_by": "owner-msg", "environment_id": "local", "project_id": "app", **row_patch}
    data["ea_launches"] = {"id": row}
    launch = {"clientRequestId": "ea-launch-1", "environmentId": "local", "projectId": "app"}

    assert run("t3_thread_launch", launch, data=data, thread="ea")[0] == "deny"


@pytest.mark.parametrize("tool", DELEGATE_TOOLS)
def test_delegated_thread_cannot_dispatch_without_the_brief_marker(tool):
    kind, text = run(tool, {}, thread=WORKER_THREAD)

    assert kind == "deny" and "only the parent delegates" in text


@pytest.mark.parametrize("role", ["ea", "orchestrator"])
def test_retired_portfolio_recipient_names_its_successor(role):
    data = ledger()
    data["settled"]["t3:old"] = {"role": role, "ea_successor" if role == "ea" else
                                "coordinator_successor": "t3:new"}

    kind, text = run("t3_thread_send", {"threadId": "old"}, data=data)

    assert kind == "deny" and "t3:new" in text


def test_stale_ea_send_redirects_to_portfolio():
    data = ledger()
    data["executives"] = {"t3:ea": {"role": "ea", "seen": OLD_SEEN}}

    kind, text = run("t3_thread_send", {"threadId": "ea"}, data=data)

    assert kind == "deny" and "flowstate.py portfolio" in text


@pytest.mark.parametrize("thread,first", [("B", LEAD_FIRST), ("D", LEAD_FIRST), ("", LEAD_FIRST),
                                          ("B", T3_FIRST), ("D", T3_FIRST)])
def test_lead_or_coordinator_delegate_is_allowed(thread, first):
    assert run("delegate_task", {}, thread=thread, first=first) == ("allow", "")


def test_send_to_succeeded_registration_is_denied_naming_the_successor():
    kind, text = run("t3_thread_send", {"threadId": "A"})
    assert kind == "deny"
    assert "t3:B" in text and "agent-config" in text


def test_send_to_stale_registration_is_denied():
    kind, text = run("t3_thread_send", {"threadId": "C"})
    assert kind == "deny"
    assert "stale" in text and "old-repo" in text


def test_send_to_stale_coordinator_is_denied():
    data = ledger()
    data["coordinators"]["t3:D"]["seen"] = OLD_SEEN
    kind, text = run("t3_thread_send", {"threadId": "D"}, data=data)
    assert kind == "deny" and "stale" in text


@pytest.mark.parametrize("target,scope,unregistered", [("A", "agent-config", None),
                                                       ("A", "agent-config", "agent-config"),
                                                       ("C", "old-repo", None)])
def test_retired_send_text_names_lead_for(target, scope, unregistered):
    data = ledger()
    data["conductors"].pop(unregistered, None)

    kind, text = run("t3_thread_send", {"threadId": target}, data=data)

    assert kind == "deny"
    assert f"lead-for --repo {scope}`" in text


def test_retired_send_text_says_where_a_running_task_reports():
    _, text = run("t3_thread_send", {"threadId": "A"})

    assert "attempt-deliver" in text and "running task" in text


def test_stale_coordinator_send_text_names_coordinator_for():
    data = ledger()
    data["coordinators"]["t3:D"]["seen"] = OLD_SEEN
    _, text = run("t3_thread_send", {"threadId": "D"}, data=data)
    assert "orchestrator-for --repo" in text


@pytest.mark.parametrize("target", ["B", "D", "not-in-ledger"])
def test_send_to_live_or_unknown_target_passes(target):
    assert run("t3_thread_send", {"threadId": target}) == ("allow", "")


def test_send_deny_applies_to_a_worker_too_and_warns_before_cutoff():
    kind, _ = run("t3_thread_send", {"threadId": "A"}, thread=WORKER_THREAD, first=T3_FIRST, today=BEFORE)
    assert kind == "warn"


def test_other_tools_pass():
    assert run("t3_thread_read", {"threadId": "A"}, thread=WORKER_THREAD, first=T3_FIRST) == ("allow", "")


def test_enforce_date_is_pinned():
    assert ENFORCE_FROM == date(2026, 12, 7)


def test_unreadable_ledger_allows_a_send():
    def broken():
        raise OSError("no ledger")
    payload = {"tool_name": "mcp__t3-code__t3_thread_send", "tool_input": {"threadId": "A"}}
    assert decide(payload, "", broken, lambda: LEAD_FIRST, AFTER) == ("allow", "")


def test_staleness_does_not_depend_on_the_wall_date():
    far = datetime.fromisoformat("2031-06-01T00:00:00+00:00")
    data = ledger(far.isoformat())
    for target in ("B", "D"):
        assert run("t3_thread_send", {"threadId": target}, data=data, now=far) == ("allow", "")
    kind, text = run("t3_thread_send", {"threadId": "C"}, data=data, now=far)
    assert kind == "deny" and "stale" in text


CLAUDE_TARGET = {"providerInstanceId": "claudeAgent", "model": "claude-sonnet-5-5"}
CODEX_TARGET = {"providerInstanceId": "codex", "model": "gpt-6.2-sol"}


def delegate(role, target, task="Do the thing.", **kw):
    tool_input = {"title": "t", "mode": "async", "target": target, "task": task}
    if role is not None:
        tool_input["role"] = role
    return run("delegate_task", tool_input, **kw)


@pytest.mark.parametrize("role", ["test", "research", "general"])
@pytest.mark.parametrize("today", [BEFORE, AFTER])
def test_claude_target_for_routine_role_is_denied_even_before_cutoff(role, today):
    kind, text = delegate(role, CLAUDE_TARGET, today=today)
    assert kind == "deny"
    assert "gpt-6.2-sol" in text and "gpt-6-luna" in text and "Fallback:" in text


def test_claude_model_prefix_alone_is_denied():
    kind, _ = delegate("test", {"providerInstanceId": "other", "model": "claude-opus-5-5"})
    assert kind == "deny"


@pytest.mark.parametrize("model", [None, "sonnet-5-5"])
def test_another_claude_instance_is_denied_without_a_claude_model_prefix(model):
    kind, text = delegate("test", {"providerInstanceId": "claudeCredits", "model": model})
    assert kind == "deny" and "Fallback:" in text


@pytest.mark.parametrize("model", ["claude-haiku-5-5", "claude-sonnet-5-5"])
def test_implementation_allows_haiku_and_sonnet_without_fallback(model):
    assert delegate("implementation", dict(CLAUDE_TARGET, model=model)) == ("allow", "")


@pytest.mark.parametrize("model", ["claude-opus-5-5", "claude-fable-5-2", "", None])
def test_other_claude_models_cannot_take_implementation_without_fallback(model):
    kind, text = delegate("implementation", dict(CLAUDE_TARGET, model=model))
    assert kind == "deny"
    assert "claude-sonnet-5-5" in text and "claude-haiku-5-5" in text


@pytest.mark.parametrize("reason", [
    "repeated-failure: Earlier fixes left the stale retry reproducible.",
    "cross-boundary: Reconnect and persistence disagree on which revision owns the write.",
])
def test_opus_can_implement_a_bounded_hard_slice_with_independent_review(reason):
    task = f"Hard slice: {reason}\nIndependent review: Codex Astra reviews the authored retry diff."
    target = dict(CLAUDE_TARGET, model="claude-opus-5-5")
    assert delegate("implementation", target, task=task) == ("allow", "")


@pytest.mark.parametrize("task", [
    "Hard slice: cross-boundary: Fix the reconnect write.",
    "Hard slice: routine: Rename the key.\nIndependent review: Codex Astra reviews the diff.",
    "Hard slice: repeated-failure:   \nIndependent review: Codex Astra reviews the diff.",
    "Hard slice: cross-boundary: Fix the reconnect write.\nIndependent review:   ",
])
def test_opus_hard_slice_requires_both_qualifying_reason_and_review_plan(task):
    target = dict(CLAUDE_TARGET, model="claude-opus-5-5")
    kind, reason = delegate("implementation", target, task=task)
    assert (kind, "Hard slice:" in reason, "Independent review:" in reason) == ("deny", True, True)


@pytest.mark.parametrize("role, model", [
    ("implementation", "claude-fable-5-2"), ("test", "claude-opus-5-5"),
    ("research", "claude-opus-5-5"), ("general", "claude-opus-5-5"),
])
def test_hard_slice_does_not_override_other_model_or_fallback_role_limits(role, model):
    task = ("Fallback: a1\nHard slice: cross-boundary: Fix the reconnect write.\n"
            "Independent review: Codex Astra reviews the diff.")
    kind, _ = delegate(role, dict(CLAUDE_TARGET, model=model), task=task)
    assert kind == "deny"


@pytest.mark.parametrize("role", ["implementation", "test", "research", "general", "review", None])
def test_codex_target_is_allowed(role):
    assert delegate(role, CODEX_TARGET) == ("allow", "")


@pytest.mark.parametrize("today", [BEFORE, AFTER])
def test_normal_sol_design_dispatch_is_denied_immediately(today):
    assert delegate("design", CODEX_TARGET, today=today) == (
        "deny", "Sol is unavailable for visual work. Select a design model in shared/model-routing.md.")


@pytest.mark.parametrize("target", [
    {"providerInstanceId": "codex", "model": "gpt-6.3-astra"}, CLAUDE_TARGET,
    {"providerInstanceId": "claudeAgent", "model": "claude-opus-5-5"},
])
def test_normal_design_dispatch_allows_eligible_target(target):
    assert delegate("design", target) == ("allow", "")


@pytest.mark.parametrize("model", ["claude-fable-5-2", "CLAUDE-FABLE-5-2", " fable ",
                                   "claude-fable-5-2[1m]", "claude-fable-5-2-20261201"])
def test_normal_t3_fable_requires_grant_before_rollout(tmp_path, monkeypatch, model):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    target = dict(CLAUDE_TARGET, model=model)
    kind, reason = delegate("design", target, "Worker attempt: worker", today=BEFORE)
    assert kind == "deny"
    assert "Fable grant" in reason


@pytest.mark.parametrize("tool", ["t3_thread_launch", "create_threads"])
def test_fable_target_on_parent_session_launch_does_not_require_worker_grant(tool):
    target = dict(CLAUDE_TARGET, model="claude-fable-5-2")
    assert run(tool, {"target": target}) == ("allow", "")


def test_fable_delegate_fails_closed_when_worker_classification_fails(monkeypatch):
    from unittest.mock import Mock
    monkeypatch.setattr("t3_tool_gate.may_not_delegate", Mock(side_effect=OSError("unreadable transcript")))
    target = dict(CLAUDE_TARGET, model="claude-fable-5-2")
    assert delegate("design", target) == ("deny", "The Fable grant could not be verified. Queue the stage.")


@pytest.mark.parametrize("role", ["design", "review", None])
def test_claude_target_for_other_or_missing_role_is_allowed(role):
    assert delegate(role, CLAUDE_TARGET) == ("allow", "")


@pytest.mark.parametrize("task", ["Fallback: attempt-7\nDo it", "intro. fallback: a1", "FALLBACK: x"])
def test_fallback_marker_in_task_allows_claude_target(task):
    assert delegate("test", CLAUDE_TARGET, task=task) == ("allow", "")


@pytest.mark.parametrize("model", ["claude-haiku-5-5", "claude-sonnet-5-5"])
def test_fallback_to_haiku_or_sonnet_is_allowed(model):
    target = {"providerInstanceId": "claudeAgent", "model": model}
    assert delegate("test", target, task="Fallback: a1") == ("allow", "")


@pytest.mark.parametrize("model", ["claude-opus-5-5", "claude-fable-5-2", "", None])
def test_fallback_to_opus_fable_or_unnamed_model_is_denied(model):
    target = {"providerInstanceId": "claudeAgent", "model": model}
    kind, text = delegate("implementation", target, task="Fallback: a1")
    assert kind == "deny"
    assert "claude-haiku-5-5" in text and "claude-sonnet-5-5" in text


def test_claude_routine_denial_is_logged(warn_log):
    delegate("test", CLAUDE_TARGET, payload={"session_id": "lead-1"}, thread="B")
    event, = map(json.loads, warn_log.read_text(encoding="utf-8").splitlines())
    event.pop("ts")
    assert event == {"hook": "t3_tool_gate", "mode": "block", "rule": "claude_routine_worker",
                     "session": "B", "excerpt": "test"}


def test_nested_dispatch_wins_over_routing_rule():
    kind, text = delegate("test", CLAUDE_TARGET, thread=WORKER_THREAD, first=T3_FIRST)
    assert kind == "deny" and "only the parent delegates" in text


@pytest.mark.parametrize("tool", ["t3_thread_launch", "create_threads"])
def test_routing_rule_covers_only_delegate_task(tool):
    assert run(tool, {"role": "test", "target": CLAUDE_TARGET}) == ("allow", "")


def adapter(tmp_path, payload, today):
    (tmp_path / "ledger.json").write_text(json.dumps(ledger()), encoding="utf-8")
    env = dict(os.environ, FLOWSTATE_DIR=str(tmp_path), T3_TOOL_GATE_TODAY=today.isoformat())
    env.pop("T3CODE_THREAD_ID", None)
    done = subprocess.run([sys.executable, ADAPTER], input=json.dumps(payload), capture_output=True,
                          text=True, encoding="utf-8", env=env, check=True)
    return json.loads(done.stdout) if done.stdout.strip() else None


def test_adapter_denies_a_send_to_a_succeeded_thread_from_the_ledger_file(tmp_path):
    payload = {"tool_name": "mcp__t3-code__t3_thread_send", "tool_input": {"threadId": "A"}}
    out = adapter(tmp_path, payload, AFTER)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert "t3:B" in out["permissionDecisionReason"]


def test_adapter_warns_before_the_cutoff(tmp_path):
    payload = {"tool_name": "mcp__t3-code__t3_thread_send", "tool_input": {"threadId": "A"}}
    result = adapter(tmp_path, payload, BEFORE)
    assert "permissionDecision" not in result["hookSpecificOutput"]
    assert "t3:B" in result["systemMessage"]


def test_adapter_is_silent_for_other_tools(tmp_path):
    assert adapter(tmp_path, {"tool_name": "Bash", "tool_input": {"command": "ls"}}, AFTER) is None


@pytest.mark.parametrize("today,mode", [(BEFORE, "warn"), (AFTER, "block")])
def test_logs_rejected_send_target(warn_log, today, mode):
    run("t3_thread_send", {"threadId": "A"}, today=today, payload={"session_id": "send-session"})

    assert warn_log.exists(), "the hook did not create its warning log"
    event, = map(json.loads, warn_log.read_text(encoding="utf-8").splitlines())
    event.pop("ts")
    assert event == {"hook": "t3_tool_gate", "mode": mode, "rule": "inactive_thread_send",
                     "session": "send-session", "excerpt": "A"}


def test_logs_nested_dispatch_with_thread_id_ahead_of_session_id(warn_log):
    run("delegate_task", {}, thread=WORKER_THREAD, first=T3_FIRST, payload={"session_id": "other"})

    assert warn_log.exists(), "the hook did not create its warning log"
    event, = map(json.loads, warn_log.read_text(encoding="utf-8").splitlines())
    event.pop("ts")
    assert event == {"hook": "t3_tool_gate", "mode": "block", "rule": "nested_dispatch",
                     "session": WORKER_THREAD, "excerpt": "delegate_task"}


def test_allowed_thread_send_does_not_log(warn_log):
    assert run("t3_thread_send", {"threadId": "B"}) == ("allow", "")
    assert not warn_log.exists()


@pytest.mark.parametrize("today", [BEFORE, AFTER])
def test_adapter_decision_survives_an_unwritable_log(warn_log, monkeypatch, today):
    payload = {"tool_name": "mcp__t3-code__t3_thread_send", "tool_input": {"threadId": "A"}}
    expected = adapter(warn_log.parent, payload, today)
    assert warn_log.is_file()
    monkeypatch.setenv("AGENT_HOOK_WARN_LOG", str(warn_log.parent))

    assert adapter(warn_log.parent, payload, today) == expected
