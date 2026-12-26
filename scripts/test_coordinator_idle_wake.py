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
from flowstate_core.conductor_registry import ROOT_MARK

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


WAKE_NOW = wake.datetime.now(wake.timezone.utc).replace(microsecond=0)
FRESH_SEEN = (WAKE_NOW - wake.timedelta(minutes=20)).isoformat(timespec="seconds")
STALE_SEEN = (WAKE_NOW - wake.timedelta(days=6)).isoformat(timespec="seconds")
STUCK_ROTATION_CREATED = (WAKE_NOW - wake.timedelta(minutes=15)).isoformat(timespec="seconds")
UNSETTLED_AT = (WAKE_NOW - wake.timedelta(minutes=20)).isoformat(timespec="seconds")
QUEUED_ITEM = {"id": 7, "repo": "flowstate", "state": "queued", "priority": 1, "title": "Résumé"}


def rotation_entry(rot_id="rot-1", scope="flowstate", old="t3:lead-1", **extra):
    return {"id": rot_id, "scope": scope, "old": old, "created": STUCK_ROTATION_CREATED, **extra}


def wake_ledger(*, lead_seen=FRESH_SEEN, orch_seen=FRESH_SEEN, ea_seen=FRESH_SEEN, lead_num=1,
                lead_session="t3:lead-1", rotations=None, reports_to="t3:ea-1", extra_scopes=(),
                items=(), settled=None):
    conductors = {"flowstate": {"session": lead_session, "seen": lead_seen, "lead": lead_num,
                                "predecessor": "t3:orch-fs", "project_binding": "proj-fs"}}
    orch_entry = {"session": "t3:orch-fs", "seen": orch_seen, "root": ROOT_MARK, "project_binding": "proj-fs"}
    coordinators = {"t3:orch-fs": {**orch_entry, **({"reports_to": reports_to} if reports_to else {})}}
    bindings = {"flowstate": "t3:orch-fs"}
    for scope, orch, lead in extra_scopes:
        conductors[scope] = {"session": lead, "seen": FRESH_SEEN, "lead": 1,
                             "predecessor": orch, "project_binding": f"proj-{scope}"}
        coordinators[orch] = {"session": orch, "seen": FRESH_SEEN, "root": ROOT_MARK,
                              "project_binding": f"proj-{scope}", "reports_to": "t3:ea-1"}
        bindings[scope] = orch
    executives = {"t3:ea-1": {"session": "t3:ea-1", "seen": ea_seen, "root": ROOT_MARK}} if ea_seen else {}
    return {"conductors": conductors, "coordinators": coordinators, "coordinator_bindings": bindings,
            "executives": executives, "lead_rotations": rotations or {}, "items": list(items),
            "settled": settled or {}, "attempts": {}}


@pytest.fixture
def wake_store(boundaries, monkeypatch):
    """An empty ledger folder under the fake home."""
    store = boundaries.home / "store"
    store.mkdir()
    monkeypatch.setattr(wake.Path, "home", lambda: boundaries.home)
    monkeypatch.setenv("FLOWSTATE_DIR", str(store))
    return store


@pytest.fixture
def wake_sent(monkeypatch):
    """Record (thread, text) per send to recipients that are idle with nothing pending."""
    sent = []
    monkeypatch.setattr(wake, "send_wake", lambda thread, text: sent.append((thread, text)) or ("sent", None))
    monkeypatch.setattr(wake, "read_recipient", lambda thread: (False, False, []))
    return sent


