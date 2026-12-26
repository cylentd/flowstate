"""Synthetic provider logs exercise routing without a live account."""
import json
import os
from datetime import timedelta
from types import SimpleNamespace

import pytest
from test_plan_routing import NOW, POLICY, fallback, plan_routing, row

from flowstate_core import route_verification, worker_routing
from flowstate_core.plan_usage import active_mark, parse_time

ERROR = "Individual quota reached. Resets in 1h2m3s."
ROOT = ".t3/userdata/providers/antigravity/profile/antigravity-acp"


def test_provider_reset_shortens_only_an_estimated_limit(tmp_path):
    rows = {"first": row("antigravity", "sample")}
    fallback(tmp_path, rows, "first")
    fallback(tmp_path, rows, "first", ERROR)
    held = active_mark(tmp_path, "gemini", NOW)
    assert parse_time(held["until"]) == NOW + timedelta(hours=1, minutes=2, seconds=3)


def test_automatic_extension_cannot_erase_a_manual_floor(tmp_path):
    end = NOW + timedelta(hours=3)
    plan_routing.mark(tmp_path, "gemini", "out", until=end)
    rows = {"first": row("antigravity", "sample")}
    fallback(tmp_path, rows, "first")
    fallback(tmp_path, rows, "first", ERROR)
    assert parse_time(active_mark(tmp_path, "gemini", NOW)["until"]) == end


def transcript(root, session, at, count):
    path = root / "brain" / session / ".system_generated/logs/transcript.jsonl"
    path.parent.mkdir(parents=True)
    event = dict(type="PLANNER_RESPONSE", step_index=1, created_at=at.isoformat(),
                 input_tokens=1, cache_read_tokens=count - 2, output_tokens=1)
    path.write_text((json.dumps(event) + "\n") * 2, encoding="utf-8")
    os.utime(path, (at.timestamp(), at.timestamp()))


