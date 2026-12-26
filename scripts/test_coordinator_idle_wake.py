"""Exercise the job with synthetic ledger output and an in-memory HTTP boundary."""

import json
import subprocess
from contextlib import nullcontext
from http import HTTPStatus
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

import coordinator_idle_wake as wake

URL = "https://example.invalid/private-token"
COMMON = {"scope": "flowstate", "session": "t3:current"}
ROWS = [
    {**COMMON, "kind": "idle", "queued": 1, "items": [{"id": 7, "priority": 1, "title": "Résumé"}]},
    {**COMMON, "kind": "answer", "id": 7, "title": "answer", "answered_via": "page", "minutes": 15},
    {**COMMON, "kind": "delivered", "attempt": "7-a", "id": "7", "stage": "build", "minutes": 15},
    {**COMMON, "kind": "unsettled", "successor": "t3:next", "minutes": 15, "call": "opaque data"},
]


@pytest.fixture
def idle_check_process(monkeypatch):
    result = subprocess.CompletedProcess([], 6, json.dumps(ROWS, ensure_ascii=False).encode(), b"")
    run = Mock(return_value=result)
    monkeypatch.setattr(wake.subprocess, "run", run)
    return run, result


@pytest.fixture
def boundaries(tmp_path, monkeypatch, idle_check_process):
    config = tmp_path / ".flowstate" / "config.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"coordinator_wake_url": URL}), encoding="utf-8")
    run, result = idle_check_process
    open_request = Mock(return_value=nullcontext(SimpleNamespace(status=HTTPStatus.NO_CONTENT)))
    handlers = []

    def build(*installed):
        handlers.extend(installed)
        return SimpleNamespace(open=open_request)

    monkeypatch.setattr(wake, "build_opener", build)
    return SimpleNamespace(home=tmp_path, config=config, result=result, run=run, open=open_request, handlers=handlers)


def test_actionable_rows_are_posted_once_unchanged(boundaries):
    code, _ = wake.run_check(boundaries.home)
    assert code == 0
    boundaries.open.assert_called_once()
    request = boundaries.open.call_args.args[0]
    assert (request.full_url, request.get_method(), request.get_header("Content-type")) == (
        URL, "POST", "application/json")
    assert request.get_header("User-agent") == "flowstate-coordinator-wake/1"
    assert request.data == boundaries.result.stdout


STUCK = {**COMMON, "kind": "stuck", "thread": "lead-1", "minutes": 45, "source": "ask", "ask": "which palette?"}


def test_a_stuck_row_is_posted_with_the_other_rows(boundaries):
    boundaries.result.stdout = json.dumps([*ROWS, STUCK]).encode()
    code, _ = wake.run_check(boundaries.home)
    assert code == 0
    assert boundaries.open.call_args.args[0].data == boundaries.result.stdout


@pytest.mark.parametrize("changes", [
    {"thread": None}, {"minutes": "45"}, {"source": 1}, {"ask": []}, {"unexpected": "extra field"},
])
def test_a_malformed_stuck_row_rejects_the_whole_batch(boundaries, changes):
    boundaries.result.stdout = json.dumps([*ROWS, {**STUCK, **changes}]).encode()
    code, _ = wake.run_check(boundaries.home)
    assert code == 1
    boundaries.open.assert_not_called()


ROTATION = {**COMMON, "kind": "rotation", "id": "rot-1", "minutes": 7}


def test_a_rotation_row_is_posted_with_the_other_rows(boundaries):
    boundaries.result.stdout = json.dumps([*ROWS, ROTATION]).encode()
    code, _ = wake.run_check(boundaries.home)
    assert code == 0
    assert boundaries.open.call_args.args[0].data == boundaries.result.stdout


def test_uses_the_user_installed_cli_in_utf8_mode(boundaries):
    wake.run_check(boundaries.home)
    boundaries.run.assert_called_once()
    command = boundaries.run.call_args.args[0]
    installed = boundaries.home / ".agents/skills/flowstate/scripts/flowstate.py"
    assert command[1:] == ["-X", "utf8", str(installed), "idle-check", "--json"]


