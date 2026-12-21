"""#1841: `greet`, `idle-check` and `brief` flag a Lead stuck on an unanswered ask and hint an Orchestrator rotation."""
import json
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from _fresh_helpers import FLOWSTATE

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate import main  # noqa: E402
from flowstate_core import idle_check, stuck_queue  # noqa: E402
from flowstate_core.constants import (  # noqa: E402
    EXIT_IDLE_WITH_WORK, ORCHESTRATOR_ROTATE_ITEMS, ORCHESTRATOR_ROTATE_RUNS, STUCK_ASK_MINUTES)
from flowstate_core.conductor_registry import ROOT_MARK  # noqa: E402
from flowstate_core.greet import greeting_sections  # noqa: E402
from flowstate_core.ledger_brief import OPEN_STATES  # noqa: E402

ASKING = OPEN_STATES[0]  # the state of an item parked for the Owner
COORDINATOR = "t3:coord-1"
LEAD = "t3:lead-1"
NOW = datetime.now(timezone.utc)


def ago(minutes):
    return (NOW - timedelta(minutes=minutes)).isoformat()


def ledger_data(items=(), activity=None, attempts=None, coordinator=None):
    entry = {"session": LEAD, "predecessor": COORDINATOR, "seen": ago(1)}
    if activity is not None:
        entry["last_activity"] = ago(activity)
    return {"coordinators": {COORDINATOR: dict({"session": COORDINATOR, "seen": ago(1), "root": ROOT_MARK}, **(coordinator or {}))},
            "conductors": {"plush": entry}, "items": list(items), "attempts": attempts or {}}


def row(number, **fields):
    return dict({"id": number, "repo": "plush", "state": "queued", "priority": 2, "title": f"task {number}",
                 "from": "", "owner": "", "branch": "", "note": "", "updated": ago(60), "started": ago(60)}, **fields)


def ask(number=7, minutes=STUCK_ASK_MINUTES + 15, **fields):
    return row(number, **dict({"state": ASKING, "question": "which palette?", "updated": ago(minutes),
                               "started": ago(minutes)}, **fields))


def stuck_rows(data, **kwargs):
    return [row for row in stuck_queue.stuck_leads(data, NOW, **kwargs)]


@pytest.fixture
def store(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)
    monkeypatch.setattr(idle_check, "datetime", SimpleNamespace(now=lambda _: NOW))

    def run(data, *argv):
        (tmp_path / "ledger.json").write_text(json.dumps(data), encoding="utf-8")
        code = main(list(argv))
        return code, capsys.readouterr().out

    return run


def test_open_ask_past_the_threshold_flags_the_lead_with_key_thread_and_minutes():
    row, = stuck_rows(ledger_data([ask(minutes=STUCK_ASK_MINUTES + 15)], activity=STUCK_ASK_MINUTES + 15))

    assert (row["kind"], row["scope"], row["session"], row["thread"]) == ("stuck", "plush", LEAD, "lead-1")
    assert row["minutes"] >= STUCK_ASK_MINUTES + 15 and row["ask"] == "which palette?"


@pytest.mark.parametrize("data", [
    ledger_data([ask(minutes=STUCK_ASK_MINUTES - 10)], activity=STUCK_ASK_MINUTES - 10),
    ledger_data([ask(minutes=STUCK_ASK_MINUTES + 15)], activity=2),
    ledger_data([ask(minutes=STUCK_ASK_MINUTES + 15, answer="blue")], activity=STUCK_ASK_MINUTES + 15),
    ledger_data([ask(), row(8, state="running")], activity=STUCK_ASK_MINUTES + 15),
    ledger_data([ask(repo="elsewhere")], activity=STUCK_ASK_MINUTES + 15),
], ids=["inside-threshold", "recent-activity", "answered", "lead-has-running-work", "other-scope"])
def test_no_flag_when_the_ask_is_fresh_the_lead_is_active_or_the_ask_is_answered(data):
    assert stuck_rows(data) == []


def test_a_stale_registration_is_not_flagged():
    data = ledger_data([ask()], activity=STUCK_ASK_MINUTES + 15)
    data["conductors"]["plush"]["seen"] = "2000-01-01T00:00:00+00:00"

    assert stuck_rows(data) == []


