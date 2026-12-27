"""The dispatch gates honor an `Owner named model:` line. Run: python -m pytest shared/hooks/test_owner_named_gates.py -q"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent_gate  # noqa: E402
import t3_tool_gate  # noqa: E402
from worker_request_fixture import worker_request  # noqa: E402

NOW = datetime(2026, 12, 25, 12, tzinfo=timezone.utc)
LEDGER = {"conductors": {"app": {"session": "t3:lead", "seen": NOW.isoformat()}}}
SOL, LUNA = ("codex", "gpt-6.2-sol"), ("codex", "gpt-6-luna")
SONNET, OPUS = ("claudeAgent", "claude-sonnet-5-6"), ("claudeAgent", "claude-opus-5-6")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """A temporary home. Call it with a worker routing mode and any plan states."""
    for name in ("HOME", "USERPROFILE", "FLOWSTATE_DIR"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv("AGENT_HOOK_WARN_LOG", str(tmp_path / "warns.jsonl"))
    monkeypatch.delenv("CLAUDE_CONDUCTOR", raising=False)
    (tmp_path / ".flowstate").mkdir()
    until = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

    def use(mode, **states):
        (tmp_path / ".flowstate/config.json").write_text(
            json.dumps({"worker_routing_mode": mode}), encoding="utf-8")
        rows = {plan: {"state": state, "until": until} for plan, state in states.items()}
        (tmp_path / ".flowstate/plans.json").write_text(json.dumps(rows), encoding="utf-8")
    return use


def marked(text, name):
    return f"{line(name)}\n{text}"


def line(name, task=17):
    return f"Owner named model: {name}; task #{task}; Owner message in thread t-1, 2026-12-25"


def delegate(role, route, task, thread="lead", ledger=LEDGER):
    if ledger is LEDGER:
        task, ledger = worker_request(task, ledger)
    elif "check" in ledger.get("attempts", {}):
        task, ledger = worker_request(task, ledger, "check")
    provider, model = route
    tool_input = {"role": role, "task": task, "target": {"providerInstanceId": provider, "model": model}}
    call = {"tool_name": "mcp__t3-code__delegate_task", "tool_input": tool_input}
    return t3_tool_gate.decide(call, thread, lambda: ledger, lambda: "", NOW.date(), NOW)


T3_REFUSALS = [
    pytest.param("normal", {}, "research", SONNET, id="routine-role-on-claude"),
    pytest.param("normal", {}, "implementation", OPUS, id="opus-build-without-evidence"),
    pytest.param("normal", {}, "design", SOL, id="sol-design"),
    pytest.param("budget", {}, "research", LUNA, id="budget-routes"),
    pytest.param("plans", {"codex": "low"}, "implementation", SOL, id="low-plan"),
]


@pytest.mark.parametrize("mode, states, role, route", T3_REFUSALS)
def test_unmarked_t3_dispatch_is_still_refused(home, mode, states, role, route):
    home(mode, **states)
    assert delegate(role, route, "Do it")[0] == "deny"


@pytest.mark.parametrize("mode, states, role, route", T3_REFUSALS)
def test_t3_dispatch_marked_with_its_model_passes(home, mode, states, role, route):
    home(mode, **states)
    assert delegate(role, route, marked("Do it", route[1])) == ("allow", "")


@pytest.mark.parametrize("name, route", [("claude", SONNET), ("codex", SOL)])
def test_t3_dispatch_marked_with_its_vendor_passes(home, name, route):
    home("budget")
    assert delegate("research", route, marked("Do it", name)) == ("allow", "")


@pytest.mark.parametrize("text", [
    "Owner named model: gpt-6-luna; task #17; Owner message in thread t-1",
    "Owner named model: codex; task #17; Owner message in thread t-1",
    "Owner named model: claude-sonnet-5-6; task #17",
    "Owner named model: claude-sonnet-5-6; Owner message in thread t-1",
    "The Owner named model: claude-sonnet-5-6; task #17; Owner message in thread t-1",
], ids=["other-model", "other-vendor", "no-source", "no-task", "not-its-own-line"])
def test_marker_that_does_not_name_this_dispatch_changes_nothing(home, text):
    home("budget")
    assert delegate("research", SONNET, f"{text}\nDo it")[0] == "deny"


def test_marked_dispatch_on_an_out_plan_is_still_refused(home):
    home("plans", codex="out")
    kind, text = delegate("implementation", SOL, marked("Do it", SOL[1]))
    assert (kind, "codex is out" in text) == ("deny", True)


def test_marked_dispatch_from_a_worker_is_still_refused(home):
    home("normal")
    kind, text = delegate("research", SONNET, marked("Do it", SONNET[1]), thread="thread:delegated-task:abc")
    assert (kind, "only the parent delegates" in text) == ("deny", True)


def test_marked_fable_without_an_attempt_grant_is_still_refused(home):
    home("normal")
    kind, text = delegate("design", ("claudeAgent", "claude-fable-5-2"), marked("Do it", "claude-fable-5-2"))
    assert (kind, "Fable grant" in text) == ("deny", True)


def agent(model, description, subagent_type="general-purpose", prompt="Do it"):
    return {"subagent_type": subagent_type, "model": model, "description": description, "prompt": prompt}


AGENT_REFUSALS = [
    pytest.param("normal", {}, agent("opus", "Port the rig"), id="opus-generic-build"),
    pytest.param("normal", {}, agent("opus", "[routine] Port the rig"), id="routine-tier"),
    pytest.param("reserve", {}, agent("sonnet", "Port the rig", "builder"), id="reserve-native"),
    pytest.param("budget", {}, agent("sonnet", "Port the rig", "builder"), id="budget-native"),
    pytest.param("plans", {"claude": "low"}, agent("sonnet", "Port the rig", "builder"), id="low-plan"),
]


@pytest.mark.parametrize("mode, states, call", AGENT_REFUSALS)
def test_unmarked_agent_call_is_still_refused(home, mode, states, call):
    home(mode, **states)
    assert agent_gate.decide(call)


@pytest.mark.parametrize("mode, states, call", AGENT_REFUSALS)
def test_agent_call_marked_with_its_model_passes(home, mode, states, call):
    home(mode, **states)
    assert agent_gate.decide(dict(call, prompt=marked(call["prompt"], call["model"]))) is None


def test_marked_agent_call_takes_the_full_id_of_its_alias(home):
    home("reserve")
    call = agent("sonnet", "Port the rig", "builder", marked("Do it", "claude-sonnet-5-6"))
    assert agent_gate.decide(call) is None


@pytest.mark.parametrize("states, kwargs, reason", [
    ({"claude": "out"}, {}, "claude is out"), ({}, {"nested": True}, "only the parent delegates"),
])
def test_marked_agent_call_keeps_the_out_plan_and_nesting_refusals(home, states, kwargs, reason):
    home("plans", **states)
    call = agent("sonnet", "Port the rig", "builder", marked("Do it", "sonnet"))
    assert reason in agent_gate.decide(call, **kwargs)


def test_marker_does_not_apply_to_a_fork_that_ignores_its_model(home):
    home("reserve")
    assert agent_gate.decide(agent("sonnet", "Port the rig", "fork", marked("Do it", "sonnet")))


@pytest.mark.parametrize("task", [
    f"Do it\n{line(SONNET[1])}",
    f"```\n{line(SONNET[1])}\n```\nDo it",
    f"> {line(SONNET[1])}\nDo it",
    f"    {line(SONNET[1])}\nDo it",
], ids=["lower-in-text", "fenced", "quoted", "indented"])
def test_marker_that_is_not_the_first_line_is_ignored(home, task):
    home("budget")
    assert delegate("research", SONNET, task)[0] == "deny"


def test_marker_after_blank_lines_is_still_the_first_line(home):
    home("budget")
    assert delegate("research", SONNET, "\n \n" + marked("Do it", SONNET[1])) == ("allow", "")


def receipt(kind, provider, **fields):
    return dict(task="17", kind=kind, provider=provider, outcome="open", **fields)


def with_attempts(**rows):
    return dict(LEDGER, attempts=rows)


def test_marker_for_another_task_than_the_receipt_is_refused(home):
    home("budget")
    ledger = with_attempts(unit=receipt("build", "claude"))
    task = f"{line(SONNET[1], task=99)}\nWorker attempt: unit"

    kind, text = delegate("research", SONNET, task, ledger=ledger)

    assert (kind, "task #99" in text) == ("deny", True)


REVIEW_TASK = "Worker attempt: check\nReview it"


@pytest.mark.parametrize("mode", ["normal", "budget", "reserve", "plans"])
@pytest.mark.parametrize("rows", [
    {},
    {"check": receipt("review", "claude")},
    {"check": receipt("review", "claude", builder_attempt="built"), "built": receipt("build", "claude")},
], ids=["no-receipt", "no-builder", "same-vendor"])
def test_marked_review_without_another_vendors_builder_is_refused(home, mode, rows):
    home(mode)
    task = marked(REVIEW_TASK, SONNET[1])

    kind, text = delegate("review", SONNET, task, ledger=with_attempts(**rows))

    assert (kind, "builder attempt" in text) == ("deny", True)


def test_marked_review_of_another_vendors_build_passes(home):
    home("budget")
    ledger = with_attempts(check=receipt("review", "claude", builder_attempt="built"),
                           built=receipt("build", "codex"))

    assert delegate("review", SONNET, marked(REVIEW_TASK, SONNET[1]), ledger=ledger) == ("allow", "")


@pytest.mark.parametrize("provider", ["", "claude_work"], ids=["no-provider", "unknown-instance"])
def test_marked_review_with_an_unknown_vendor_is_refused(home, provider):
    home("budget")
    ledger = with_attempts(check=receipt("review", "claude", builder_attempt="built"),
                           built=receipt("build", "codex"))
    task = marked(REVIEW_TASK, SOL[1])

    assert delegate("review", (provider, SOL[1]), task, ledger=ledger)[0] == "deny"


def test_vendor_marker_with_an_empty_model_is_refused(home):
    home("budget")
    assert delegate("research", ("claudeAgent", ""), marked("Do it", "claude"))[0] == "deny"


def test_vendor_marker_on_an_agent_call_with_no_model_is_refused(home):
    home("reserve")
    assert agent_gate.decide(agent("", "Port the rig", "builder", marked("Do it", "claude")))


@pytest.mark.parametrize("subagent_type, description", [
    ("reviewer", "Check the branch"), ("general-purpose", "Review the branch"),
])
@pytest.mark.parametrize("mode", ["normal", "reserve", "budget", "plans"])
def test_marked_native_review_without_a_builder_is_refused(home, mode, subagent_type, description):
    home(mode)
    call = agent("sonnet", description, subagent_type, marked("Do it", "sonnet"))

    assert "builder attempt" in (agent_gate.decide(call) or "")


def test_marked_native_review_of_a_codex_build_passes(home, tmp_path):
    home("reserve")
    ledger = with_attempts(check=receipt("review", "claude", builder_attempt="built"),
                           built=receipt("build", "codex"))
    (tmp_path / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    call = agent("sonnet", "Review the branch", "reviewer", marked(REVIEW_TASK, "sonnet"))

    assert agent_gate.decide(call) is None


@pytest.mark.parametrize("mode", ["normal", "budget", "reserve", "plans"])
def test_marked_native_dispatch_from_a_worker_is_refused(home, mode):
    home(mode)
    call = agent("opus", "Port the rig", prompt=marked("Do it", "opus"))

    assert "only the parent delegates" in (agent_gate.decide(call, nested=True) or "")


@pytest.mark.parametrize("description", ["Independent review", "[routine] Second audit of the branch"])
def test_marked_native_review_is_recognized_past_the_first_word(home, description):
    home("reserve")
    call = agent("opus", description, prompt=marked("Review the Claude build", "opus"))

    assert "builder attempt" in (agent_gate.decide(call) or "")


def test_marker_beside_an_unknown_attempt_is_refused(home):
    home("normal")
    task = f"{line(OPUS[1], task=99)}\nWorker attempt: typo"
    ledger = with_attempts(unit=receipt("build", "claude"))

    kind, text = delegate("implementation", OPUS, task, ledger=ledger)

    assert (kind, "no attempt typo" in text) == ("deny", True)
