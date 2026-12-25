"""#2237: claude-credits is its own plan and the same builder as claude."""
import sys
from datetime import datetime, timedelta, timezone

import pytest
from _fresh_helpers import FLOWSTATE

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate_core import attempt_usage, model_fallback, plan_routing, route_verification  # noqa: E402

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


def test_low_credit_balance_is_a_limit_error():
    assert model_fallback.is_limit_error("Credit balance is too low")


@pytest.mark.parametrize("provider", ["claudeCredits", "claude-credits"])
def test_low_credit_balance_marks_only_the_credits_plan_until_reset_by_hand(tmp_path, provider):
    result = fallback(tmp_path, provider)
    assert (result["action"], result["providerInstanceId"]) == ("switch", "claudeAgent")
    later = states(tmp_path, NOW + timedelta(days=3650))
    assert (later["claude-credits"], later["claude"]) == ("out", "ok")


def test_low_credit_balance_never_marks_the_claude_plan(tmp_path):
    fallback(tmp_path, "claudeAgent")
    assert set(states(tmp_path).values()) == {"ok"}


def test_low_credit_balance_says_what_to_check_first(tmp_path):
    note = fallback(tmp_path, "claudeCredits")["note"]
    assert "CLAUDE_CODE_ENTRYPOINT=sdk-ts" in note and "CLAUDE_AGENT_SDK_CLIENT_APP=t3-code" in note
    assert "plan-set claude-credits ok" in note
    assert plan_routing.statuses(POLICY, tmp_path, NOW)["claude-credits"].why == "until reset by hand"


def test_an_operator_ok_reopens_the_credits_plan(tmp_path):
    fallback(tmp_path, "claudeCredits")
    plan_routing.mark(tmp_path, "claude-credits", "ok", until=NOW + timedelta(hours=5), now=NOW)
    assert states(tmp_path, NOW + timedelta(days=1))["claude-credits"] == "ok"


@pytest.mark.parametrize("provider", ["claudeCredits", "claudeLead"])
def test_start_receipt_keeps_the_dispatched_claude_instance(provider):
    assert route_verification.receipt_route(provider, "m", "low", "h")["provider"] == provider


def test_usage_summary_of_the_credits_instance_reads_like_claude():
    raw = dict(input_tokens=1, output_tokens=2, cache_read_input_tokens=3, cache_creation_input_tokens=4)
    assert attempt_usage.usage_counts("claudeCredits", raw) == (raw, 10)