def test_last_activity_defaults_to_the_registration_seen_stamp():
    data = ledger_data([ask(minutes=STUCK_ASK_MINUTES + 15)])
    data["conductors"]["plush"]["seen"] = ago(STUCK_ASK_MINUTES + 20)

    row, = stuck_rows(data)

    assert row["minutes"] >= STUCK_ASK_MINUTES + 15


def test_idle_after_stating_it_is_blocked_on_an_input_is_flagged():
    note = ask(state="blocked", question="", note="blocked on an input: the API key", minutes=STUCK_ASK_MINUTES + 20)

    row, = stuck_rows(ledger_data([note], activity=STUCK_ASK_MINUTES + 20))

    assert row["source"] == "blocked" and "API key" in row["ask"]


def test_a_blocked_item_with_an_unrelated_note_is_not_an_ask():
    quota = ask(state="blocked", question="", note="Codex quota until 11:15 PM", minutes=STUCK_ASK_MINUTES + 20)

    assert stuck_rows(ledger_data([quota], activity=STUCK_ASK_MINUTES + 20)) == []


@pytest.mark.parametrize("text", ["Should I use the blue palette?", "I am blocked on an input from you."])
def test_the_thread_reader_flags_a_last_message_that_asks_with_no_reply(text):
    seen = []

    def reader(token):
        seen.append(token)
        return {"role": "assistant", "text": text, "at": ago(STUCK_ASK_MINUTES + 5)}

    row, = stuck_rows(ledger_data(), reader=reader)

    assert seen == [LEAD] and (row["source"], row["ask"]) == ("thread", text)
    assert row["minutes"] >= STUCK_ASK_MINUTES + 5


@pytest.mark.parametrize("message", [
    {"role": "user", "text": "blue", "at": ago(STUCK_ASK_MINUTES + 5)},
    {"role": "assistant", "text": "Done, landed.", "at": ago(STUCK_ASK_MINUTES + 5)},
    {"role": "assistant", "text": "Should I?", "at": ago(2)},
    None,
], ids=["user-replied", "not-an-ask", "inside-threshold", "unreadable"])
def test_the_thread_reader_overrides_the_ledger_when_it_reports_no_open_ask(message):
    data = ledger_data([ask()], activity=STUCK_ASK_MINUTES + 15)

    rows = stuck_rows(data, reader=lambda token: message)

    assert [r["source"] for r in rows] == (["ask"] if message is None else [])


def test_idle_check_lists_the_stuck_lead_and_exits_nonzero(store):
    code, out = store(ledger_data([ask()], activity=STUCK_ASK_MINUTES + 15), "idle-check", "--json")

    row, = [r for r in json.loads(out) if r["kind"] == "stuck"]
    assert code == EXIT_IDLE_WITH_WORK and (row["scope"], row["thread"]) == ("plush", "lead-1")


def test_idle_check_text_names_the_lead_thread_and_minutes(store):
    _, out = store(ledger_data([ask(minutes=STUCK_ASK_MINUTES + 15)], activity=STUCK_ASK_MINUTES + 15), "idle-check")

    assert f"plush  {LEAD}  stuck {STUCK_ASK_MINUTES + 15} min on open ask: which palette?" in out


def test_brief_leads_with_the_stuck_flag(store):
    _, out = store(ledger_data([ask()], activity=STUCK_ASK_MINUTES + 15), "brief")

    assert out.splitlines()[0].startswith("flag: plush Lead thread lead-1 stuck")


def test_brief_for_another_key_omits_the_flag(store):
    data = ledger_data([ask()], activity=STUCK_ASK_MINUTES + 15)
    data["conductors"]["other"] = {"session": "t3:lead-2", "predecessor": COORDINATOR, "seen": ago(1)}

    _, out = store(data, "brief", "--repo", "other")

    assert "Lead thread" not in out


def test_greet_shows_the_stuck_flag_under_lead_alarms(tmp_path):
    sections = greeting_sections(tmp_path, None, ledger_data([ask()], activity=STUCK_ASK_MINUTES + 15))

    assert sections[0][0] == "Lead alarms" and "plush Lead thread lead-1 stuck" in sections[0][1]


def busy_orchestrator(runs, items, hours=13):
    attempts = {f"a{n}": {"outcome": "accepted", "started": ago(60), "expected": {"scope": "plush"}} for n in range(runs)}
    work = [row(n, state="landed") for n in range(items)]
    return ledger_data(work, attempts=attempts, coordinator={"registered": ago(hours * 60)})


