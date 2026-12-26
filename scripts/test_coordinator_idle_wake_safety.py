"""--wake sends one wake per stalled Lead rotation, whatever overlaps, crashes or moves around it."""

import json
import re
import subprocess
import threading
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import coordinator_idle_wake as wake
from flowstate_core import idle_check, ledger_io
from flowstate_core.store import Fail
from test_coordinator_idle_wake import STALE_SEEN, WAKE_NOW, rotation_entry, wake_ledger

PAST_RETENTION = timedelta(days=wake.RETENTION_DAYS + 6)
THREAD_WAIT_SECONDS = 5  # Bound thread synchronization in the overlap test.
STALLED = wake_ledger(rotations={"rot-1": rotation_entry()})
CLEARED = wake_ledger()


@pytest.fixture
def store(tmp_path, monkeypatch):
    folder = tmp_path / "store"
    folder.mkdir()
    monkeypatch.setenv("FLOWSTATE_DIR", str(folder))
    return folder


@pytest.fixture
def clock(monkeypatch):
    now = [WAKE_NOW]
    monkeypatch.setattr(wake, "utc_now", lambda: now[0])
    return now


@pytest.fixture(autouse=True)
def idle_check_cli(store, clock, monkeypatch):
    """Stand in for the idle-check CLI, so a wake that reads the ledger a second time would show it."""
    def run(cmd, **_):
        rows = idle_check.actionable_rows(ledger_io.load(store / "ledger.json"), clock[0])
        code = wake.EXIT_IDLE_WITH_WORK if rows else 0
        return subprocess.CompletedProcess(cmd, code, json.dumps(rows).encode(), b"")

    monkeypatch.setattr(wake.subprocess, "run", run)


@pytest.fixture(autouse=True)
def recipient(idle_check_cli, monkeypatch):
    """The recipient's thread as `t3 thread show` reports it. Tests put delivered text in it."""
    thread = SimpleNamespace(texts=[], active_run=None, pending=0, exit=0, unreadable=set(), read=[])
    ledger_cli = wake.subprocess.run

    def show(cmd):
        thread.read.append(cmd[-1])
        state = {"activeRunId": thread.active_run, "pendingRequestCount": thread.pending}
        view = {"thread": state, "messages": [{"text": text} for text in thread.texts]}
        code = 1 if cmd[-1] in thread.unreadable else thread.exit
        return subprocess.CompletedProcess(cmd, code, json.dumps(view).encode(), b"")

    monkeypatch.setenv("T3CODE_CLI_PATH", "t3-stub")
    monkeypatch.setattr(wake.subprocess, "run",
                        lambda cmd, **kw: show(cmd) if cmd[1:3] == ["thread", "show"] else ledger_cli(cmd, **kw))
    return thread


@pytest.fixture
def sent(monkeypatch):
    threads = []
    monkeypatch.setattr(wake, "send_wake", lambda thread, text: threads.append(thread) or ("sent", None))
    return threads


@pytest.fixture
def log(tmp_path):
    return tmp_path / "jobs" / "coordinator-idle-wake.log"


@pytest.fixture
def woken_file(log):
    log.parent.mkdir()
    return log.with_suffix(".woken.json")


