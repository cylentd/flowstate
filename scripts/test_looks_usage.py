"""Recorded hourly usage and attempt receipts have separate, auditable totals."""
import json
import os
from datetime import datetime, timezone

import pytest

from test_looks_api import home  # noqa: F401
from test_looks_status import page  # noqa: F401


NOW = datetime(2026, 12, 4, 7, 30, tzinfo=timezone.utc)
HOUR = "2026-12-04T07:00:00Z"
BEFORE = "2026-12-03T07:30:00Z"


def codex_count(stamp, input_tokens, cached, output):
    return {"timestamp": stamp, "type": "event_msg", "payload": {"type": "token_count", "info": {
        "total_token_usage": {"input_tokens": input_tokens, "cached_input_tokens": cached, "output_tokens": output},
    }}}


def record(root, path, rows):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    os.utime(file, (NOW.timestamp(), NOW.timestamp()))


def test_codex_diffs_cumulative_counters_across_the_window_and_skips_duplicate_emissions():
    import looks_usage

    event = codex_count(HOUR, 140, 90, 15)
    rows = [{"type": "turn_context", "payload": {"model": "codex-model"}},
            codex_count(BEFORE, 100, 60, 10), event, event]
    samples = list(looks_usage.codex_samples(rows, "codex-session"))

    assert samples[-1] == looks_usage.Sample(HOUR, "codex", "codex-model", "codex-session", 10, 30, 0, 5)
    assert len(samples) == 2


def test_claude_deduplicates_message_ids_and_keeps_cache_creation_separate():
    import looks_usage

    message = {"type": "assistant", "sessionId": "claude-session", "timestamp": HOUR, "message": {
        "id": "message-1", "model": "claude-model", "usage": {"input_tokens": 8, "cache_read_input_tokens": 20,
            "cache_creation_input_tokens": 4, "output_tokens": 6}}}
    samples = list(looks_usage.unique_messages(looks_usage.claude_messages([message, message]), set()))

    assert samples == [looks_usage.Sample(HOUR, "claude", "claude-model", "claude-session", 8, 20, 4, 6)]


def test_hourly_usage_requires_one_exact_session_and_attempt_match():
    import looks_usage

    sample = looks_usage.Sample(HOUR, "codex", "codex-model", "native", 3, 7, 0, 1)
    row = {"started": BEFORE, "closed": HOUR, "delivered_thread": "t3-lead", "stage": "review", "provider": "codex"}
    sessions = {("codex", "native"): {"t3-lead"}}

    index = looks_usage.attempt_index({"a": row})
    assert looks_usage.stage_for(sample, index, sessions) == "review"
    assert looks_usage.stage_for(sample, looks_usage.attempt_index({"a": row, "b": row}), sessions) is None
    assert looks_usage.stage_for(sample, index, {}) is None


@pytest.fixture
def usage_home(home, monkeypatch):
    import looks_usage

    monkeypatch.setattr(looks_usage, "utc_now", lambda: NOW)
    monkeypatch.setenv("CODEX_HOME", str(home / ".codex"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude"))
    record(home, ".codex/sessions/2026/12/04/rollout-session.jsonl", [codex_count(HOUR, 40, 30, 5)])
    attempt = {"provider": "codex", "model": "codex-model", "stage": "build", "tokens": 80, "closed": HOUR}
    (home / "store" / "ledger.json").write_text(json.dumps({"items": [], "attempts": {"build-a": attempt}}))


def test_usage_route_keeps_attempt_receipts_out_of_hourly_totals(usage_get, usage_home, refresh_threads):
    usage_get()
    refresh_threads.finish()
    status, payload = usage_get()
    assert status == 200
    assert payload["hourly"] == [{"hour": HOUR, "provider": "codex", "model": None, "stage": None,
                                  "input": 10, "cache_read": 30, "cache_write": 0, "output": 5}]
    assert payload["outliers"] == [{"attempt": "build-a", "provider": "codex", "model": "codex-model",
                                    "stage": "build", "tokens": 80}]
    assert payload["quota_points"] is None


def test_receipt_coverage_counts_every_closed_attempt_even_outside_the_outlier_list(
        usage_get, usage_home, home, refresh_threads):
    from looks_usage import OUTLIER_LIMIT

    known = OUTLIER_LIMIT + 2
    row = {"provider": "codex", "tokens": 80, "closed": HOUR}
    attempts = {f"build-{n}": row for n in range(known)}
    attempts["no-count"] = dict(row, tokens=None)
    (home / "store" / "ledger.json").write_text(json.dumps({"items": [], "attempts": attempts}))
    _, payload = usage_get()

    assert payload["recorded_attempts"] == {"codex": known}
    assert payload["unknown_attempts"] == {"codex": 1}
    assert len(payload["outliers"]) == OUTLIER_LIMIT


def test_a_second_scan_reuses_an_unchanged_rollout(tmp_path):
    from unittest.mock import Mock
    import looks_usage

    record(tmp_path, "log.jsonl", [codex_count(HOUR, 40, 30, 5)])
    log = tmp_path / "log.jsonl"
    parse = Mock(wraps=looks_usage.read_codex)
    prior, current = {}, {}

    first = list(looks_usage.read_files([log], NOW, parse, {}, prior))
    second = list(looks_usage.read_files([log], NOW, parse, prior, current))
    assert second == first == [looks_usage.Sample(HOUR, "codex", None, None, 10, 30, 0, 5)]
    parse.assert_called_once_with(log)


def test_archived_rollouts_fill_the_window_without_recounting_an_active_copy(tmp_path, monkeypatch):
    import looks_usage

    codex = tmp_path / ".codex"
    monkeypatch.setenv("CODEX_HOME", str(codex))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / ".claude"))
    event = codex_count(HOUR, 5, 0, 1)
    record(codex, "sessions/2026/12/04/rollout-active.jsonl", [event])
    record(codex, "archived_sessions/rollout-active.jsonl", [event])
    record(codex, "archived_sessions/rollout-archived.jsonl", [codex_count(HOUR, 10, 0, 2)])

    samples = list(looks_usage.native_samples(tmp_path, NOW, {}, {}))
    assert sorted((sample.input, sample.output) for sample in samples) == [(5, 1), (10, 2)]


