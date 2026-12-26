"""A page answer reaches its Lead and Orchestrator, or the page says it did not and tries again (#2116).

Run: python -m pytest scripts/test_looks_delivery.py
Fixtures come from test_looks_wake.py; the relay POST and the T3 send are stubbed.
"""
import json
import os
from datetime import datetime, timedelta, timezone

import pytest

from test_looks_wake import WAKE_PREFIX, batch, home, looks_api, put_with_live_leads, wake_file, wakes  # noqa: F401
from test_looks_api import item, put
from test_looks_wake import clear_recipient  # noqa: F401
import looks_delivery

ORC = "t3:orc"
ORC_KEY = "orchestrator-orc"


@pytest.fixture(autouse=True)
def no_cli(monkeypatch, tmp_path, clear_recipient):
    """A server process outside T3: no CLI variable, and no real launcher or config to discover."""
    monkeypatch.delenv("T3CODE_CLI_PATH", raising=False)
    monkeypatch.delenv("T3CODE_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))


@pytest.mark.parametrize("view", [None, (True, True, [])])
@pytest.mark.parametrize("relay", [True, False])
def test_held_leg_waits_for_clear_retry(home, monkeypatch, view, relay):
    from flowstate_core import coordinator_handoffs

    put_with_live_leads(home, [item(1)])
    sent = launcher(home)
    posts = []
    if relay:
        wake_file(home, "demo-app", WAKE_PREFIX + "tok")
    monkeypatch.setattr(looks_api, "wake_post", lambda url, payload: posts.append(url) or 200)
    monkeypatch.setattr(coordinator_handoffs, "read_thread", lambda thread, count: view)
    assert batch((1, "yes"))["woken"] == []
    assert problems() and not posts and not sent.exists()
    view = (False, False, [])
    assert looks_delivery.retry(later()) == ["demo-app"]
    assert problems() == []


def launcher(home, exit_code=0):
    """The CLI launcher the desktop app writes; it logs each call to sent.txt beside itself."""
    folder = home / ".t3" / "bin"
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        path, text = folder / "t3.cmd", f'@echo off\necho %*>>"%~dp0sent.txt"\nexit /b {exit_code}\n'
    else:
        path, text = folder / "t3", f'#!/bin/sh\necho "$@" >>"$(dirname "$0")/sent.txt"\nexit {exit_code}\n'
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return folder / "sent.txt"


def test_a_server_without_the_cli_variable_sends_both_legs_through_the_launcher(home):
    sent = launcher(home)
    with_orchestrator(home)

    batch((1, "yes"))

    assert (sent.read_text().splitlines(), problems()) == (
        ["thread send --json current -", "thread send --json orc -"], [])


def test_a_failing_launcher_is_recorded_and_retried(home):
    sent = launcher(home, exit_code=1)
    put_with_live_leads(home, [item(1)])

    batch((1, "yes"))
    before = problems()
    looks_delivery.retry(later())

    assert (before, len(sent.read_text().splitlines())) == (
        ["Not delivered to the Lead: " + looks_delivery.NO_ROUTE + ". Retrying."], 2)


def later(hours=1):
    return datetime.now(timezone.utc) + timedelta(hours=hours)


def ledger_file(home):
    return home / "store" / "ledger.json"


def problems(item_id=1):
    rows = looks_api.build_payload()["answered"]
    return next(r for r in rows if r["id"] == item_id)["delivery_problem"]


def with_orchestrator(home):
    put_with_live_leads(home, [item(1)])
    data = json.loads(ledger_file(home).read_text(encoding="utf-8"))
    data["coordinators"] = {ORC: {"session": ORC, "seen": "9999-01-01"}}
    data["conductors"]["demo-app"]["coordinator"] = ORC
    ledger_file(home).write_text(json.dumps(data), encoding="utf-8")


def test_an_undelivered_answer_is_shown_with_its_reason(home, wakes):
    put_with_live_leads(home, [item(1)])

    batch((1, "yes"))

    assert problems() == ["Not delivered to the Lead: no wake is bound to its thread and the direct T3 send "
                          "did not go through. Retrying."]


def test_a_retry_wakes_the_lead_once_its_wake_is_bound_and_clears_the_problem(home, wakes):
    put_with_live_leads(home, [item(1)])
    batch((1, "yes"))
    wake_file(home, "demo-app", WAKE_PREFIX + "tok")

    looks_delivery.retry(later(1))
    looks_delivery.retry(later(2))

    assert (list(wakes), problems()) == ([(WAKE_PREFIX + "tok", {"repo": "demo-app", "count": 1})], [])


def test_an_answer_with_no_live_lead_reaches_the_lead_that_registers_later(home, wakes):
    put(home, [item(1)])
    batch((1, "yes"))
    before = problems()
    data = json.loads(ledger_file(home).read_text(encoding="utf-8"))
    data["conductors"] = {"demo-app": {"session": "t3:current", "seen": "9999-01-01"}}
    ledger_file(home).write_text(json.dumps(data), encoding="utf-8")
    wake_file(home, "demo-app", WAKE_PREFIX + "tok")

    looks_delivery.retry(later())

    assert before == ["Not delivered to the Lead: no live Lead is registered. Retrying."]
    assert problems() == []


def test_a_retry_leaves_an_answer_the_lead_already_acted_on(home, wakes):
    put_with_live_leads(home, [item(1)])
    batch((1, "yes"))
    data = json.loads(ledger_file(home).read_text(encoding="utf-8"))
    data["items"][0]["acted_at"] = "9999-01-01T00:00:00Z"
    ledger_file(home).write_text(json.dumps(data), encoding="utf-8")
    wake_file(home, "demo-app", WAKE_PREFIX + "tok")

    looks_delivery.retry(later())

    assert (list(wakes), problems()) == ([], [])


def test_an_orchestrator_that_cannot_be_reached_is_shown_apart_from_the_lead(home, wakes):
    with_orchestrator(home)
    wake_file(home, "demo-app", WAKE_PREFIX + "tok")

    batch((1, "yes"))

    assert problems() == ["Not delivered to the Orchestrator: no wake is bound to its thread and the direct T3 send "
                          "did not go through. Retrying."]


def test_a_bound_orchestrator_wake_delivers_to_the_orchestrator(home, wakes):
    with_orchestrator(home)
    wake_file(home, "demo-app", WAKE_PREFIX + "lead")
    wake_file(home, ORC_KEY, WAKE_PREFIX + "orc", thread="orc")

    batch((1, "yes"))

    assert [url for url, _ in wakes] == [WAKE_PREFIX + "lead", WAKE_PREFIX + "orc"]
    assert problems() == []


@pytest.mark.parametrize("bound, note", [
    ("old", "No wake is bound to the current Lead thread: an answer may not start its turn."),
    ("current", ""),
])
def test_an_open_card_says_when_the_leads_wake_is_not_bound(home, wakes, bound, note):
    put_with_live_leads(home, [item(1)])
    wake_file(home, "demo-app", WAKE_PREFIX + "tok", thread=bound)

    assert looks_api.build_payload()["open"][0]["wake_note"] == note


UNCONFIRMED = "Delivery to the Lead is not confirmed yet. Retrying; it may arrive twice."


@pytest.fixture
def lost_save(monkeypatch):
    """The outcome save times out until `lost_save.undo()`."""
    def timeout(*_):
        raise TimeoutError("ledger lock")
    with monkeypatch.context() as patch:
        patch.setattr(looks_delivery, "save", timeout)
        yield patch
    looks_delivery.forget_unsaved()


def test_an_answer_is_stored_with_its_delivery_still_to_do(home, wakes, monkeypatch):
    put_with_live_leads(home, [item(1)])
    monkeypatch.setattr(looks_delivery, "deliver", lambda *_: [])

    batch((1, "yes"))

    assert problems() == [UNCONFIRMED]


def test_a_lost_outcome_save_is_retried_without_a_second_send(home, wakes, lost_save):
    put_with_live_leads(home, [item(1)])
    wake_file(home, "demo-app", WAKE_PREFIX + "tok")
    out = batch((1, "yes"))
    lost_save.undo()

    looks_delivery.retry(later())

    stored = json.loads(ledger_file(home).read_text(encoding="utf-8"))["items"][0]["delivery"]["legs"]
    assert (out["woken"], len(wakes), stored) == (["demo-app"], 1, {"lead": ""})


def test_a_restart_after_a_lost_outcome_save_sends_again(home, wakes, lost_save):
    put_with_live_leads(home, [item(1)])
    wake_file(home, "demo-app", WAKE_PREFIX + "tok")
    batch((1, "yes"))
    lost_save.undo()
    looks_delivery.forget_unsaved()

    looks_delivery.retry(later())

    assert (len(wakes), problems()) == (2, [])


def test_a_retry_id_collected_before_the_answer_was_acted_on_sends_nothing(home, wakes):
    put_with_live_leads(home, [item(1)])
    batch((1, "yes"))
    data = json.loads(ledger_file(home).read_text(encoding="utf-8"))
    data["items"][0]["acted_at"] = "9999-01-01T00:00:00Z"
    ledger_file(home).write_text(json.dumps(data), encoding="utf-8")
    wake_file(home, "demo-app", WAKE_PREFIX + "tok")

    looks_delivery.deliver({1})

    assert list(wakes) == []


def test_an_unreadable_wake_url_marks_only_its_own_card(home, wakes):
    put_with_live_leads(home, [item(1, repo="a"), item(2, repo="b")])
    for repo in "ab":
        wake_file(home, repo, WAKE_PREFIX + "tok")
    (home / "store" / "wake" / "a.url").write_bytes(b"\xff\xfe\x00bad")

    notes = {row["repo"]: row["wake_note"] for row in looks_api.build_payload()["open"]}

    assert notes == {"a": "No wake is bound to the current Lead thread: an answer may not start its turn.", "b": ""}
