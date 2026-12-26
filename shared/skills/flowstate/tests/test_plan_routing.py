"""Plan-aware routing: healthy plans get the best route, a plan at 15% left keeps reviews, an empty one is skipped."""
import json
import sys
from datetime import datetime, timedelta, timezone

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate_core import plan_routing  # noqa: E402

NOW = datetime(2026, 12, 23, 8, tzinfo=timezone.utc)
RESET = NOW + timedelta(days=4)
SONNET, OPUS = "claudeAgent/claude-sonnet-5-6", "claudeAgent/claude-opus-5-6"
SOL, ASTRA, NEON = "codex/gpt-6.2-sol", "codex/gpt-6.3-astra", "antigravity/gemini-4-neon"
POLICY = {
    "taper_percent": 15, "taper_jobs": ["review"],
    "plans": {"claude": {"instances": ["claudeAgent", "claudeLead"]},
              "codex": {"instances": ["codex"], "usage": "codex"},
              "gemini": {"instances": ["antigravity"]}},
    "jobs": {"build": [[SONNET, SOL], [NEON]], "design": [[OPUS, ASTRA]], "review": [[ASTRA], [OPUS], [NEON]]},
}


def codex_log(home, left, tier="promax", *, reset=RESET, at=NOW, name="a"):
    """One Codex session log whose last event reports this much weekly quota left."""
    folder = home / ".codex" / "sessions" / "2026" / "12" / "23"
    folder.mkdir(parents=True, exist_ok=True)
    week = {"used_percent": 100 - left, "window_minutes": 10080, "resets_at": int(reset.timestamp())}
    event = {"timestamp": at.isoformat(), "type": "event_msg", "payload": {
        "type": "token_count", "rate_limits": {"limit_id": "codex", "plan_type": tier, "primary": week}}}
    (folder / f"rollout-{name}.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")


def states(home, now=NOW):
    return {name: plan.state for name, plan in plan_routing.statuses(POLICY, home, now).items()}


def pick(home, job, **kw):
    return plan_routing.pick(POLICY, plan_routing.statuses(POLICY, home, NOW), job, **kw)


@pytest.mark.parametrize("left, tier, state", [
    (60, "promax", "ok"), (16, "promax", "ok"), (15, "promax", "low"), (0, "promax", "out"),
    (16, "pro", "ok"), (15, "pro", "low"),
])
def test_codex_state_follows_its_quota_on_any_plan_size(tmp_path, left, tier, state):
    codex_log(tmp_path, left, tier)
    assert states(tmp_path) == {"claude": "ok", "codex": state, "gemini": "ok"}


def test_newest_reading_wins_and_a_finished_window_is_ignored(tmp_path):
    codex_log(tmp_path, 60, name="b", at=NOW - timedelta(hours=2))
    codex_log(tmp_path, 5, name="a")
    assert (states(tmp_path)["codex"], states(tmp_path, RESET + timedelta(minutes=1))["codex"]) == ("low", "ok")


def two_windows(home, *reports, output=""):
    """One Codex log holding these (5-hour used, weekly used) reports in time order; None leaves a window out.
    `output` is other text logged between them."""
    folder = home / ".codex" / "sessions" / "2026" / "12" / "23"
    folder.mkdir(parents=True)
    reset = int(RESET.timestamp())
    events = []
    for minute, used in enumerate(reports):
        windows = {name: {"used_percent": value, "window_minutes": length, "resets_at": reset}
                   for name, length, value in zip(("primary", "secondary"), (300, 10080), used) if value is not None}
        events.append({"timestamp": (NOW + timedelta(minutes=minute)).isoformat(),
                       "payload": {"rate_limits": {"limit_id": "codex", **windows}}})
    gap = "\n" + json.dumps({"output": output}) + "\n"
    (folder / "rollout-a.jsonl").write_text(gap.join(map(json.dumps, events)), encoding="utf-8")


@pytest.mark.parametrize("newer, state", [((None, None), "out"), ((20, None), "out"), ((20, 30), "ok")])
def test_partial_codex_report_keeps_the_window_it_leaves_out(tmp_path, newer, state):
    two_windows(tmp_path, (100, 100), newer)
    assert states(tmp_path)["codex"] == state


def test_partial_codex_report_after_long_output_keeps_the_window_it_leaves_out(tmp_path):
    two_windows(tmp_path, (20, 100), (20, None), output="x" * 600_000)
    assert states(tmp_path)["codex"] == "out"


