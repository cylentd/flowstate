"""#2237: claude-credits is its own plan and the same builder as claude."""
import sys
from datetime import datetime, timedelta, timezone

import pytest
from _fresh_helpers import FLOWSTATE

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate_core import attempt_usage, model_fallback, plan_routing, resume_state, route_verification  # noqa: E402

NOW = datetime(2026, 12, 23, 8, tzinfo=timezone.utc)
CREDITS = "claudeCredits/claude-sonnet-5-6"
SONNET, OPUS = "claudeAgent/claude-sonnet-5-6", "claudeAgent/claude-opus-5-6"
ASTRA, NEON = "codex/gpt-6.3-astra", "antigravity/gemini-4-neon"
ERROR = "API Error: 400 Credit balance is too low"
POLICY = {
    "taper_percent": 15, "taper_jobs": ["review"],
    "plans": {"claude": {"instances": ["claudeAgent", "claudeLead"]},
              "claude-credits": {"instances": ["claudeCredits"]},
              "codex": {"instances": ["codex"]},
              "gemini": {"instances": ["antigravity"]}},
    "jobs": {"build": [[CREDITS], [SONNET]], "review": [[CREDITS], [OPUS], [ASTRA], [NEON]]},
}


def states(home, now=NOW):
    return {name: plan.state for name, plan in plan_routing.statuses(POLICY, home, now).items()}


def row(provider, stage="build"):
    return dict(task="7", stage=stage, kind=stage, provider=provider, model="claude-sonnet-5-6",
                expected=dict(repo="r", scope="alpha"))


def fallback(home, provider, error=ERROR):
    return plan_routing.fallback(POLICY, home, {"a1": row(provider)}, "a1", error, None, NOW)


@pytest.mark.parametrize("builder", ["claude", "claudeAgent", "claudeLead", "claudeCredits", "claude-credits"])
def test_no_claude_plan_reviews_work_built_by_claude(tmp_path, builder):
    plans = plan_routing.statuses(POLICY, tmp_path, NOW)
    assert plan_routing.pick(POLICY, plans, "review", builder=builder) == [ASTRA]


@pytest.mark.parametrize("builder", ["claudeCredits", "claudeLead"])
def test_review_fallback_knows_the_instance_is_a_claude_builder(builder):
    rows = {"a1": row("claudeAgent", "review")}
    result = model_fallback.decide(rows, "a1", "usage limit", builder)
    assert (result["action"], result.get("provider")) == ("switch", "codex")


def test_low_credit_balance_is_a_limit_error_for_the_credits_instance():
    plan = POLICY["plans"]["claude-credits"]
    assert model_fallback.is_limit_error("Credit balance is too low", "claudeCredits", plan)


@pytest.mark.parametrize("error, expected", [
    ("Credit balance is too low", ("not-limit", None, None)),
    ("HTTP 400: Credit balance is too low", ("switch", "http-400", None)),
])
def test_the_credit_text_from_codex_is_handled_as_any_other_error(tmp_path, error, expected):
    result = fallback(tmp_path, "codex", error)
    assert (result["action"], result.get("cause"), result.get("note")) == expected
    assert states(tmp_path)["codex"] == "ok"


@pytest.mark.parametrize("failed, target, limited, exhausted", [
    ("claudeCredits", "claude", "claudeCredits", False),
    ("claudeCredits", "claude", "claudeAgent", True),
    ("claudeAgent", "claudeCredits", "claudeCredits", True),
    ("claudeAgent", "claudeCredits", "claude-credits", True),
])
def test_a_fallback_is_used_up_only_when_its_own_instance_hits_a_limit(failed, target, limited, exhausted):
    switched = dict(row(failed), outcome="limit", switched_to=dict(provider=target, model="claude-sonnet-5-6"))
    data = dict(attempts={"a1": switched, "a2": dict(row(limited), outcome="limit")})
    record = dict(item_id=7, checkpoint="build", scope="alpha")
    assert resume_state.fallback_exhausted(data, record) is exhausted