@pytest.mark.parametrize("exit_code", [0, 1, 2, 7])
def test_other_exits_do_not_send_even_with_valid_rows(boundaries, exit_code):
    boundaries.result.returncode = exit_code
    boundaries.result.stderr = URL.encode()
    code, message = wake.run_check(boundaries.home)
    assert (code, URL in message) == (int(exit_code != 0), False)
    boundaries.open.assert_not_called()


@pytest.mark.parametrize("raw", [
    b"bad JSON", b"[]", b"{}", b"[null]", b"\xff",
    b'[{"kind":"unknown", "kind":"idle", "scope":"x", "session":"t3:x", "queued":1,'
    b'"items":[{"id": 7, "priority": 1, "title": "a"}]}]',
])
def test_invalid_output_does_not_send(boundaries, raw):
    boundaries.result.stdout = raw
    code, _ = wake.run_check(boundaries.home)
    assert code == 1
    boundaries.open.assert_not_called()


@pytest.mark.parametrize("index, changes", [
    (0, {"kind": "unknown"}),
    (0, {"scope": []}),
    (0, {"session": 1}),
    (0, {"queued": True}),
    (0, {"items": []}),
    (0, {"items": [{"id": 7, "priority": 1}]}),
    (1, {"answered_via": None}),
    (1, {"id": "7"}),
    (2, {"stage": 1}),
    (2, {"attempt": None}),
    (3, {"successor": None}),
    (3, {"call": {}}),
    (3, {"minutes": 1.5}),
    (3, {"unexpected": "extra field"}),
])
def test_one_invalid_row_rejects_the_whole_batch(boundaries, index, changes):
    rows = list(ROWS)
    rows[index] = {**rows[index], **changes}
    boundaries.result.stdout = json.dumps(rows).encode()
    code, _ = wake.run_check(boundaries.home)
    assert code == 1
    boundaries.open.assert_not_called()


@pytest.mark.parametrize("config", [None, "{}", "[]", 'invalid JSON: ' + URL, '{"coordinator_wake_url": "file:///x"}'])
def test_actionable_output_with_missing_or_invalid_config_reports_the_key(boundaries, config):
    if config is None:
        boundaries.config.unlink()
    else:
        boundaries.config.write_text(config, encoding="utf-8")
    code, message = wake.run_check(boundaries.home)
    assert (code, "coordinator_wake_url" in message, URL in message) == (1, True, False)
    boundaries.open.assert_not_called()


def test_no_actionable_output_needs_no_config(boundaries):
    boundaries.config.unlink()
    boundaries.result.returncode = 0
    code, _ = wake.run_check(boundaries.home)
    assert code == 0
    boundaries.open.assert_not_called()


@pytest.mark.parametrize("error", [HTTPError(URL, 429, URL, {}, None), ValueError(URL), OSError(URL)])
def test_failed_delivery_is_reported_once_without_the_url(boundaries, error):
    boundaries.open.side_effect = error
    code, message = wake.run_check(boundaries.home)
    assert (code, "webhook" in message, URL in message) == (1, True, False)
    boundaries.open.assert_called_once()


def test_post_does_not_follow_a_redirect(boundaries):
    headers = {"location": URL + "/new"}
    boundaries.open.side_effect = HTTPError(URL, 302, "moved", headers, None)
    code, _ = wake.run_check(boundaries.home)
    assert code == 1
    boundaries.open.assert_called_once()
    handler, = boundaries.handlers
    request = boundaries.open.call_args.args[0]
    assert handler.redirect_request(request, None, 302, "moved", headers, URL + "/new") is None


def test_ledger_timeout_does_not_expose_its_output(boundaries):
    boundaries.run.side_effect = subprocess.TimeoutExpired([], 30, output=URL.encode())
    code, message = wake.run_check(boundaries.home)
    assert (code, "idle-check" in message, URL in message) == (1, True, False)
    boundaries.open.assert_not_called()


def test_scheduled_log_records_missing_config_without_a_url(boundaries, monkeypatch):
    boundaries.config.unlink()
    monkeypatch.setattr(wake.Path, "home", lambda: boundaries.home)
    log = boundaries.home / "logs" / "coordinator-idle-wake.log"
    assert wake.main(["--log", str(log)]) == 1
    message = log.read_text(encoding="utf-8")
    assert ("coordinator_wake_url" in message, URL in message) == (True, False)
    boundaries.open.assert_not_called()