@pytest.mark.parametrize("used", [False, -1, float("nan"), "5"])
def test_malformed_percent_does_not_replace_the_last_good_reading(tmp_path, used):
    two_windows(tmp_path, (20, 100), (20, used))
    assert states(tmp_path)["codex"] == "out"


@pytest.mark.parametrize("later", [None, "broken", {"window_minutes": 300}])
def test_long_output_after_the_last_usable_quota_report_does_not_hide_it(tmp_path, later):
    codex_log(tmp_path, 10, at=NOW - timedelta(minutes=5))
    log = next((tmp_path / ".codex").rglob("*.jsonl"))
    report = {"timestamp": NOW.isoformat(), "payload": {"rate_limits": {"primary": later}}}
    with log.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"output": "x" * 600_000}) + "\n" + json.dumps(report) + "\n")
    assert states(tmp_path)["codex"] == "low"


def test_unreadable_reset_time_in_a_codex_report_is_ignored(tmp_path):
    codex_log(tmp_path, 10)
    log = next((tmp_path / ".codex").rglob("*.jsonl"))
    log.write_text(log.read_text(encoding="utf-8").replace(str(int(RESET.timestamp())), "9" * 30), encoding="utf-8")
    assert states(tmp_path)["codex"] == "ok"


def test_no_reading_counts_as_healthy(tmp_path):
    assert states(tmp_path) == {"claude": "ok", "codex": "ok", "gemini": "ok"}


@pytest.mark.parametrize("left, build, design, review", [
    (60, [SONNET, SOL], [OPUS, ASTRA], [ASTRA]),
    (15, [SONNET], [OPUS], [ASTRA]),
    (0, [SONNET], [OPUS], [OPUS]),
])
def test_codex_shares_builds_and_design_when_healthy_then_keeps_reviews_then_nothing(
        tmp_path, left, build, design, review):
    codex_log(tmp_path, left)
    assert (pick(tmp_path, "build"), pick(tmp_path, "design"), pick(tmp_path, "review")) == (build, design, review)


def test_review_skips_the_plan_that_built_the_work(tmp_path):
    assert (pick(tmp_path, "review", builder="codex"), pick(tmp_path, "review", builder="claudeAgent")) == (
        [OPUS], [ASTRA])


def test_low_plan_is_the_last_resort_when_no_healthy_plan_can_take_the_job(tmp_path):
    codex_log(tmp_path, 10)
    plan_routing.mark(tmp_path, "claude", "out", until=RESET)
    assert (pick(tmp_path, "design"), pick(tmp_path, "build")) == ([ASTRA], [NEON])


def test_mark_expires_at_its_reset_time(tmp_path):
    plan_routing.mark(tmp_path, "claude", "out", until=RESET)
    assert (states(tmp_path)["claude"], states(tmp_path, RESET)["claude"]) == ("out", "ok")


def test_longer_low_mark_returns_after_a_short_outage(tmp_path):
    plan_routing.mark(tmp_path, "claude", "low", until=RESET)
    for hours in (5, 6):
        plan_routing.mark(tmp_path, "claude", "out", until=NOW + timedelta(hours=hours))
    assert [states(tmp_path, at)["claude"] for at in (NOW, NOW + timedelta(hours=7), RESET)] == ["out", "low", "ok"]


def test_blank_model_name_is_refused(tmp_path):
    plans = plan_routing.statuses(POLICY, tmp_path, NOW)
    assert plan_routing.block(POLICY, plans, "build", "codex", "  ") == plan_routing.UNNAMED


def test_marked_percent_left_tapers_a_plan_that_reports_no_quota(tmp_path):
    plan_routing.mark(tmp_path, "claude", "ok", left=12, until=RESET)
    assert states(tmp_path)["claude"] == "low"


def test_block_names_the_plan_and_the_next_route(tmp_path):
    codex_log(tmp_path, 10)
    plans = plan_routing.statuses(POLICY, tmp_path, NOW)
    text = plan_routing.block(POLICY, plans, "build", "codex", "gpt-6.2-sol")
    assert "codex" in text and "10% left" in text and SONNET in text
    assert plan_routing.block(POLICY, plans, "review", "codex", "gpt-6.3-astra") == ""


def test_nothing_available_says_to_wait(tmp_path):
    for plan in ("claude", "codex"):
        plan_routing.mark(tmp_path, plan, "out", until=RESET)
    plans = plan_routing.statuses(POLICY, tmp_path, NOW)
    assert "wait" in plan_routing.block(POLICY, plans, "design", "codex", "gpt-6.3-astra").lower()