@pytest.fixture
def wake_env(boundaries, wake_store, wake_sent, monkeypatch):
    monkeypatch.setattr(wake, "utc_now", lambda: WAKE_NOW)
    log, store, sent = boundaries.home / "jobs" / "coordinator-idle-wake.log", wake_store, wake_sent

    def run(ledger):
        (store / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
        return wake.main(["--wake", "--log", str(log)]), list(sent), log.read_text(encoding="utf-8").splitlines()

    return run, sent


def test_wake_sends_to_owning_orchestrator_once_for_stuck_rotation(wake_env):
    run, _ = wake_env
    ledger = wake_ledger(rotations={"rot-1": rotation_entry()})
    code, sent, _ = run(ledger)
    assert code == 0 and len(sent) == 1
    assert sent[0][0] == "orch-fs" and "rot-1" in sent[0][1]
    assert "ea-1" not in [thread for thread, _ in sent]


def test_wake_does_not_repeat_for_the_same_lead_rotation(wake_env):
    run, _ = wake_env
    first = wake_ledger(rotations={"rot-1": rotation_entry()})
    second = wake_ledger(rotations={"rot-1": rotation_entry()}, items=[QUEUED_ITEM])
    run(first)
    code, sent, _ = run(second)
    assert code == 0 and len(sent) == 1


def test_wake_fires_again_after_in_place_refresh_completes(wake_env):
    run, _ = wake_env
    first = wake_ledger(rotations={"rot-1": rotation_entry()})
    run(first)
    second = wake_ledger(rotations={
        "rot-1": rotation_entry(restored_in_place=FRESH_SEEN),
        "rot-2": rotation_entry("rot-2"),
    })
    code, sent, _ = run(second)
    assert code == 0 and [thread for thread, _ in sent] == ["orch-fs", "orch-fs"]


def test_wake_fires_again_after_lead_rotates_to_a_new_thread(wake_env):
    run, _ = wake_env
    run(wake_ledger(lead_num=1, lead_session="t3:lead-1", items=[QUEUED_ITEM]))
    code, sent, _ = run(wake_ledger(lead_num=2, lead_session="t3:lead-2", items=[QUEUED_ITEM]))
    assert code == 0 and [thread for thread, _ in sent] == ["orch-fs", "orch-fs"]


def test_wake_routes_each_project_to_its_own_orchestrator(wake_env):
    run, _ = wake_env
    ledger = wake_ledger(
        extra_scopes=[("plush", "t3:orch-plush", "t3:lead-p")],
        rotations={"rot-1": rotation_entry(), "rot-p": rotation_entry("rot-p", "plush", "t3:lead-p")},
    )
    code, sent, _ = run(ledger)
    by_thread = dict(sent)
    assert code == 0 and set(by_thread) == {"orch-fs", "orch-plush"}
    assert "rot-1" in by_thread["orch-fs"] and "rot-p" not in by_thread["orch-fs"]
    assert "rot-p" in by_thread["orch-plush"] and "rot-1" not in by_thread["orch-plush"]


def test_wake_wakes_orchestrator_not_ea_for_a_stopped_lead(wake_env):
    run, _ = wake_env
    code, sent, _ = run(wake_ledger(lead_seen=STALE_SEEN, orch_seen=FRESH_SEEN, items=[QUEUED_ITEM]))
    assert code == 0 and [thread for thread, _ in sent] == ["orch-fs"]


def test_wake_wakes_ea_once_when_the_orchestrator_itself_is_stuck(wake_env):
    run, _ = wake_env
    ledger = wake_ledger(orch_seen=STALE_SEEN, rotations={"rot-1": rotation_entry()})
    code1, sent1, _ = run(ledger)
    code2, sent2, _ = run(ledger)
    assert (code1, code2) == (0, 0)
    assert [thread for thread, _ in sent1] == ["ea-1"] and len(sent2) == 1
    assert "t3:orch-fs" in sent1[0][1]


def test_wake_does_not_wake_anyone_for_unsettled_only_rows(wake_env):
    run, _ = wake_env
    ledger = wake_ledger(settled={"t3:lead-0": {"scope": "flowstate", "settled": UNSETTLED_AT}})
    code, sent, _ = run(ledger)
    assert code == 0 and sent == []


def test_wake_retries_on_next_run_when_send_is_pending(wake_env, monkeypatch):
    run, sent = wake_env
    outcomes = iter([("pending", "T3 CLI unavailable"), ("sent", None)])
    monkeypatch.setattr(wake, "send_wake", lambda t, msg: sent.append((t, msg)) or next(outcomes))
    ledger = wake_ledger(rotations={"rot-1": rotation_entry()})
    assert run(ledger)[0] == 1
    assert run(ledger)[0] == 0 and len(sent) == 2


@pytest.mark.parametrize("argv", [
    ["--wake"],
    ["--wake", "--detect-only", "--log", "a.log"],
], ids=["missing-log", "both-modes"])
def test_wake_without_a_log_or_with_detect_only_is_refused(boundaries, argv):
    with pytest.raises(SystemExit) as refused:
        wake.main(argv)
    assert refused.value.code == 2


def test_scheduled_job_uses_wake_mode_on_existing_20_minute_job():
    jobs_text = (wake.Path(__file__).resolve().with_name("jobs.ps1")).read_text(encoding="utf-8")
    start = jobs_text.index('Name = "coordinator-idle-wake"')
    block = jobs_text[start:jobs_text.index("},", start)]
    assert "--wake" in block and "--detect-only" not in block
    assert "EveryMinutes = 20" in block
