"""A Coordinator's own ledger calls keep its registration live (#1531)."""
from contextlib import nullcontext

import pytest

from flowstate_core import coordinator_seen as subject, ledger_io
from flowstate_core.conductor_registry import Fail

TOKEN = "t3:coord-thread"
OLD = "2026-12-11T11:00:00Z"
STALE = "2026-12-10T12:51:00Z"
NOW = "2026-12-11T13:00:00Z"
JUST_NOW = "2026-12-11T12:59:30Z"


def ledger(seen=OLD, **extra):
    return {"coordinators": {TOKEN: {"root": "root", "session": TOKEN, "seen": seen}}, **extra}


def renew(data, thread="coord-thread", now=NOW):
    saved = []
    subject.renew(lambda: nullcontext(), lambda: data, saved.append, lambda: now, {"T3CODE_THREAD_ID": thread})
    return saved


def test_a_call_from_the_registered_coordinator_renews_last_seen():
    data = ledger()

    saved = renew(data)

    assert data["coordinators"][TOKEN]["seen"] == NOW
    assert saved == [data]


def test_a_recent_registration_is_not_rewritten():
    data = ledger(seen=JUST_NOW)

    saved = renew(data)

    assert data["coordinators"][TOKEN]["seen"] == JUST_NOW
    assert saved == []


@pytest.mark.parametrize("thread", ["someone-else", "", "delegated-task:worker"])
def test_other_threads_never_touch_a_registration(thread):
    data = ledger()

    saved = renew(data, thread=thread)

    assert data["coordinators"][TOKEN]["seen"] == OLD
    assert saved == []


def test_a_settled_coordinator_is_not_revived():
    data = ledger(settled={TOKEN: {"coordinator_successor": "t3:next"}})

    saved = renew(data)

    assert data["coordinators"][TOKEN]["seen"] == OLD
    assert saved == []


def test_a_stale_coordinator_is_not_revived():
    data = ledger(seen=STALE)

    saved = renew(data)

    assert data["coordinators"][TOKEN]["seen"] == STALE
    assert saved == []


def test_an_unregistered_thread_never_takes_the_lock():
    def forbidden():
        raise AssertionError("the lock must not be taken")

    subject.renew(forbidden, lambda: {"coordinators": {}}, lambda data: None, lambda: NOW, {"T3CODE_THREAD_ID": "coord-thread"})


def test_a_renewal_failure_never_breaks_the_command():
    def broken():
        raise OSError("ledger locked")

    subject.renew(broken, lambda: ledger(), lambda data: None, lambda: NOW, {"T3CODE_THREAD_ID": "coord-thread"})


def test_a_ledger_error_during_renewal_never_breaks_the_command():
    def broken():
        raise Fail("ledger is not valid JSON", 2)

    subject.renew(lambda: nullcontext(), broken, lambda data: None, lambda: NOW, {"T3CODE_THREAD_ID": "coord-thread"})


@pytest.mark.parametrize("data", [[], None, "ledger", 1])
def test_non_object_ledger_is_not_written(data):
    assert renew(data) == []


def test_non_object_ledger_file_is_not_written(tmp_path):
    path = tmp_path / "ledger.json"
    path.write_text("[]", encoding="utf-8")
    saved = []

    subject.renew(nullcontext, lambda: ledger_io.load(path), saved.append,
                  lambda: NOW, {"T3CODE_THREAD_ID": "coord-thread"})

    assert saved == []


@pytest.mark.parametrize("clock", ["2026-12-11T13:00:00", "2026-12-11T08:00:00-05:00"])
def test_renewal_stores_utc_with_z_suffix(clock):
    data = ledger()

    assert renew(data, now=clock) == [data]
    assert data["coordinators"][TOKEN]["seen"] == NOW


def test_renewal_treats_legacy_naive_seen_as_utc():
    data = ledger(seen="2026-12-11T11:00:00")

    assert renew(data) == [data]
    assert data["coordinators"][TOKEN]["seen"] == NOW