def test_off_list_model_on_a_healthy_plan_is_only_advice(tmp_path):
    plans = plan_routing.statuses(POLICY, tmp_path, NOW)
    assert plan_routing.block(POLICY, plans, "build", "claudeAgent", "claude-opus-5-6") == ""
    assert SONNET in plan_routing.advice(POLICY, plans, "build", "claudeAgent", "claude-opus-5-6")
    assert plan_routing.advice(POLICY, plans, "build", "codex", "gpt-6.2-sol") == ""


def row(provider, model, stage="build", **extra):
    return dict(task="7", stage=stage, kind=stage, provider=provider, model=model,
                expected=dict(repo="r", scope="alpha"), **extra)


def fallback(home, rows, attempt, error="usage limit reached", builder=None):
    return plan_routing.fallback(POLICY, home, rows, attempt, error, builder, NOW)


def test_limit_marks_the_plan_out_and_moves_to_the_next_plan(tmp_path):
    result = fallback(tmp_path, {"a1": row("codex", "gpt-6.2-sol")}, "a1")
    assert (result["action"], result["provider"], result["providerInstanceId"], result["model"]) == (
        "switch", "claude", "claudeAgent", "claude-sonnet-5-6")
    assert states(tmp_path)["codex"] == "out"


def test_second_plan_running_out_moves_the_stage_to_the_third(tmp_path):
    rows = {"a1": row("codex", "gpt-6.2-sol", switched_to={}), "a2": row("claudeAgent", "claude-sonnet-5-6")}
    result = fallback(tmp_path, rows, "a2")
    assert (result["action"], result["providerInstanceId"], result["model"]) == (
        "switch", "antigravity", "gemini-4-neon")


def test_bad_request_moves_the_stage_without_marking_the_plan_out(tmp_path):
    result = fallback(tmp_path, {"a1": row("codex", "gpt-6.2-sol")}, "a1", "400 Bad Request")
    assert (result["action"], states(tmp_path)["codex"]) == ("switch", "ok")


def test_attempt_that_already_switched_does_not_switch_again(tmp_path):
    rows = {"a1": row("codex", "gpt-6.2-sol", switched_to={"provider": "claude"})}
    assert fallback(tmp_path, rows, "a1") == {"action": "already-switched"}


def test_fallback_never_picks_a_route_the_gate_refuses(tmp_path):
    plan_routing.mark(tmp_path, "claude", "low", until=RESET)
    plan_routing.mark(tmp_path, "gemini", "out", until=RESET)
    rows = {"a1": row("codex", "gpt-6.2-sol")}
    assert fallback(tmp_path, rows, "a1", "400 Bad Request")["action"] == "no-target"
    assert fallback(tmp_path, rows, "a1")["providerInstanceId"] == "claudeAgent"


@pytest.mark.parametrize("left, state_after_six_hours", [(60, "ok"), (10, "out")])
def test_limit_error_waits_for_the_quota_reset_only_when_little_quota_is_left(tmp_path, left, state_after_six_hours):
    codex_log(tmp_path, left)
    fallback(tmp_path, {"a1": row("codex", "gpt-6.2-sol")}, "a1")
    assert states(tmp_path, NOW + timedelta(hours=6))["codex"] == state_after_six_hours


def test_limit_error_never_shortens_a_longer_out_mark(tmp_path):
    plan_routing.mark(tmp_path, "claude", "out", until=RESET)
    fallback(tmp_path, {"a1": row("claudeAgent", "claude-sonnet-5-6")}, "a1")
    assert states(tmp_path, RESET - timedelta(minutes=1))["claude"] == "out"


@pytest.mark.parametrize("builder, expected", [(None, "no-target"), ("claude", "switch")])
def test_review_fallback_needs_the_builder_to_stay_independent(tmp_path, builder, expected):
    result = fallback(tmp_path, {"a1": row("codex", "gpt-6.3-astra", "review")}, "a1", builder=builder)
    assert (result["action"], result.get("providerInstanceId")) == (
        expected, "antigravity" if builder else None)


def test_hand_set_ok_overrides_the_taper_but_not_an_empty_plan(tmp_path):
    plan_routing.mark(tmp_path, "codex", "ok", until=RESET)
    codex_log(tmp_path, 10)
    assert states(tmp_path)["codex"] == "ok"
    codex_log(tmp_path, 0)
    assert states(tmp_path)["codex"] == "out"