def test_status_usage_filters_the_chart_and_displays_unknown_receipts(page):
    from playwright.sync_api import expect
    from looks_browser_fixture import FIXTURE_ORIGIN

    row = dict(hour=HOUR, provider="codex", model="codex-model", stage=None, input=5, cache_read=20,
               cache_write=0, output=2)
    claude = dict(row, provider="claude", model="claude-model", stage="build", cache_read=90)
    data = dict(from_time=BEFORE, through=NOW.isoformat(), hourly=[row, claude], outliers=[],
                unknown_attempts={"codex": 2}, quota_points=None)
    page.route(FIXTURE_ORIGIN + "/__looks/usage", lambda route: route.fulfill(json=data))
    page.get_by_role("button", name="Status").click()
    page.get_by_text("Token usage", exact=True).click()
    page.get_by_label("Provider").select_option("codex")
    expect(page.get_by_role("img", name="Hourly token usage")).to_be_visible()
    expect(page.get_by_text("2 closed Codex attempts have no token count.")).to_be_visible()
    expect(page.locator(".usage-hour").last).to_have_attribute("title", "Dec 4, 07:00 UTC · 27 tokens")


@pytest.fixture
def cache_heavy_chart(page):
    from looks_browser_fixture import FIXTURE_ORIGIN

    codex = dict(hour=HOUR, provider="codex", model="codex-model", stage="build", input=30_000_000,
                 cache_read=1_470_000_000, cache_write=0, output=0)
    prior = dict(codex, hour="2026-12-04T06:00:00Z", input=20_000_000, cache_read=980_000_000)
    claude = dict(codex, provider="claude", model="claude-model", input=500_000_000, cache_read=0)
    receipts = [dict(attempt=f"sample-{n}", provider="codex", model="codex-model", stage="build", tokens=20)
                for n in range(4)]
    data = dict(from_time=BEFORE, through=NOW.isoformat(), hourly=[codex, prior, claude], outliers=receipts,
                recorded_attempts={"codex": 4}, unknown_attempts={"codex": 2}, quota_points=None)
    page.route(FIXTURE_ORIGIN + "/__looks/usage", lambda route: route.fulfill(json=data))
    page.get_by_role("button", name="Status").click()
    page.get_by_text("Token usage", exact=True).click()
    return page


@pytest.mark.parametrize("width", [390, 1440], ids=["phone", "desktop"])
def test_cache_heavy_codex_bar_renders_on_the_same_scale_after_filtering(cache_heavy_chart, width, record_property):
    page = cache_heavy_chart
    page.set_viewport_size({"width": width, "height": 900})
    cache = page.locator(".usage-hour .usage-cache_read").last
    height = page.locator(".usage-hour").last.bounding_box()["height"]
    before = cache.bounding_box()["height"]
    page.get_by_label("Provider").select_option("codex")
    after = cache.bounding_box()["height"]
    record_property("bar_geometry_px", f"plot={height} cache_before={before} cache_after={after}")

    assert before / height == pytest.approx(0.735, abs=0.005)
    assert after == pytest.approx(before, abs=0.5)