@pytest.fixture
def calibrated(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTIGRAVITY_DATA_DIR", raising=False)
    root = tmp_path / ROOT
    log = root / "log/acp-server-test.log"
    log.parent.mkdir(parents=True)
    hit = NOW - timedelta(hours=6)
    line = hit.astimezone().strftime("E%m%d %H:%M:%S.000000 ") + "agent executor error: "
    log.write_text((line + "Individual quota reached. Resets in 2h0m0s.\n") * 2, encoding="utf-8")
    os.utime(log, (hit.timestamp(), hit.timestamp()))
    transcript(root, "past", hit - timedelta(hours=1), 100)
    return root


@pytest.mark.parametrize("count, allowed", [(10, True), (40, False)])
def test_route_and_gate_share_elapsed_window_budget(tmp_path, calibrated, count, allowed):
    transcript(calibrated, "current", NOW - timedelta(hours=1), count)
    plans = plan_routing.statuses(POLICY, tmp_path, NOW)
    why = plans["gemini"].why
    assert f"{100 - count}% left" in why and "estimate" in why and "n=1" in why
    assert plan_routing.local(NOW + timedelta(hours=4)) in why
    assert (plan_routing.block(POLICY, plans, "review", "antigravity", "sample") == "") == allowed


def test_no_calibration_is_unknown_and_does_not_block(tmp_path):
    transcript(tmp_path / ROOT, "current", NOW, 10)
    plans = plan_routing.statuses(POLICY, tmp_path, NOW)
    assert "unknown" in plans["gemini"].why
    assert not plan_routing.block(POLICY, plans, "build", "antigravity", "sample")


@pytest.mark.parametrize("options", [{}, {"reasoningEffort": "medium"}])
def test_dispatch_requires_provider_option(tmp_path, options):
    target = dict(providerInstanceId="antigravity", model="sample", options=options)
    problem = worker_routing.stateless_t3_problem(dict(target=target), "plans", tmp_path)
    assert "thought_level" in problem and "medium" in problem


def test_start_without_dispatch_request_requires_thought_level():
    args = SimpleNamespace(provider="antigravity", thought_level=None)
    with pytest.raises(worker_routing.Fail, match="thought_level.*medium"):
        route_verification.verify_start(args, {}, "plans", {})


def test_request_with_other_effort_cannot_omit_thought_level():
    target = dict(providerInstanceId="antigravity", model="sample", options={"effort": "medium"})
    with pytest.raises(worker_routing.Fail, match="thought_level.*medium"):
        route_verification.request_route(dict(target=target))


def test_explicit_peer_counts_toward_both_windows(tmp_path, calibrated, monkeypatch):
    peer = tmp_path / "peer"
    monkeypatch.setenv("FLOWSTATE_GEMINI_PEERS", str(peer))
    transcript(peer, "past-peer", NOW - timedelta(hours=7), 100)
    transcript(peer, "now-peer", NOW - timedelta(hours=1), 70)
    transcript(calibrated, "current", NOW - timedelta(hours=1), 10)
    plan = plan_routing.statuses(POLICY, tmp_path, NOW)["gemini"]
    assert "60% left" in plan.why and "2 sources" in plan.why


def test_partial_source_never_claims_visible_usage_is_all_usage(tmp_path, calibrated, monkeypatch):
    transcript(calibrated, "current", NOW - timedelta(hours=1), 10)
    monkeypatch.setenv("FLOWSTATE_GEMINI_PEERS", str(tmp_path / "unavailable"))
    plan = plan_routing.statuses(POLICY, tmp_path, NOW)["gemini"]
    assert "unknown" in plan.why and plan.state == "ok"


def test_a_manual_out_mark_keeps_its_deadline_and_shows_the_estimate(tmp_path, calibrated):
    transcript(calibrated, "current", NOW - timedelta(hours=1), 10)
    deadline = NOW + timedelta(days=1)
    plan_routing.mark(tmp_path, "gemini", "out", until=deadline)
    plan = plan_routing.statuses(POLICY, tmp_path, NOW)["gemini"]
    assert plan.state == "out" and plan_routing.local(deadline) in plan.why
    assert "90% left" in plan.why and "estimate" in plan.why


def test_malformed_peer_does_not_turn_partial_data_into_capacity(tmp_path, calibrated, monkeypatch):
    transcript(calibrated, "current", NOW - timedelta(hours=1), 10)
    peer = tmp_path / "peer"
    transcript(peer, "bad", NOW, 10)
    next(peer.rglob("transcript.jsonl")).write_text("broken", encoding="utf-8")
    monkeypatch.setenv("FLOWSTATE_GEMINI_PEERS", str(peer))
    plan = plan_routing.statuses(POLICY, tmp_path, NOW)["gemini"]
    assert plan.state == "ok" and "unknown" in plan.why


def test_pacing_releases_when_elapsed_share_catches_up(tmp_path, calibrated):
    transcript(calibrated, "current", NOW - timedelta(hours=1), 40)
    later = NOW + timedelta(hours=1)
    assert plan_routing.statuses(POLICY, tmp_path, NOW)["gemini"].state == "paced"
    assert plan_routing.statuses(POLICY, tmp_path, later)["gemini"].state == "ok"
    assert "unknown" in plan_routing.statuses(POLICY, tmp_path, later + timedelta(hours=3))["gemini"].why


def test_owner_named_model_can_use_paced_plan(tmp_path, calibrated):
    transcript(calibrated, "current", NOW - timedelta(hours=1), 40)
    plans = plan_routing.statuses(POLICY, tmp_path, NOW)
    args = POLICY, plans, "build", "antigravity", "gemini-4-neon"
    assert "ahead of pace" in plan_routing.block(*args)
    assert plan_routing.block(*args, owner_named=True) == ""


@pytest.mark.parametrize("left", [None, 80])
@pytest.mark.parametrize("count", [40, 100])
def test_manual_ok_overrides_estimate_until_expiry(tmp_path, calibrated, count, left):
    transcript(calibrated, "current", NOW - timedelta(hours=1), count)
    end = NOW + timedelta(minutes=1)
    plan_routing.mark(tmp_path, "gemini", "ok", until=end, now=NOW, left=left)
    assert plan_routing.status(POLICY, "gemini", tmp_path, NOW).state == "ok"
    assert plan_routing.status(POLICY, "gemini", tmp_path, end).state == ("out" if count == 100 else "paced")


@pytest.mark.parametrize("left, state", [(0, "out"), (5, "low")])
def test_manual_ok_with_little_left_still_tapers(tmp_path, left, state):
    plan_routing.mark(tmp_path, "gemini", "ok", until=NOW + timedelta(hours=1), now=NOW, left=left)
    assert plan_routing.status(POLICY, "gemini", tmp_path, NOW).state == state


def test_manual_ok_cannot_clear_provider_countdown(tmp_path):
    fallback(tmp_path, {"first": row("antigravity", "sample")}, "first", ERROR)
    plan_routing.mark(tmp_path, "gemini", "ok", until=NOW + timedelta(hours=2), now=NOW)
    assert plan_routing.status(POLICY, "gemini", tmp_path, NOW).state == "out"
    assert active_mark(tmp_path, "gemini", NOW + timedelta(minutes=63))["state"] == "ok"


@pytest.mark.parametrize("left", [None, 80])
def test_logged_countdown_beats_manual_ok(tmp_path, calibrated, left):
    during = NOW - timedelta(hours=5)
    plan_routing.mark(tmp_path, "gemini", "ok", until=NOW, now=during, left=left)
    assert plan_routing.status(POLICY, "gemini", tmp_path, during).state == "out"


@pytest.mark.parametrize("count, state", [(10, "ok"), (11, "paced")])
def test_first_response_has_bounded_headroom(tmp_path, calibrated, count, state):
    transcript(calibrated, "current", NOW, count)
    assert plan_routing.status(POLICY, "gemini", tmp_path, NOW).state == state


def test_old_calibration_cannot_pace_new_activity(tmp_path, calibrated):
    later = NOW + timedelta(days=7)
    transcript(calibrated, "current", later, 40)
    plan = plan_routing.status(POLICY, "gemini", tmp_path, later)
    assert plan.state == "ok" and "usage unknown" in plan.why


def test_unfinished_tail_preserves_completed_responses(tmp_path, calibrated):
    transcript(calibrated, "current", NOW, 40)
    with next((calibrated / "brain/current").rglob("transcript.jsonl")).open("ab") as stream:
        stream.write(b'{"type":"PLANNER_RESP')
    assert plan_routing.status(POLICY, "gemini", tmp_path, NOW).state == "paced"