def tracked(home, job, **kw):
    """The pick for `job` under the tracked routing.json."""
    policy = json.loads((FLOWSTATE.parents[1] / "routing.json").read_text(encoding="utf-8"))["modes"]["plans"]
    return plan_routing.pick(policy, plan_routing.statuses(policy, home, NOW), job, **kw)


@pytest.mark.parametrize("job, first, rest", [
    ("build", [SONNET, ASTRA], [SONNET, ASTRA]),
    ("lookup", ["antigravity/gemini-4-carbon"], ["claudeAgent/claude-haiku-5-5", "codex/gpt-6-luna"]),
    ("review", [OPUS, ASTRA, NEON], [OPUS, ASTRA]),
])
def test_tracked_ranks_with_gemini_healthy_and_out(tmp_path, job, first, rest):
    healthy = tracked(tmp_path, job)
    plan_routing.mark(tmp_path, "gemini", "out", until=RESET)
    assert (healthy, tracked(tmp_path, job)) == (first, rest)


def test_tracked_build_falls_to_gemini_after_claude_and_codex(tmp_path):
    for plan in ("claude", "codex"):
        plan_routing.mark(tmp_path, plan, "out", until=RESET)
    assert tracked(tmp_path, "build") == [NEON]


@pytest.mark.parametrize("out, routes", [
    ((), [OPUS, ASTRA]), (("claude",), [ASTRA]), (("codex",), [OPUS]), (("claude", "codex"), []),
], ids=["healthy", "claude-out", "codex-out", "both-out"])
def test_tracked_hard_work_goes_to_opus_or_astra_only(tmp_path, out, routes):
    for plan in out:
        plan_routing.mark(tmp_path, plan, "out", until=RESET)
    assert tracked(tmp_path, "hard") == routes


def test_a_hard_route_never_names_a_low_plan_the_dispatch_gate_would_refuse(tmp_path):
    plan_routing.mark(tmp_path, "claude", "low", until=RESET)
    plan_routing.mark(tmp_path, "codex", "out", until=RESET)
    assert tracked(tmp_path, "hard") == [NEON]


@pytest.mark.parametrize("builder, routes", [("claude", [ASTRA, NEON]), ("codex", [OPUS, NEON])])
def test_tracked_review_uses_the_two_other_vendors(tmp_path, builder, routes):
    assert tracked(tmp_path, "review", builder=builder) == routes


@pytest.mark.parametrize("doc", ["model-routing.md", "skills/flowstate/reference/config.md"])
def test_the_plan_docs_name_the_hard_route_and_the_target_once(doc):
    text = (FLOWSTATE.parents[1] / doc).read_text(encoding="utf-8")
    assert "route hard" in text
    assert text.count("Claude 40, Codex 40, Gemini 20") == 1
    assert "Claude 60" not in text


@pytest.fixture
def cli(tmp_path):
    """Run flowstate.py for a sandbox user. `store` points the call at a private ledger folder."""
    def invoke(*args, thread=None, store=None):
        extra = {"T3CODE_THREAD_ID": thread, "FLOWSTATE_DIR": store and str(store)}
        env = dict(sandbox_env(tmp_path), **{name: value for name, value in extra.items() if value})
        return run([FLOWSTATE / "scripts" / "flowstate.py", *args], env, tmp_path)
    return invoke