@pytest.mark.parametrize("provider", ["claudeCredits", "claude-credits"])
def test_low_credit_balance_needs_the_credits_plan_to_list_the_instance(provider):
    plan = {"instances": ["claudeLead"]}
    assert not model_fallback.is_limit_error("Credit balance is too low", provider, plan)


@pytest.mark.parametrize("provider", ["claudeCredits", "claude-credits"])
def test_low_credit_balance_marks_only_the_credits_plan_for_one_day(tmp_path, provider):
    result = fallback(tmp_path, provider)
    assert (result["action"], result["providerInstanceId"]) == ("switch", "claudeAgent")
    before = states(tmp_path, NOW + timedelta(days=1, seconds=-1))
    assert (before["claude-credits"], before["claude"]) == ("out", "ok")
    assert states(tmp_path, NOW + timedelta(days=1))["claude-credits"] == "ok"


def test_a_repeat_credit_error_after_the_day_marks_the_plan_out_again(tmp_path):
    fallback(tmp_path, "claudeCredits")
    again = NOW + timedelta(days=1)
    plan_routing.fallback(POLICY, tmp_path, {"a2": row("claudeCredits")}, "a2", ERROR, None, again)
    assert states(tmp_path, again + timedelta(days=1, seconds=-1))["claude-credits"] == "out"
    assert states(tmp_path, again + timedelta(days=1))["claude-credits"] == "ok"


def without_credits_plan(claude_instances):
    plans = {name: plan for name, plan in POLICY["plans"].items() if name != "claude-credits"}
    plans["claude"] = {"instances": claude_instances}
    return dict(POLICY, plans=plans, jobs={"build": [[SONNET], [ASTRA]]})


@pytest.mark.parametrize("policy, provider", [
    (POLICY, "claudeAgent"),
    (without_credits_plan(["claudeAgent", "claudeLead"]), "claudeAgent"),
    (without_credits_plan(["claudeAgent", "claudeCredits"]), "claudeCredits"),
    (without_credits_plan(["claudeAgent", "claudeCredits"]), "claude-credits"),
])
def test_low_credit_balance_outside_the_credits_plan_is_not_a_limit(tmp_path, policy, provider):
    result = plan_routing.fallback(policy, tmp_path, {"a1": row(provider)}, "a1", ERROR, None, NOW)
    assert result == {"action": "not-limit"}
    assert {plan.state for plan in plan_routing.statuses(policy, tmp_path, NOW).values()} == {"ok"}


def test_low_credit_balance_without_plans_is_not_a_limit():
    assert model_fallback.decide({"a1": row("claudeAgent")}, "a1", ERROR) == {"action": "not-limit"}


def test_low_credit_balance_says_what_to_check_first(tmp_path):
    note = fallback(tmp_path, "claudeCredits")["note"]
    assert "CLAUDE_CODE_ENTRYPOINT=sdk-ts" in note and "CLAUDE_AGENT_SDK_CLIENT_APP=t3-code" in note
    assert "plan-set claude-credits ok" in note
    why = plan_routing.statuses(POLICY, tmp_path, NOW)["claude-credits"].why
    assert why == f"until {plan_routing.local(NOW + timedelta(days=1))}"


def test_an_operator_ok_reopens_the_credits_plan(tmp_path):
    fallback(tmp_path, "claudeCredits")
    plan_routing.mark(tmp_path, "claude-credits", "ok", until=NOW + timedelta(hours=5), now=NOW)
    assert states(tmp_path, NOW)["claude-credits"] == "ok"


@pytest.mark.parametrize("provider", ["claudeCredits", "claudeLead"])
def test_start_receipt_keeps_the_dispatched_claude_instance(provider):
    assert route_verification.receipt_route(provider, "m", "low", "h")["provider"] == provider


def test_usage_summary_of_the_credits_instance_reads_like_claude():
    raw = dict(input_tokens=1, output_tokens=2, cache_read_input_tokens=3, cache_creation_input_tokens=4)
    assert attempt_usage.usage_counts("claudeCredits", raw) == (raw, 10)
