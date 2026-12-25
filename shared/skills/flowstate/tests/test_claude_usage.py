"""The Claude plan reads its weekly usage from Claude Code's cache, or reports that it has no reading."""
import json
import sys
from datetime import datetime, timedelta, timezone

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate_core import plan_routing, plan_usage  # noqa: E402

NOW = datetime(2026, 12, 23, 8, tzinfo=timezone.utc)
RESET = NOW + timedelta(days=4)
SONNET, SOL = "claudeAgent/claude-sonnet-5-6", "codex/gpt-6.2-sol"
POLICY = {
    "taper_percent": 15, "taper_jobs": ["review"],
    "plans": {"claude": {"instances": ["claudeAgent"], "usage": "claude"}, "codex": {"instances": ["codex"]}},
    "jobs": {"build": [[SONNET, SOL]]},
}
ACCOUNT = "synthetic-account-id"


def claude_cache(home, used=95.3, *, at=NOW, reset=RESET, **week):
    """A synthetic ~/.claude.json: the usage block beside an account field that must never be printed."""
    seven_day = {"utilization_precise": used, "resets_at": reset.isoformat(), **week}
    block = {"fetchedAtMs": int(at.timestamp() * 1000), "utilization": {"five_hour": None, "seven_day": seven_day}}
    data = {"oauthAccount": {"accountUuid": ACCOUNT}, "cachedUsageUtilization": block}
    (home / ".claude.json").write_text(json.dumps(data), encoding="utf-8")


def claude(home):
    plan = plan_routing.statuses(POLICY, home, NOW)["claude"]
    return plan.state, plan.why


@pytest.mark.parametrize("used, state, left", [(95.3, "low", "4.7"), (40, "ok", "60"), (100, "out", None)])
def test_claude_state_follows_the_weekly_usage(tmp_path, used, state, left):
    claude_cache(tmp_path, used)
    until = f"until {plan_routing.local(RESET)}"
    assert claude(tmp_path) == (state, f"{left}% left, {until}" if left else until)


def test_a_build_skips_claude_at_95_percent_used(tmp_path):
    claude_cache(tmp_path)
    plans = plan_routing.statuses(POLICY, tmp_path, NOW)
    assert plan_routing.pick(POLICY, plans, "build") == [SOL]


def test_a_reading_at_the_age_limit_still_counts(tmp_path):
    claude_cache(tmp_path, at=NOW - plan_usage.CLAUDE_CACHE_MAX_AGE)
    assert claude(tmp_path)[0] == "low"


@pytest.mark.parametrize("cache", [
    {"at": NOW - plan_usage.CLAUDE_CACHE_MAX_AGE - timedelta(seconds=1)},
    {"reset": NOW},
    {"used": None}, {"used": "95"}, {"used": True}, {"used": -1}, {"used": float("nan")}, {"used": float("inf")},
    {"resets_at": None}, {"resets_at": "soon"}, {"resets_at": "2026-12-27T08:00:00"},
])
def test_a_stale_or_malformed_cache_is_reported_as_no_reading(tmp_path, cache):
    claude_cache(tmp_path, **cache)
    assert claude(tmp_path) == ("ok", plan_routing.NO_READING)


@pytest.mark.parametrize("text", [
    None, "", "{broken", "[]", "{}", '{"cachedUsageUtilization": null}',
    '{"cachedUsageUtilization": {"fetchedAtMs": "now", "utilization": {}}}',
    '{"cachedUsageUtilization": {"fetchedAtMs": 1e30, "utilization": {"seven_day": null}}}',
])
def test_a_missing_file_or_key_is_reported_as_no_reading(tmp_path, text):
    if text is not None:
        (tmp_path / ".claude.json").write_text(text, encoding="utf-8")
    assert claude(tmp_path) == ("ok", plan_routing.NO_READING)


def test_a_plan_without_a_reader_stays_a_bare_ok(tmp_path):
    assert plan_routing.statuses(POLICY, tmp_path, NOW)["codex"] == plan_routing.Plan("ok")


def test_a_hand_set_ok_is_stronger_than_a_low_reading(tmp_path):
    claude_cache(tmp_path)
    plan_routing.mark(tmp_path, "claude", "ok", until=RESET)
    assert claude(tmp_path) == ("ok", f"set by hand until {plan_routing.local(RESET)}")


def route_build(home, age):
    """`route build` under the shipped policy with Gemini out, so Claude and Codex show, and a cache this old."""
    now = datetime.now(timezone.utc)
    plan_routing.mark(home, "gemini", "out", until=now + timedelta(days=1))
    claude_cache(home, at=now - age, reset=now + timedelta(days=4))
    done = run([FLOWSTATE / "scripts" / "flowstate.py", "route", "build"], sandbox_env(home), home)
    assert done.returncode == 0 and ACCOUNT not in done.stdout + done.stderr
    return done.stdout.splitlines()


def test_route_build_skips_claude_at_95_percent_used(tmp_path):
    lines = route_build(tmp_path, timedelta())
    assert lines[0] == SOL
    assert any(line.startswith("claude: low 4.7% left, until ") for line in lines)


def test_route_build_says_a_stale_claude_reading_is_missing(tmp_path):
    lines = route_build(tmp_path, plan_usage.CLAUDE_CACHE_MAX_AGE + timedelta(minutes=1))
    assert SONNET in lines and f"claude: ok {plan_routing.NO_READING}" in lines
