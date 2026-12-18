"""A retired Lead's T3 thread must be settled: launch/handoff print the call, idle-check flags a missed one (#1508)."""
import json
import sys
from datetime import datetime, timedelta, timezone

import pytest
from _fresh_helpers import FLOWSTATE

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate import main  # noqa: E402
from flowstate_core.constants import EXIT_IDLE_WITH_WORK, UNSETTLED_GRACE_MINUTES, UNSETTLED_WINDOW_HOURS  # noqa: E402

COORDINATOR = "t3:coord-1"
CALL = "settle: t3_thread_organize action=settle threadId=lead-1"


def stamp(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def ledger(settled=None):
    seen = stamp(0)
    return {"coordinators": {COORDINATOR: {"session": COORDINATOR, "seen": seen, "root": "--david"[2:]}},
            "conductors": {"plush": {"session": "t3:lead-2", "seen": seen, "predecessor": "t3:lead-1", "path": "x"}},
            "settled": settled if settled is not None else {}, "items": [], "attempts": {}}


def retired(minutes=11, **fields):
    return {"t3:lead-1": dict({"session": "t3:lead-1", "scope": "plush", "settled": stamp(minutes)}, **fields)}


@pytest.fixture
def cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)

    def run(data, *argv):
        (tmp_path / "ledger.json").write_text(json.dumps(data), encoding="utf-8")
        code = main(list(argv))
        out = capsys.readouterr()
        run.err = out.err
        return code, out.out, json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))
    return run


def live_lead(data):
    data["conductors"]["plush"] = {"session": "t3:lead-1", "seen": stamp(0), "predecessor": COORDINATOR, "path": "x"}
    return data


def test_launch_replace_prints_the_retired_thread_and_the_settle_call(cli):
    argv = ("launch", "--by", COORDINATOR, "--to", "t3:lead-2", "--repo", "plush", "--replace", "--note", "n")

    _, out, _ = cli(live_lead(ledger()), *argv)

    assert "retired thread: lead-1" in out and CALL in out


def with_answers(data):
    answered = {"repo": "plush", "state": "queued", "answer": "yes", "answered_via": "page",
                "answered_at": stamp(1), "title": "Dock look"}
    data["items"] = [dict(answered, id=5), dict(answered, id=6, acted_at=stamp(0))]
    return data


def test_launch_replace_lists_the_answers_no_one_acted_on(cli):
    argv = ("launch", "--by", COORDINATOR, "--to", "t3:lead-2", "--repo", "plush", "--replace", "--note", "n")

    _, out, _ = cli(with_answers(live_lead(ledger())), *argv)

    assert "unacted answer: #5 (page) Dock look" in out and "#6" not in out


def test_handoff_lists_the_answers_no_one_acted_on(cli):
    argv = ("handoff", "--from", "t3:lead-1", "--to", "t3:lead-2", "--note", "n")

    _, out, _ = cli(with_answers(live_lead(ledger())), *argv)

    assert "unacted answer: #5 (page) Dock look" in out and "#6" not in out


def test_launch_with_no_old_registration_prints_no_settle_call(cli):
    data = ledger()
    data["conductors"] = {}
    argv = ("launch", "--by", COORDINATOR, "--to", "t3:lead-2", "--repo", "plush", "--path", "x", "--note", "n")

    _, out, _ = cli(data, *argv)

    assert "settle" not in out and "retired thread" not in out


def test_handoff_prints_the_retired_thread_and_the_settle_call(cli):
    _, out, _ = cli(live_lead(ledger()), "handoff", "--from", "t3:lead-1", "--to", "t3:lead-2", "--note", "n")

    assert "retired thread: lead-1" in out and CALL in out


def test_thread_settled_stamps_the_entry_and_is_idempotent(cli):
    _, _, first = cli(ledger(retired()), "thread-settled", "t3:lead-1")
    _, _, second = cli(first, "thread-settled", "t3:lead-1")

    assert first["settled"]["t3:lead-1"]["thread_settled"]
    assert second["settled"]["t3:lead-1"]["thread_settled"]