@pytest.fixture
def run(store, log):
    def go(ledger=None):
        if ledger is not None:
            (store / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
        return wake.main(["--wake", "--log", str(log)])

    return go


def with_orchestrator(ledger, name):
    return json.loads(json.dumps(ledger).replace("orch-fs", name))


@pytest.fixture
def slow_send(monkeypatch):
    """A send that stays in flight until the test releases it."""
    gate = SimpleNamespace(sends=[], entered=threading.Event(), release=threading.Event())

    def send(thread, text):
        gate.sends.append(thread)
        gate.entered.set()
        gate.release.wait(THREAD_WAIT_SECONDS)
        return "sent", None

    monkeypatch.setattr(wake, "send_wake", send)
    return gate


def test_overlapping_runs_send_once(run, slow_send):
    first = threading.Thread(target=run, args=(STALLED,))
    first.start()
    assert slow_send.entered.wait(THREAD_WAIT_SECONDS)
    second = run()
    slow_send.release.set()
    first.join(THREAD_WAIT_SECONDS)
    assert (second, slow_send.sends) == (0, ["orch-fs"])


def test_crash_after_sending_does_not_send_twice(run, recipient, monkeypatch):
    sends = []

    def send_then_crash(thread, text):
        sends.append(thread)
        recipient.texts.append(text)
        raise RuntimeError("crash after delivery")

    monkeypatch.setattr(wake, "send_wake", send_then_crash)
    with pytest.raises(RuntimeError, match="crash after delivery"):
        run(STALLED)
    assert (run(), sends) == (0, ["orch-fs"])


def test_uncertain_send_keeps_the_claim(run, recipient, monkeypatch):
    sends = []

    def timed_out_after_delivery(thread, text):
        sends.append(thread)
        recipient.texts.append(text)
        return "uncertain", "timed out"

    monkeypatch.setattr(wake, "send_wake", timed_out_after_delivery)
    assert (run(STALLED), run(), sends) == (1, 0, ["orch-fs"])


@pytest.fixture
def lost(run, monkeypatch):
    """A first run that claims the stall and dies before its send. Records the sends made after it."""
    texts, sends = [], []

    def crash_before_sending(thread, text):
        texts.append(text)
        raise RuntimeError("crash before send")

    monkeypatch.setattr(wake, "send_wake", crash_before_sending)
    with pytest.raises(RuntimeError, match="crash before send"):
        run(STALLED)
    monkeypatch.setattr(wake, "send_wake", lambda thread, text: sends.append((thread, text)) or ("sent", None))
    return SimpleNamespace(first_text=texts[0], sends=sends)


def delivery_ids(text):
    return re.findall(r"flowstate-wake-[0-9a-f]+", text)


def test_crash_before_sending_is_retried_once_with_the_same_delivery_id(run, lost):
    codes = (run(), run())
    assert (codes, [thread for thread, _ in lost.sends]) == ((0, 0), ["orch-fs"])
    assert delivery_ids(lost.sends[0][1]) == delivery_ids(lost.first_text) != []


def test_retry_finds_a_delivered_message_and_confirms_it_without_sending(run, lost, recipient):
    recipient.texts.append(lost.first_text)
    run()
    recipient.texts.clear()  # A confirmed claim is never looked up again.
    assert (run(), lost.sends) == (0, [])


def test_retry_waits_while_the_recipient_is_mid_run_then_sends(run, lost, recipient):
    recipient.active_run = "run-1"  # A queued message may not be listed yet.
    assert (run(), lost.sends) == (0, [])
    recipient.active_run = None
    assert (run(), [thread for thread, _ in lost.sends]) == (0, ["orch-fs"])


def test_retry_waits_and_reports_when_the_recipient_cannot_be_read(run, lost, recipient, log):
    recipient.exit = 1
    assert (run(), lost.sends) == (1, [])
    assert "wake-unconfirmed: orchestrator t3:orch-fs" in log.read_text(encoding="utf-8")
    recipient.exit = 0
    assert (run(), [thread for thread, _ in lost.sends]) == (0, ["orch-fs"])


def test_unreadable_recipient_that_was_replaced_does_not_hold_the_wake(run, lost, recipient):
    recipient.unreadable = {"orch-fs"}
    assert run(with_orchestrator(STALLED, "orch-2")) == 0
    # Read for the first send, for the claim's readback, then before the send to the replacement.
    assert (recipient.read, [thread for thread, _ in lost.sends]) == (["orch-fs", "orch-fs", "orch-2"], ["orch-2"])


STALE_ORCHESTRATOR = wake_ledger(orch_seen=STALE_SEEN, rotations={"rot-1": rotation_entry()})


@pytest.mark.parametrize("ledger, thread", [(STALLED, "orch-fs"), (STALE_ORCHESTRATOR, "ea-1")],
                         ids=["orchestrator", "ea"])
def test_recipient_waiting_for_input_is_sent_nothing_until_answered(run, sent, recipient, ledger, thread):
    recipient.pending = 1  # `thread send` would become the answer to the pending request.
    held = (run(ledger), list(sent))
    recipient.pending = 0
    assert (held, run(), sent) == ((0, []), 0, [thread])


@pytest.mark.parametrize("field, value", [("exit", 1), ("pending", None)], ids=["show-fails", "no-pending-count"])
def test_fresh_wake_is_kept_while_the_recipient_state_cannot_be_read(run, sent, recipient, log, field, value):
    setattr(recipient, field, value)
    held = (run(STALLED), list(sent))
    assert "wake-held: orchestrator t3:orch-fs: unreadable" in log.read_text(encoding="utf-8")
    recipient.exit, recipient.pending = 0, 0
    assert (held, run(), sent) == ((1, []), 0, ["orch-fs"])


def test_retry_is_held_while_the_recipient_waits_for_input(run, lost, recipient):
    recipient.pending = 1
    held = (run(), list(lost.sends))
    recipient.pending = 0
    assert (held, run(), [thread for thread, _ in lost.sends]) == ((0, []), 0, ["orch-fs"])


TWO_STALLS = wake_ledger(extra_scopes=[("plush", "t3:orch-plush", "t3:lead-p")],
                         rotations={"rot-1": rotation_entry(),
                                    "rot-p": rotation_entry("rot-p", "plush", "t3:lead-p")})


def test_history_cap_never_evicts_a_claim_whose_stall_is_active(run, sent, monkeypatch):
    monkeypatch.setattr(wake, "MAX_SEEN_KEYS", 1)
    run(TWO_STALLS)
    run()  # The eviction happens here; a repeat send shows on the run after.
    assert (run(), sorted(sent)) == (0, ["orch-fs", "orch-plush"])


def test_history_cap_drops_cleared_claims_beyond_the_limit(run, sent, woken_file, monkeypatch):
    monkeypatch.setattr(wake, "MAX_SEEN_KEYS", 1)
    run(TWO_STALLS)
    run(CLEARED)
    assert len(json.loads(woken_file.read_text(encoding="utf-8"))) == 1


def test_claim_is_released_when_the_t3_cli_cannot_be_looked_up(run, woken_file, monkeypatch):
    def broken_config(thread, text):
        raise Fail("config is not valid JSON", 1)

    monkeypatch.setattr(wake, "send_handoff", broken_config)
    assert run(STALLED) == 1
    assert json.loads(woken_file.read_text(encoding="utf-8")) == {}


@pytest.mark.parametrize("payload", [
    "{bad json", "[]", '{"k": "not-a-timestamp"}', '{"k": 123}', "",
], ids=["bad-json", "list", "bad-timestamp", "non-string-value", "empty"])
def test_corrupt_woken_file_sends_nothing_and_is_reported(run, sent, woken_file, capsys, payload):
    woken_file.write_text(payload, encoding="utf-8")
    assert (run(STALLED), sent) == (1, [])
    assert woken_file.read_text(encoding="utf-8") == payload
    assert woken_file.name in capsys.readouterr().err


def test_unreadable_woken_file_sends_nothing_and_is_reported(run, sent, woken_file, capsys):
    woken_file.mkdir()  # A directory at the file's path cannot be read as a file.
    assert (run(STALLED), sent) == (1, [])
    assert woken_file.name in capsys.readouterr().err


def stalled_with_live_owners(now):
    """The same stall seen at `now`: owners still checking in, so a wake would have somewhere to go."""
    seen = (now - timedelta(minutes=20)).isoformat(timespec="seconds")
    return wake_ledger(lead_seen=seen, orch_seen=seen, ea_seen=seen, rotations={"rot-1": rotation_entry()})


def test_stall_persisting_past_retention_is_not_woken_again(run, sent, clock):
    run(STALLED)
    clock[0] += PAST_RETENTION
    assert (run(stalled_with_live_owners(clock[0])), sent) == (0, ["orch-fs"])


def test_long_stall_that_drops_out_of_one_run_is_not_woken_again(run, sent, clock):
    run(STALLED)
    clock[0] += PAST_RETENTION
    run(stalled_with_live_owners(clock[0]))
    run(CLEARED)
    assert (run(stalled_with_live_owners(clock[0])), sent) == (0, ["orch-fs"])


def test_entry_expires_once_its_stall_has_been_gone_past_retention(run, sent, clock, woken_file):
    run(STALLED)
    clock[0] += PAST_RETENTION
    run(CLEARED)
    assert json.loads(woken_file.read_text(encoding="utf-8")) == {}


def test_rotating_only_the_orchestrator_does_not_repeat_the_wake(run, sent):
    run(STALLED)
    assert (run(with_orchestrator(STALLED, "orch-2")), sent) == (0, ["orch-fs"])


def test_stall_woken_through_the_ea_is_not_repeated_to_a_new_orchestrator(run, sent):
    run(wake_ledger(orch_seen=STALE_SEEN, rotations={"rot-1": rotation_entry()}))
    assert (run(with_orchestrator(STALLED, "orch-2")), sent) == (0, ["ea-1"])


def test_next_lead_stalling_under_the_same_stale_orchestrator_wakes_the_ea(run, sent):
    run(wake_ledger(orch_seen=STALE_SEEN, rotations={"rot-1": rotation_entry()}))
    successor = wake_ledger(orch_seen=STALE_SEEN, lead_num=2, lead_session="t3:lead-2",
                            rotations={"rot-2": rotation_entry("rot-2", old="t3:lead-2")})
    assert (run(successor), sent) == (0, ["ea-1", "ea-1"])


def test_lead_registering_under_a_name_is_not_woken_again(run, sent):
    run(STALLED)
    renamed = wake_ledger(lead_session="Atlas t3:lead-1", rotations={"rot-1": rotation_entry()})
    assert (run(renamed), sent) == (0, ["orch-fs"])


def test_lead_transfer_during_a_run_does_not_charge_the_old_stall_to_the_successor(
        run, sent, store, monkeypatch):
    moved = wake_ledger(lead_num=2, lead_session="t3:lead-2")
    real_read, pending = Path.read_text, [json.dumps(moved)]

    def read_then_transfer(path, *args, **kwargs):
        text = real_read(path, *args, **kwargs)
        if path == store / "ledger.json" and pending:
            path.write_text(pending.pop(), encoding="utf-8")
        return text

    monkeypatch.setattr(Path, "read_text", read_then_transfer)
    run(STALLED)
    run(wake_ledger(lead_num=2, lead_session="t3:lead-2", rotations={"rot-2": rotation_entry("rot-2", old="t3:lead-2")}))
    assert sent == ["orch-fs", "orch-fs"]