@pytest.fixture
def observe(boundaries, monkeypatch):
    """Run the scheduled entry point in detect-only mode and return (exit code, log lines)."""
    monkeypatch.setattr(wake.Path, "home", lambda: boundaries.home)
    log = boundaries.home / "jobs" / "coordinator-idle-wake.log"
    store = boundaries.home / "store"
    store.mkdir()
    (store / "ledger.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("FLOWSTATE_DIR", str(store))

    def run(rows=ROWS):
        boundaries.result.stdout = json.dumps(rows).encode()
        code = wake.main(["--detect-only", "--log", str(log)])
        return code, log.read_text(encoding="utf-8").splitlines()

    return run


def observations(lines):
    return [line for line in lines if "ledger-observation" in line]


def test_detect_only_never_sends_even_with_a_configured_webhook(observe, boundaries):
    observe([*ROWS, STUCK])
    assert (boundaries.open.call_count, boundaries.handlers) == (0, [])


def test_detect_only_logs_a_repeated_observation_once_across_runs(observe):
    observe([ROWS[2]])
    _, lines = observe([{**ROWS[2], "minutes": 35}])
    assert len(observations(lines)) == 1
    assert "not a confirmed missed delivery" in observations(lines)[0]
    assert "observations=1 new=0" in lines[-1]


def test_detect_only_logs_a_different_attempt_as_new(observe):
    observe([ROWS[2]])
    _, lines = observe([{**ROWS[2], "attempt": "7-b"}])
    assert len(observations(lines)) == 2


def test_detect_only_empty_result_is_not_a_clearance(observe, boundaries):
    boundaries.result.returncode = 0
    code, lines = observe()
    assert code == 0
    assert "observations=0 (not a clearance)" in lines[-1]


@pytest.mark.parametrize("exit_code", [1, 2, 7])
def test_detect_only_failed_lookup_is_not_reported_as_zero(observe, boundaries, exit_code):
    boundaries.result.returncode = exit_code
    code, lines = observe()
    assert code == 1
    assert "lookup-unavailable" in lines[-1]
    assert "observations=" not in lines[-1]


def test_detect_only_missing_ledger_is_unavailable_not_zero(observe, boundaries):
    (boundaries.home / "store" / "ledger.json").unlink()
    boundaries.result.returncode = 0
    code, lines = observe()
    assert code == 1
    assert "lookup-unavailable: ledger file not found" in lines[-1]


def test_detect_only_invalid_rows_are_unavailable(observe):
    code, lines = observe([{**ROWS[2], "stage": 1}])
    assert code == 1
    assert "lookup-unavailable" in lines[-1]


def test_detect_only_forgets_a_key_after_the_retention_window(observe, monkeypatch):
    stamps = iter(["2026-01-01T00:00:00+00:00", "2026-02-01T00:00:00+00:00"])
    monkeypatch.setattr(wake, "utc_now", lambda: wake.datetime.fromisoformat(next(stamps)))
    observe([ROWS[2]])
    _, lines = observe([ROWS[2]])
    assert len(observations(lines)) == 2


def test_detect_only_log_is_bounded(observe, monkeypatch):
    monkeypatch.setattr(wake, "MAX_LOG_LINES", 3)
    observe([ROWS[1]])
    _, lines = observe([ROWS[2]])
    assert len(lines) == 3


def test_unwritable_log_directory_does_not_stop_the_sending_check(boundaries, monkeypatch):
    monkeypatch.setattr(wake.Path, "home", lambda: boundaries.home)
    blocker = boundaries.home / "not-a-directory"
    blocker.write_text("", encoding="utf-8")
    code = wake.main(["--log", str(blocker / "wake.log")])
    assert (code, boundaries.open.call_count) == (1, 1)


def test_detect_only_without_a_log_is_refused(boundaries):
    with pytest.raises(SystemExit) as refused:
        wake.main(["--detect-only"])
    assert refused.value.code == 2
    boundaries.open.assert_not_called()