@pytest.fixture
def lead(tmp_path):
    """The thread id of a Lead registered in the sandbox user's own ledger."""
    seen = datetime.now(timezone.utc).isoformat()
    ledger = {"items": [], "conductors": {"app": {"session": "t3:lead", "seen": seen}}}
    (tmp_path / ".agent-conductor").mkdir()
    (tmp_path / ".agent-conductor" / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    return "lead"


def test_lead_cannot_reopen_a_plan_from_a_private_ledger(tmp_path, cli, lead):
    refused = cli("plan-set", "claude", "ok", thread=lead, store=tmp_path / "private")
    assert refused.returncode != 0 and "own ledger" in refused.stderr


@pytest.mark.parametrize("registry", [
    {"conductors": {"": {"session": "t3:mine"}}}, {"conductors": {"app": {}}}, {},
])
def test_thread_cannot_reopen_a_plan_when_the_registry_is_damaged(tmp_path, cli, lead, registry):
    ledger = tmp_path / ".agent-conductor" / "ledger.json"
    ledger.write_text(json.dumps({"items": [], **registry}), encoding="utf-8")
    refused = cli("plan-set", "claude", "ok", thread="mine")
    assert refused.returncode != 0 and "own ledger" in refused.stderr


def test_thread_cannot_reopen_a_plan_without_a_ledger_to_identify_it(cli):
    refused = cli("plan-set", "claude", "ok", thread="mine")
    assert refused.returncode != 0 and "own ledger" in refused.stderr


@pytest.mark.parametrize("held, reopening", [("ok", False), ("out", True)])
def test_reopening_is_judged_while_the_plan_file_is_locked(tmp_path, held, reopening):
    plan_routing.mark(tmp_path, "claude", held, until=RESET)
    seen = []
    plan_routing.mark(tmp_path, "claude", "low", until=RESET, now=NOW, check=lambda answer: seen.append(
        (answer, (tmp_path / ".flowstate" / "plans.json.lock").exists())))
    assert (seen, states(tmp_path)["claude"]) == ([(reopening, True)], held)


def test_reset_time_too_late_for_local_time_still_works(cli):
    done = cli("plan-set", "claude", "out", "--until", "9999-12-31T23:59:59+00:00")
    # Windows prints the ISO date here; macOS and Linux still have a local time to print.
    assert (done.returncode, done.stdout.startswith("claude: out until ")) == (0, True)


@pytest.mark.parametrize("change", [("ok",), ("low", "--until", "2099-06-01"), ("out", "--until", "2098-01-01")])
def test_lead_may_report_a_plan_out_but_not_reopen_it(cli, lead, change):
    assert cli("plan-set", "claude", "out", "--until", "2099-01-01", thread=lead).returncode == 0
    refused = cli("plan-set", "claude", *change, thread=lead)
    assert refused.returncode != 0 and "may not reopen a plan" in refused.stderr
    assert cli("plan-set", "claude", *change, thread="unregistered").returncode == 0


@pytest.mark.parametrize("option", [("--until", "2020-01-01"), ("--until", "1960-01-01"), ("--left", "0")])
def test_plan_set_refuses_a_past_reset_and_an_empty_percent(cli, option):
    assert cli("plan-set", "claude", "ok", *option).returncode == 2


def test_only_a_reopening_caller_may_replace_a_broken_mark(tmp_path, cli, lead):
    (tmp_path / ".flowstate").mkdir(exist_ok=True)
    (tmp_path / ".flowstate" / "plans.json").write_text('{"claude": {"state": "out"}}', encoding="utf-8")
    assert cli("plan-set", "claude", "low", thread=lead).returncode != 0
    assert cli("plan-set", "claude", "low").returncode == 0


def test_worker_with_a_private_store_cannot_mark_a_plan_through_a_fallback(tmp_path, cli):
    assert cli("routing-set", "plans").returncode == 0
    (tmp_path / "ledger.json").write_text(json.dumps(
        {"items": [], "conductors": {}, "attempts": {"a1": row("codex", "gpt-6.2-sol", outcome="open")}}), encoding="utf-8")
    refused = cli("attempt-fallback", "a1", "--error", "usage limit reached", thread="thread:delegated-task:abc",
                  store=tmp_path)
    assert refused.returncode != 0 and "may not mark a plan out" in refused.stderr
    assert not (tmp_path / ".flowstate" / "plans.json").exists()


def test_cli_marks_a_plan_and_prints_the_new_route(cli):
    assert cli("routing-set", "plans").returncode == 0
    assert cli("plan-set", "claude", "out", "--until", "2099-01-01T00:00").returncode == 0
    done = cli("route", "design")
    assert (done.returncode, done.stdout.splitlines()[0]) == (0, "codex/gpt-6.3-astra")
    assert "claude: out until" in done.stdout


def test_cli_prints_the_hard_route(cli):
    assert cli("routing-set", "plans").returncode == 0
    done = cli("route", "hard")
    assert (done.returncode, done.stdout.splitlines()[:2]) == (0, [OPUS, ASTRA])


def test_cli_route_hard_survives_an_override_without_that_job(tmp_path, cli):
    assert cli("routing-set", "plans").returncode == 0
    routing = json.loads((FLOWSTATE.parents[1] / "routing.json").read_text(encoding="utf-8"))
    routing["modes"]["plans"]["jobs"].pop("hard", None)
    (tmp_path / ".flowstate" / "routing.json").write_text(json.dumps(routing), encoding="utf-8")
    done = cli("route", "hard")
    build = routing["modes"]["plans"]["jobs"]["build"][0]
    assert (done.returncode, done.stdout.splitlines()[:len(build)]) == (0, build)