def test_selected_total_and_cache_split_are_distinct_from_receipt_coverage(cache_heavy_chart):
    from playwright.sync_api import expect

    page = cache_heavy_chart
    page.get_by_label("Provider").select_option("codex")
    expect(page.get_by_text("2,500,000,000 tokens", exact=True)).to_be_visible()
    expect(page.get_by_text("Cache read 2,450,000,000 (98%)", exact=True)).to_be_visible()
    expect(page.get_by_text("4 of 6 closed Codex attempts have a token count.", exact=True)).to_be_visible()


@pytest.fixture
def usage_get(home):
    from io import BytesIO
    from unittest.mock import Mock
    import looks_api

    def get(host="localhost"):
        handler = Mock(path="/__looks/usage", headers={"Host": host}, command="GET", wfile=BytesIO())
        looks_api.handle(handler, "GET")
        return handler.send_response.call_args.args[0], json.loads(handler.wfile.getvalue())

    return get


@pytest.fixture
def refresh_threads(monkeypatch):  # shape: allow own and release every worker even when an assertion fails
    from threading import Event, Thread
    from types import SimpleNamespace
    import looks_usage

    threads = []
    release = Event()

    def track(**kwargs):
        thread = Thread(**kwargs)
        threads.append(thread)
        return thread

    def finish():
        for thread in threads:
            thread.join(timeout=5)
            if thread.is_alive():
                pytest.fail("Usage refresh did not finish")

    monkeypatch.setattr(looks_usage, "Thread", track, raising=False)
    yield SimpleNamespace(finish=finish, release=release)
    release.set()
    finish()


@pytest.fixture
def blocked_scan(monkeypatch, refresh_threads):
    from threading import Event
    from unittest.mock import Mock
    import looks_usage

    entered = Event()
    native_samples = looks_usage.native_samples

    def scan(*args, **kwargs):
        entered.set()
        refresh_threads.release.wait(timeout=1)
        return native_samples(*args, **kwargs)

    scanner = Mock(side_effect=scan)
    monkeypatch.setattr(looks_usage, "native_samples", scanner)
    return entered, scanner


def test_AC_1316_1_cold_route_returns_pending_while_scan_is_blocked(usage_get, usage_home, blocked_scan):
    from time import perf_counter

    started = perf_counter()
    status, payload = usage_get()
    elapsed = perf_counter() - started

    assert elapsed < 0.250
    assert status == 200
    assert payload["native_status"] == "pending"
    assert payload["hourly"] == []
    assert payload["recorded_attempts"] == {"codex": 1}


def test_AC_1316_2_inflight_and_warm_requests_reuse_one_scan(usage_get, usage_home, blocked_scan, refresh_threads):
    entered, scanner = blocked_scan
    _, first = usage_get()
    assert entered.wait(timeout=1)
    _, concurrent = usage_get()
    refresh_threads.release.set()
    refresh_threads.finish()
    _, warm = usage_get()

    assert first["native_status"] == concurrent["native_status"] == "pending"
    assert warm["native_status"] == "ready"
    assert warm["hourly"][0]["input"] == 10
    assert scanner.call_count == 1


@pytest.fixture
def expiring_scan(monkeypatch, refresh_threads, usage_home):
    from types import SimpleNamespace
    from unittest.mock import Mock
    import looks_usage

    clock = SimpleNamespace(now=0)
    scanner = Mock(wraps=looks_usage.native_samples)
    monkeypatch.setattr(looks_usage, "monotonic", lambda: clock.now)
    monkeypatch.setattr(looks_usage, "native_samples", scanner)
    return clock, scanner, looks_usage.REFRESH_TTL_S


def test_AC_1316_2_expiry_keeps_the_previous_snapshot_until_refresh_finishes(
        usage_get, expiring_scan, refresh_threads, home):
    clock, scanner, ttl = expiring_scan
    usage_get()
    refresh_threads.finish()
    record(home, ".codex/archived_sessions/rollout-new.jsonl", [codex_count(HOUR, 20, 0, 1)])
    clock.now = ttl
    _, expired = usage_get()
    refresh_threads.finish()
    _, refreshed = usage_get()

    assert (expired["native_status"], expired["hourly"][0]["input"]) == ("refreshing", 10)
    assert (refreshed["native_status"], refreshed["hourly"][0]["input"]) == ("ready", 30)
    assert scanner.call_count == 2