def test_rotation_hint_names_the_orchestrator_when_runs_pass_the_threshold():
    hint, = stuck_queue.rotation_hints(busy_orchestrator(ORCHESTRATOR_ROTATE_RUNS, 3), NOW)

    assert (hint["session"], hint["runs"], hint["items"]) == (COORDINATOR, ORCHESTRATOR_ROTATE_RUNS, 3)


def test_rotation_hint_names_the_orchestrator_when_items_pass_the_threshold():
    hint, = stuck_queue.rotation_hints(busy_orchestrator(2, ORCHESTRATOR_ROTATE_ITEMS), NOW)

    assert hint["items"] == ORCHESTRATOR_ROTATE_ITEMS


@pytest.mark.parametrize("data", [
    busy_orchestrator(ORCHESTRATOR_ROTATE_RUNS - 1, ORCHESTRATOR_ROTATE_ITEMS - 1),
    ledger_data([], attempts={f"a{n}": {"started": ago(1), "expected": {"scope": "plush"}}
                              for n in range(ORCHESTRATOR_ROTATE_RUNS)}),
], ids=["below-both", "no-registered-stamp"])
def test_no_rotation_hint_below_the_thresholds_or_without_a_registration_stamp(data):
    assert stuck_queue.rotation_hints(data, NOW) == []


def test_runs_before_the_registration_do_not_count():
    data = busy_orchestrator(ORCHESTRATOR_ROTATE_RUNS, 0, hours=0)
    data["coordinators"][COORDINATOR]["registered"] = ago(1)

    assert stuck_queue.rotation_hints(data, NOW) == []


def test_the_counts_accessor_is_pluggable():
    hint, = stuck_queue.rotation_hints(ledger_data(), NOW, counts=lambda data, token, scopes: (ORCHESTRATOR_ROTATE_RUNS, 0))

    assert hint["runs"] == ORCHESTRATOR_ROTATE_RUNS


def test_idle_check_prints_the_hint_but_a_hint_alone_does_not_fail_the_sweep(store):
    code, out = store(busy_orchestrator(ORCHESTRATOR_ROTATE_RUNS, 0), "idle-check")

    assert code == 0 and f"rotate Orchestrator {COORDINATOR}: {ORCHESTRATOR_ROTATE_RUNS} runs" in out


def test_idle_check_json_stays_valid_for_the_orchestrator_wake_with_a_stuck_row_and_a_hint(store):
    sys.path.insert(0, str(FLOWSTATE.parents[2] / "scripts"))
    import coordinator_idle_wake as wake
    data = busy_orchestrator(ORCHESTRATOR_ROTATE_RUNS, 0)
    data["items"].append(ask(minutes=STUCK_ASK_MINUTES + 15))
    data["conductors"]["plush"]["last_activity"] = ago(STUCK_ASK_MINUTES + 15)

    code, out = store(data, "idle-check", "--json")

    kinds = {r["kind"] for r in json.loads(out)}
    assert code == EXIT_IDLE_WITH_WORK and "stuck" in kinds and wake.valid_output(out.encode())


def test_brief_and_greet_carry_the_rotation_hint(store, tmp_path):
    data = busy_orchestrator(ORCHESTRATOR_ROTATE_RUNS, 0)
    _, out = store(data, "brief")

    assert out.splitlines()[0].startswith(f"rotate Orchestrator {COORDINATOR}")
    assert any(f"rotate Orchestrator {COORDINATOR}" in line for line in greeting_sections(tmp_path, None, data)[0])


def test_register_coordinator_stamps_registered_once(monkeypatch):
    from flowstate_core.conductor_registry import register_coordinator
    monkeypatch.setenv("T3CODE_THREAD_ID", COORDINATOR.removeprefix("t3:"))
    data = {"coordinators": {}, "settled": {}}

    register_coordinator(data, COORDINATOR, "2026-12-19T01:00:00+00:00")
    register_coordinator(data, COORDINATOR, "2026-12-19T09:00:00+00:00")

    assert data["coordinators"][COORDINATOR]["registered"] == "2026-12-19T01:00:00+00:00"
    assert data["coordinators"][COORDINATOR]["seen"] == "2026-12-19T09:00:00+00:00"