def test_thread_settled_says_the_stamp_is_valid_only_after_t3_accepted_the_settle(cli):
    _, out, _ = cli(ledger(retired()), "thread-settled", "t3:lead-1")

    assert "t3:lead-1 stamped" in out and "--refused" in out


def test_thread_settled_refused_clears_the_stamp_so_idle_check_lists_it_again(cli):
    _, _, stamped = cli(ledger(retired()), "thread-settled", "t3:lead-1")
    _, out, cleared = cli(stamped, "thread-settled", "--refused", "t3:lead-1")

    assert "thread_settled" not in cleared["settled"]["t3:lead-1"]
    assert check(cli, cleared)[1] and "t3:lead-1 cleared" in out


def test_thread_settled_rejects_an_unknown_token(cli):
    code, _, _ = cli(ledger(), "thread-settled", "t3:nobody")

    assert code == 2 and "not a settled registration" in cli.err


def check(cli, data):
    code, out, _ = cli(data, "idle-check", "--json")
    return code, [row for row in json.loads(out) if row["kind"] == "unsettled"]


def test_a_retired_lead_eleven_minutes_after_settle_is_listed(cli):
    code, rows = check(cli, ledger(retired(11)))

    row, = rows
    assert code == EXIT_IDLE_WITH_WORK
    assert (row["scope"], row["session"], row["successor"]) == ("plush", "t3:lead-1", "t3:lead-2")
    assert row["minutes"] >= 11 and "threadId=lead-1" in row["call"]


def test_text_row_names_the_settle_step(cli):
    _, out, _ = cli(ledger(retired(11)), "idle-check")

    assert "retired Lead thread unsettled 11 min: run settle call, then thread-settled t3:lead-1" in out


@pytest.mark.parametrize("minutes, fields", [
    (UNSETTLED_GRACE_MINUTES - 5, {}),
    (UNSETTLED_WINDOW_HOURS * 60 + 60, {}),
    (11, {"thread_settled": "2026-12-11T00:00:00+00:00"}),
    (11, {"coordinator_successor": "t3:coord-2"}),
], ids=["inside-grace", "past-window", "acknowledged", "coordinator"])
def test_other_settled_entries_are_not_listed(cli, minutes, fields):
    assert check(cli, ledger(retired(minutes, **fields))) == (0, [])


def test_a_token_still_registered_for_the_scope_is_not_listed(cli):
    assert check(cli, live_lead(ledger(retired(11)))) == (0, [])


def test_several_unsettled_threads_in_one_scope_print_one_summary_line(cli):
    data = ledger({**retired(11), "t3:lead-0": {"session": "t3:lead-0", "scope": "plush", "settled": stamp(30)}})

    code, out, _ = cli(data, "idle-check")

    assert code == EXIT_IDLE_WITH_WORK
    assert out.strip().splitlines() == [
        "plush  2 retired Lead threads unsettled (oldest 30 min): settle each, then thread-settled TOKEN... "
        "(idle-check --json lists tokens)"]


def test_thread_settled_stamps_several_tokens_in_one_call(cli):
    data = ledger({**retired(), "t3:lead-0": {"session": "t3:lead-0", "scope": "plush", "settled": stamp(30)}})

    _, _, saved = cli(data, "thread-settled", "t3:lead-1", "t3:lead-0")

    assert all(saved["settled"][token]["thread_settled"] for token in ("t3:lead-1", "t3:lead-0"))


def test_thread_settled_stamps_nothing_when_one_token_is_unknown(cli):
    code, _, saved = cli(ledger(retired()), "thread-settled", "t3:lead-1", "t3:nobody")

    assert code == 2 and "thread_settled" not in saved["settled"]["t3:lead-1"]


def test_a_registered_coordinator_token_is_not_listed(cli):
    data = ledger({COORDINATOR: {"session": COORDINATOR, "scope": "plush", "settled": stamp(11)}})

    assert check(cli, data) == (0, [])