def test_AC_1316_2_failed_scan_reports_unavailable_then_retries(  # shape: allow refresh and recovery sequence
        usage_get, expiring_scan, refresh_threads):
    clock, scanner, ttl = expiring_scan
    usage_get()
    refresh_threads.finish()
    clock.now = ttl
    scanner.side_effect = OSError("synthetic scanner failure")
    usage_get()
    refresh_threads.finish()
    _, failed = usage_get()
    scanner.side_effect = None
    clock.now += ttl
    usage_get()
    refresh_threads.finish()
    _, recovered = usage_get()

    assert (failed["native_status"], failed["hourly"]) == ("unavailable", [])
    assert recovered["native_status"] == "ready"
    assert scanner.call_count == 3


def test_AC_1316_2_new_profile_does_not_serve_the_previous_profile_cache(
        usage_get, usage_home, refresh_threads, monkeypatch, home):
    import looks_api

    usage_get()
    refresh_threads.finish()
    monkeypatch.delenv("CODEX_HOME")
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    monkeypatch.setattr(looks_api, "HOME_DIR", str(home / "empty-profile"))
    _, cold = usage_get()
    refresh_threads.finish()
    _, empty = usage_get()

    assert (cold["native_status"], cold["hourly"]) == ("pending", [])
    assert (empty["native_status"], empty["hourly"]) == ("ready", [])


def test_AC_1316_3_untrusted_host_cannot_read_usage(usage_get):
    assert usage_get("foreign.invalid") == (403, {"ok": False, "error": "untrusted host or origin"})


def test_AC_1316_3_status_usage_polls_pending_then_shows_ready_empty(page):
    from playwright.sync_api import expect
    from looks_browser_fixture import FIXTURE_ORIGIN

    data = dict(from_time=BEFORE, through=NOW.isoformat(), hourly=[], outliers=[], unknown_attempts={})
    url = FIXTURE_ORIGIN + "/__looks/usage"
    page.route(url, lambda route: route.fulfill(json=dict(data, native_status="ready")))
    page.route(url, lambda route: route.fulfill(json=dict(data, native_status="pending")), times=1)
    page.get_by_role("button", name="Status").click()
    page.get_by_text("Token usage", exact=True).click()

    expect(page.get_by_text("Reading local token usage…")).to_be_visible()
    expect(page.get_by_text("No usage recorded for this selection.")).to_be_visible()


def test_unchanged_rollout_recovers_after_transient_open_error(tmp_path, monkeypatch):
    from pathlib import Path
    from unittest.mock import Mock
    from looks_usage import read_codex, read_files, WINDOW

    path = tmp_path / "rollout.jsonl"
    record(tmp_path, path.name, [codex_count(HOUR, 12, 2, 3)])
    first = {}
    cutoff = NOW - WINDOW
    with monkeypatch.context() as denied:
        denied.setattr(Path, "open", Mock(side_effect=PermissionError("fixture denied")))
        missing = list(read_files([path], cutoff, read_codex, {}, first))
    recovered = list(read_files([path], cutoff, read_codex, first, {}))
    assert (missing, [sample.input for sample in recovered]) == ([], [10])



def test_usage_poll_stops_when_questions_hide_status(page):
    from playwright.sync_api import expect
    from looks_browser_fixture import FIXTURE_ORIGIN

    requests = []
    data = dict(from_time=BEFORE, through=NOW.isoformat(), hourly=[], outliers=[], unknown_attempts={}, native_status="pending")
    page.route(FIXTURE_ORIGIN + "/__looks/usage", lambda route: (requests.append(route.request), route.fulfill(json=data)))
    page.clock.install()
    page.get_by_role("button", name="Status").click()
    page.get_by_text("Token usage", exact=True).click()
    expect(page.get_by_role("heading", name="Hourly tokens")).to_be_visible()
    page.get_by_role("button", name="Questions").click()
    page.clock.run_for(1500)
    assert len(requests) == 1


def test_AC_1436_3_antigravity_transcripts_feed_hourly_usage_and_deduplicate_steps(tmp_path, monkeypatch):
    import looks_usage

    monkeypatch.setenv("CODEX_HOME", str(tmp_path / ".codex"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / ".claude"))
    monkeypatch.delenv("ANTIGRAVITY_DATA_DIR", raising=False)
    step = {"step_index": 3, "type": "PLANNER_RESPONSE", "status": "DONE", "created_at": HOUR,
            "model": "gemini-4-neon-medium", "input_tokens": 1200, "cache_read_tokens": 8000, "output_tokens": 300}
    other = {"step_index": 2, "type": "USER_INPUT", "created_at": HOUR}
    record(tmp_path, ".t3/userdata/providers/antigravity/acct/antigravity-acp/brain/conv-123/.system_generated/logs/transcript.jsonl",
           [other, step, step])

    samples = list(looks_usage.native_samples(tmp_path, NOW, {}, {}))
    assert samples == [looks_usage.Sample(HOUR, "antigravity", "gemini-4-neon-medium", "conv-123", 1200, 8000, 0, 300)]
