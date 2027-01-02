"""`idle-check` text output hints a finished source build that has no review and no blocker (#2725).

The hint is advisory: it never changes the exit code or the `--json` rows the wake job reads.
"""
import json
from datetime import datetime, timedelta, timezone

import pytest
from test_idle_check import EXIT_IDLE_WITH_WORK, invoke, item, ledger_data  # noqa: F401

from flowstate_core import idle_check

HINT = "plush  t3:lead-1  source finished, no review started, no blocker recorded: #2725 (build b1)"
QUIET = "no live Lead is idle with queued work"


def ago(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def build(**fields):
    return dict({"kind": "build", "stage": "build", "task": "2725", "item": 2725, "outcome": "open",
                 "started": ago(30), "delivered": ago(1), "expected": {"scope": "plush"}}, **fields)


def review(minutes, **fields):
    return dict({"kind": "review", "task": "2725", "item": 2725, "outcome": "open", "started": ago(minutes),
                 "expected": {"scope": "plush"}}, **fields)


def board(attempts, items=None, **conductor):
    return ledger_data(items or [item(2725, state="running")], attempts=attempts, **conductor)


@pytest.mark.parametrize("record", [
    build(), build(outcome="accepted"), build(kind="design"), build(item=None)],
    ids=["open", "accepted", "design", "numeric-task-only"])
def test_delivered_build_with_no_review_is_hinted_at_once_and_exits_zero(invoke, record):
    code, out, _ = invoke(board({"b1": record}))

    assert (code, out.splitlines()) == (0, [QUIET, HINT])


def test_the_hint_leaves_json_rows_and_exit_code_unchanged(invoke):
    code, out, _ = invoke(board({"b1": build()}), "--json")

    assert (code, json.loads(out)) == (0, [])


def test_an_old_delivered_build_keeps_its_row_beside_the_hint(invoke):
    code, out, _ = invoke(board({"b1": build(delivered=ago(20))}))

    assert code == EXIT_IDLE_WITH_WORK
    assert out.splitlines() == [
        "plush  t3:lead-1  worker b1 delivered 20 min ago on #2725 (build): close it or read its report", HINT]


def test_a_review_older_than_the_new_build_does_not_cover_it(invoke):
    _, out, _ = invoke(board({"r0": review(60, outcome="failed"), "b1": build()}))

    assert HINT in out


def test_only_the_latest_delivered_build_is_named(invoke):
    older = build(outcome="accepted", started=ago(90), delivered=ago(60))

    _, out, _ = invoke(board({"b1": build(), "b0": older}))

    assert out.splitlines() == [QUIET, HINT]


@pytest.mark.parametrize("other", [
    review(1, item=9, task="9"), review(1, expected={"scope": "other"}), review(1, kind="validate")],
    ids=["other-item", "other-scope", "test-validation"])
def test_an_unrelated_attempt_does_not_count_as_the_review(invoke, other):
    _, out, _ = invoke(board({"b1": build(), "r1": other}))

    assert HINT in out


@pytest.mark.parametrize("attempts", [
    {"b1": build(), "r1": review(10)},
    {"b1": build(), "r1": review(10, outcome="accepted")},
    {"b1": build(delivered=None)},
    {"b1": build(delivered="garbage")},
    {"b1": build(outcome="rejected")},
    {"b1": build(kind="other")},
    {"b1": build(expected={"scope": "other"})},
    {"b0": build(outcome="accepted", started=ago(90), delivered=ago(60)), "b2": build(delivered=None)},
], ids=["review-started-before-late-delivery", "review-closed", "no-delivery", "unreadable-delivery",
        "rejected-build", "not-a-source-build", "other-scope", "newer-build-still-working"])
def test_no_hint_when_reviewed_or_the_source_is_not_finished(invoke, attempts):
    code, out, _ = invoke(board(attempts))

    assert (code, out.splitlines()) == (0, [QUIET])


@pytest.mark.parametrize("data", [
    board({"b1": build()}, [item(2725, state="blocked")]),
    board({"b1": build()}, [item(2725, state="landed")]),
    board({"b1": build()}, [item(2725, state="running", held=True)]),
    dict(board({"b1": build()}), holds={"h1": {"tier": "owner-constraint", "scope": "plush", "item": 2725}}),
    board({"b1": build()}, paused=True),
    board({"b1": build()}, seen="2000-01-01T00:00:00+00:00"),
], ids=["blocked", "complete", "item-flag", "structured-hold", "scope-paused", "no-checked-lead"])
def test_no_hint_for_blocked_complete_or_unchecked_work(invoke, data):
    code, out, _ = invoke(data)

    assert (code, out.splitlines()) == (0, [QUIET])


def test_json_output_never_runs_the_review_hint(invoke, monkeypatch):
    def fail(data):
        raise AssertionError("the review hint ran for --json")

    monkeypatch.setattr(idle_check, "unreviewed_builds", fail)

    code, out, _ = invoke(board({"b1": build()}), "--json")

    assert (code, json.loads(out)) == (0, [])


@pytest.mark.parametrize("fields", [
    {"expected": "plush"}, {"expected": {"scope": 7}}, {"expected": {"scope": ["plush"]}}, {"kind": ["build"]}],
    ids=["string-expected", "numeric-scope", "list-scope", "list-kind"])
def test_a_malformed_old_record_does_not_hide_the_hint(invoke, fields):
    old = build(outcome="rejected", **fields)

    code, out, err = invoke(board({"old": old, "b1": build()}))

    assert (code, out.splitlines(), err) == (0, [QUIET, HINT], "")


def test_builds_started_in_the_same_second_are_ordered_by_insertion(invoke):
    stamp = ago(30)
    first = build(started=stamp)

    _, working, _ = invoke(board({"b1": first, "b2": build(started=stamp, delivered=None)}))
    _, delivered, _ = invoke(board({"b0": first, "b1": build(started=stamp)}))

    assert (working.splitlines(), delivered.splitlines()) == ([QUIET], [QUIET, HINT])


@pytest.mark.parametrize("unordered", [
    build(started=None, delivered=None), build(started="garbage"), review(1, started=None)],
    ids=["build-without-start", "build-unreadable-start", "review-without-start"])
def test_no_hint_when_the_order_of_the_items_attempts_is_unknown(invoke, unordered):
    code, out, _ = invoke(board({"b1": build(), "x1": unordered}))

    assert (code, out.splitlines()) == (0, [QUIET])


def test_another_items_attempt_without_a_start_keeps_the_hint(invoke):
    _, out, _ = invoke(board({"b1": build(), "x1": build(task="9", item=9, started=None)}))

    assert out.splitlines() == [QUIET, HINT]


def test_running_item_without_id_does_not_hide_another_items_hint(invoke):
    items = [{"repo": "plush", "state": "running"}, item(2725, state="running")]

    code, out, err = invoke(board({"b1": build()}, items))

    assert (code, out.splitlines(), err) == (0, [QUIET, HINT], "")


def test_ambiguous_historical_scope_does_not_hide_a_current_hint(invoke):
    old = build(outcome="rejected", expected={"scope": "other"})
    data = board({"old": old, "b1": build()})
    data["conductors"].update({"other": {}, "OTHER": {}})

    code, out, err = invoke(data)

    assert (code, out.splitlines(), err) == (0, [QUIET, HINT], "")


@pytest.mark.parametrize("old_scope", ["former", "PLUSH"])
def test_history_with_an_older_project_key_is_omitted(invoke, old_scope):
    former = build(started=ago(60), outcome="accepted", expected={"scope": old_scope})
    data = board({"old": former, "b1": build()})
    data["aliases"] = {"former": "plush"}

    code, out, err = invoke(data)

    assert (code, out.splitlines(), err) == (0, [QUIET], "")
