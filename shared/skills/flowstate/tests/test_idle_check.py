"""`idle-check` lists live Leads idle with eligible queued P1/P2 work and exits nonzero on any (#1498)."""
import json
import sys
from datetime import datetime, timedelta, timezone

import pytest
from _fresh_helpers import FLOWSTATE

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate import main  # noqa: E402
from flowstate_core.constants import (  # noqa: E402
    ATTEMPT_EXPIRY_HOURS, EXIT_IDLE_WITH_WORK, MAX_REPORTED_ITEMS, ROTATION_GRACE_MINUTES)

EXPIRY_MINUTES = ATTEMPT_EXPIRY_HOURS * 60
COORDINATOR = "t3:coord-1"
SEEN = datetime.now(timezone.utc).isoformat()


def item(number, scope="plush", **fields):
    return dict({"id": number, "repo": scope, "state": "queued", "priority": 2, "title": f"task {number}"}, **fields)


def ledger_data(items, attempts=None, **conductor):
    return {
        "coordinators": {COORDINATOR: {"session": COORDINATOR, "seen": SEEN, "root": "--david"[2:]}},
        "conductors": {"plush": dict({"session": "t3:lead-1", "predecessor": COORDINATOR, "seen": SEEN}, **conductor)},
        "items": items, "attempts": attempts or {}}


@pytest.fixture
def invoke(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)

    def run(data, *args):
        text = data if isinstance(data, str) else json.dumps(data)
        (tmp_path / "ledger.json").write_text(text, encoding="utf-8")
        code = main(["idle-check", *args])
        captured = capsys.readouterr()
        return code, captured.out, captured.err

    return run


def test_idle_lead_is_listed_with_top_items_in_priority_then_id_order(invoke):
    items = [item(9, priority=2), item(7, priority=2), item(8, priority=1), item(6, priority=3)]

    code, out, _ = invoke(ledger_data(items), "--json")

    row, = json.loads(out)
    assert code == EXIT_IDLE_WITH_WORK
    assert (row["scope"], row["session"]) == ("plush", "t3:lead-1")
    assert [(i["id"], i["priority"], i["title"]) for i in row["items"]] == [
        (8, 1, "task 8"), (7, 2, "task 7"), (9, 2, "task 9")]  # P3 is never eligible


def test_text_output_names_each_item_and_the_exit_code_is_distinct(invoke):
    code, out, _ = invoke(ledger_data([item(8, priority=1)]))

    assert code == EXIT_IDLE_WITH_WORK not in (0, 1, 2, 3, 4, 5)
    assert "#8 P1 task 8" in out


def test_item_list_is_capped_but_the_total_is_reported(invoke):
    items = [item(100 + n) for n in range(MAX_REPORTED_ITEMS + 4)]

    _, out, _ = invoke(ledger_data(items), "--json")

    row, = json.loads(out)
    assert (len(row["items"]), row["queued"]) == (MAX_REPORTED_ITEMS, MAX_REPORTED_ITEMS + 4)


@pytest.mark.parametrize("data", [
    ledger_data([item(1), item(2, state="running")]),
    ledger_data([item(1)], attempts={"a1": {"outcome": "open", "expected": {"scope": "plush"}}}),
    ledger_data([item(1)], held=True),
    ledger_data([item(1)], paused=True),
    ledger_data([item(1, held=True), item(2, hold=True), item(3, paused=True)]),
    ledger_data([item(1, state="blocked", note="Codex quota until 11:15 PM")]),
    ledger_data([item(1, depends_on=[2]), item(2, state="needs-david")]),
    ledger_data([item(1, priority=3)]),
    ledger_data([]),
    ledger_data([item(1)], seen="2000-01-01T00:00:00+00:00"),
    ledger_data([item(1, scope="elsewhere")]),
], ids=["running-item", "open-attempt", "conductor-held", "conductor-paused", "items-held", "blocked-state",
        "depends-on-open-item", "p3-only", "empty", "stale-lead", "other-scope"])
def test_lead_with_no_idle_work_is_omitted_and_exit_is_zero(invoke, data):
    code, out, _ = invoke(data, "--json")

    assert (code, json.loads(out)) == (0, [])


def test_a_coordinator_or_owner_root_is_never_listed(invoke):
    data = ledger_data([item(1)])
    data["conductors"]["plush"].pop("predecessor")
    data["conductors"]["plush"]["root"] = "--david"[2:]

    code, out, _ = invoke(data, "--json")

    assert (code, json.loads(out)) == (0, [])


def test_one_idle_lead_fails_the_sweep_even_when_another_has_running_work(invoke):
    data = ledger_data([item(1), item(2, scope="busy", state="running")])
    data["conductors"]["busy"] = {"session": "t3:lead-2", "predecessor": COORDINATOR, "seen": SEEN}

    code, out, _ = invoke(data, "--json")

    assert code == EXIT_IDLE_WITH_WORK
    assert [row["scope"] for row in json.loads(out)] == ["plush"]


@pytest.mark.parametrize("seen", [SEEN, "2000-01-01T00:00:00+00:00"], ids=["seen-now", "stopped"])
def test_an_orchestrator_that_is_its_own_lead_is_listed_even_when_stopped(invoke, seen):
    data = ledger_data([item(1)], session=COORDINATOR, seen=seen)
    data["conductors"]["plush"].pop("predecessor")

    code, out, _ = invoke(data, "--json")

    assert code == EXIT_IDLE_WITH_WORK
    assert [(row["kind"], row["session"]) for row in json.loads(out)] == [("idle", COORDINATOR)]


@pytest.mark.parametrize("project,sessions", [("repo-a", [COORDINATOR]), ("repo-b", [])],
                         ids=["same-project", "other-project"])
def test_a_scope_whose_lead_is_stale_is_listed_under_its_projects_orchestrator(invoke, project, sessions):
    data = ledger_data([item(1)], seen="2000-01-01T00:00:00+00:00", project_binding="repo-a")
    data["coordinators"][COORDINATOR]["project_binding"] = project

    _, out, _ = invoke(data, "--json")

    assert [row["session"] for row in json.loads(out)] == sessions


STALE = "2000-01-01T00:00:00+00:00"


@pytest.mark.parametrize("session", [COORDINATOR, "t3:lead-1"], ids=["registered-as-lead", "project-bound"])
def test_a_retired_orchestrator_is_never_listed(invoke, session):
    data = ledger_data([item(1)], session=session, seen=STALE, project_binding="repo-a")
    data["conductors"]["plush"].pop("predecessor")
    data["coordinators"][COORDINATOR]["project_binding"] = "repo-a"
    data["settled"] = {COORDINATOR: {"settled": SEEN}}

    code, out, _ = invoke(data, "--json")

    assert (code, json.loads(out)) == (0, [])


def bound(seen):
    return {"root": "--david"[2:], "seen": seen, "project_binding": "repo-a"}


def test_the_most_recently_seen_orchestrator_is_named_despite_offsets_and_partial_rows(invoke):
    data = ledger_data([item(1)], seen=STALE, project_binding="repo-a")
    data["coordinators"] = {
        "t3:newer": bound("2026-12-25T09:00:00-08:00"), "t3:older": bound("2026-12-25T10:00:00+00:00"),
        "t3:unseen": bound(None), "t3:empty": None}

    _, out, _ = invoke(data, "--json")

    assert [row["session"] for row in json.loads(out)] == ["t3:newer"]


@pytest.mark.parametrize("minutes,listed", [(EXPIRY_MINUTES + 1, True), (EXPIRY_MINUTES - 1, False)],
                         ids=["untouched-past-expiry", "touched-recently"])
def test_a_running_item_with_no_attempt_hides_idleness_only_until_expiry(invoke, minutes, listed):
    updated = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()

    code, _, _ = invoke(ledger_data([item(1), item(2, state="running", updated=updated)]), "--json")

    assert code == (EXIT_IDLE_WITH_WORK if listed else 0)


@pytest.mark.parametrize("text", ["{not json", "[]"], ids=["invalid-json", "not-an-object"])
def test_unreadable_ledger_refuses_and_names_the_fix(invoke, text):
    code, out, err = invoke(text)

    assert code != 0 and code != EXIT_IDLE_WITH_WORK
    assert out == "" and "fix:" in err


def answered(number, minutes=42, **fields):
    stamp = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
    return item(number, **dict({"answer": "go", "answered_via": "page", "answered_at": stamp, "updated": stamp}, **fields))


def answer_rows(out):
    return [row for row in json.loads(out) if row["kind"] == "answer"]


@pytest.mark.parametrize("data", [
    ledger_data([answered(5), item(6, state="running")]),
    ledger_data([answered(5)], attempts={"a1": {"outcome": "open", "expected": {"scope": "plush"}}}),
    ledger_data([answered(5, priority=3)]),
], ids=["running-item", "open-attempt", "p3"])
def test_an_unacted_answer_past_grace_is_reported_whatever_else_the_scope_holds(invoke, data):
    code, out, _ = invoke(data, "--json")

    row, = answer_rows(out)
    assert code == EXIT_IDLE_WITH_WORK
    assert (row["scope"], row["session"], row["id"], row["answered_via"]) == ("plush", "t3:lead-1", 5, "page")
    assert row["minutes"] >= 42 and row["title"] == "task 5"


def test_text_output_names_the_waiting_answer(invoke):
    _, out, _ = invoke(ledger_data([answered(5)]))

    assert "plush  t3:lead-1  answer waiting 42 min on #5 (page): task 5" in out


def test_existing_idle_rows_carry_kind_idle(invoke):
    _, out, _ = invoke(ledger_data([item(8)]), "--json")

    assert [row["kind"] for row in json.loads(out)] == ["idle"]


def test_an_answer_inside_the_grace_is_not_reported(invoke):
    code, out, _ = invoke(ledger_data([answered(5, minutes=2, priority=3)]), "--json")

    assert (code, json.loads(out)) == (0, [])


def test_an_answer_followed_by_a_note_is_not_reported(invoke):
    later = datetime.now(timezone.utc).isoformat()

    code, out, _ = invoke(ledger_data([answered(5, updated=later, acted_at=later, priority=3)]), "--json")

    assert (code, json.loads(out)) == (0, [])


def test_an_answer_touched_without_acting_is_still_reported(invoke):
    later = datetime.now(timezone.utc).isoformat()

    code, out, _ = invoke(ledger_data([answered(5, updated=later, priority=3)]), "--json")

    assert code == EXIT_IDLE_WITH_WORK and [row["id"] for row in answer_rows(out)] == [5]


def test_an_acted_at_older_than_the_answer_does_not_count(invoke):
    old = (datetime.now(timezone.utc) - timedelta(minutes=90)).isoformat()

    _, out, _ = invoke(ledger_data([answered(5, acted_at=old)]), "--json")

    assert [row["id"] for row in answer_rows(out)] == [5]


def test_an_unparseable_acted_at_counts_as_not_acted(invoke):
    _, out, _ = invoke(ledger_data([answered(5, acted_at="garbage")]), "--json")

    assert [row["id"] for row in answer_rows(out)] == [5]


def written(tmp_path, monkeypatch, capsys, item_fields):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)
    (tmp_path / "ledger.json").write_text(json.dumps(ledger_data([answered(5, **item_fields)])), encoding="utf-8")
    def run(*argv):
        main(list(argv))
        capsys.readouterr()
    def row():
        return json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))["items"][0]
    def reported():
        main(["idle-check", "--json"])
        return [r["id"] for r in answer_rows(capsys.readouterr().out)]
    return run, row, reported


@pytest.mark.parametrize("flags", [("--owner", "lead"), ("--priority", "1"), ("--goal", "G6")],
                         ids=["owner", "priority", "goal"])
def test_set_owner_priority_or_goal_leaves_the_answer_reported(tmp_path, monkeypatch, capsys, flags):
    run, row, reported = written(tmp_path, monkeypatch, capsys, {})

    run("set", "5", *flags)

    assert "acted_at" not in row() and reported() == [5]


@pytest.mark.parametrize("flags", [("--note", "did it"), ("--state", "running")], ids=["note", "state-change"])
def test_set_note_or_a_state_change_stops_the_report(tmp_path, monkeypatch, capsys, flags):
    run, row, reported = written(tmp_path, monkeypatch, capsys, {})

    run("set", "5", *flags)

    assert row()["acted_at"] >= row()["answered_at"] and reported() == []


def test_set_state_queued_is_not_an_act(tmp_path, monkeypatch, capsys):
    run, row, reported = written(tmp_path, monkeypatch, capsys, {})

    run("set", "5", "--state", "queued")

    assert "acted_at" not in row() and reported() == [5]


def test_attempt_start_for_the_item_marks_it_acted(tmp_path, monkeypatch, capsys):
    from flowstate_core.attempt_receipts import mark_running
    data = ledger_data([answered(5)])
    started = datetime.now(timezone.utc).isoformat()

    mark_running(data, {"kind": "build", "task": "5", "started": started, "expected": {"scope": "plush"}}, None)

    assert data["items"][0]["acted_at"] == started


def test_a_second_answer_clears_acted_at(tmp_path, monkeypatch, capsys):
    run, row, _ = written(tmp_path, monkeypatch, capsys, {
        "acted_at": "2020-01-01T00:00:00+00:00", "answer": "", "answered_at": "", "state": "needs-david",
        "question": "again?"})
    run("answer", "5", "--text", "yes", "--via", "page")

    assert row()["answer"] == "yes" and "acted_at" not in row()


@pytest.mark.parametrize("fields", [{"held": True}, {"paused": True}, {"hold": True}, {"state": "running"}],
                         ids=["held", "paused", "hold", "not-queued"])
def test_a_held_or_unqueued_answered_item_is_not_reported(invoke, fields):
    _, out, _ = invoke(ledger_data([answered(5, **fields)]), "--json")

    assert answer_rows(out) == []


def attempt(minutes=20, **fields):
    stamp = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
    return dict({"outcome": "open", "task": "1503", "stage": "build", "delivered": stamp,
                 "expected": {"scope": "plush"}}, **fields)


def delivered_rows(out):
    return [row for row in json.loads(out) if row["kind"] == "delivered"]


@pytest.mark.parametrize("items", [[], [item(1, state="running")]], ids=["idle", "running-item"])
def test_a_delivered_open_attempt_past_grace_is_reported(invoke, items):
    code, out, _ = invoke(ledger_data(items, attempts={"b1503a": attempt()}), "--json")

    row, = delivered_rows(out)
    assert code == EXIT_IDLE_WITH_WORK
    assert (row["scope"], row["session"], row["attempt"]) == ("plush", "t3:lead-1", "b1503a")
    assert (row["id"], row["stage"]) == ("1503", "build") and row["minutes"] >= 20


def test_text_output_names_the_delivered_worker(invoke):
    _, out, _ = invoke(ledger_data([], attempts={"b1503a": attempt()}))

    assert ("plush  t3:lead-1  worker b1503a delivered 20 min ago on #1503 (build): "
            "close it or read its report") in out


@pytest.mark.parametrize("record", [
    attempt(minutes=2), attempt(outcome="accepted"), {"outcome": "open", "expected": {"scope": "plush"}},
    attempt(delivered="garbage"), attempt(expected={})], ids=["inside-grace", "closed", "no-stamp", "garbage", "no-scope"])
def test_other_attempts_are_not_reported(invoke, record):
    code, out, _ = invoke(ledger_data([], attempts={"a1": record}), "--json")

    assert (code, json.loads(out)) == (0, [])


def test_an_unparseable_stamp_does_not_hide_other_rows(invoke):
    attempts = {"bad": attempt(delivered="garbage"), "good": attempt()}

    _, out, _ = invoke(ledger_data([answered(5)], attempts=attempts), "--json")

    assert [row["attempt"] for row in delivered_rows(out)] == ["good"] and len(answer_rows(out)) == 1


def test_a_delivered_attempt_in_a_scope_without_a_live_lead_is_not_reported(invoke):
    data = ledger_data([], attempts={"a1": attempt()}, seen="2000-01-01T00:00:00+00:00")

    code, out, _ = invoke(data, "--json")

    assert (code, json.loads(out)) == (0, [])


def test_an_answer_in_a_scope_without_a_live_lead_is_not_reported(invoke):
    code, out, _ = invoke(ledger_data([answered(5)], seen="2000-01-01T00:00:00+00:00"), "--json")

    assert (code, json.loads(out)) == (0, [])


def test_a_delivered_attempt_filed_under_an_alias_key_is_reported(invoke):
    data = ledger_data([], attempts={"b1": attempt(expected={"scope": "old-app"})})
    data["aliases"] = {"old-app": "plush"}

    code, out, _ = invoke(data, "--json")

    assert code == EXIT_IDLE_WITH_WORK and [row["attempt"] for row in delivered_rows(out)] == ["b1"]


@pytest.mark.parametrize("minutes, reported", [(EXPIRY_MINUTES + 5, False), (EXPIRY_MINUTES - 5, True)],
                         ids=["past-expiry", "inside-expiry"])
def test_a_delivered_attempt_older_than_the_attempt_expiry_is_stale_debris(invoke, minutes, reported):
    _, out, _ = invoke(ledger_data([], attempts={"b1": attempt(minutes=minutes)}), "--json")

    assert bool(delivered_rows(out)) is reported


def idle_rows(out):
    return [row for row in json.loads(out) if row["kind"] == "idle"]


def utc_answered(number, at, **fields):
    return item(number, **dict({"answer": "go", "answered_via": "page", "answered_at": at, "updated": at}, **fields))


@pytest.mark.parametrize("items", [
    [utc_answered(1698, "2026-12-15T19:00:00Z", state="dropped")],
    [utc_answered(1699, "2026-12-15T19:00:00Z", state="landed")],
    [utc_answered(1711, "2026-12-15T19:29:06Z"),
     item(1725, parent=1711, started="2026-12-15T20:53:05Z", state="blocked")],
    [utc_answered(1719, "2026-12-15T20:44:06Z"),
     item(1726, parent=1719, started="2026-12-15T21:06:34Z", state="blocked")],
    [utc_answered(1718, "2026-12-15T20:44:05Z", acted_at="2026-12-15T21:07:35Z")],
    [utc_answered(1720, "2026-12-15T20:44:05Z", acted_at="2026-12-15T20:44:05Z")],
], ids=["1698-dropped", "landed", "1711-child-1725", "1719-child-1726", "1718-acted-after", "acted-equal"])
def test_handled_or_closed_answered_items_emit_no_answer_or_idle_rows(invoke, items):
    code, out, _ = invoke(ledger_data(items), "--json")

    assert (code, json.loads(out)) == (0, [])


@pytest.mark.parametrize("items", [
    [utc_answered(1711, "2026-12-15T19:29:06Z", updated="2026-12-15T21:00:00Z")],
    [utc_answered(1711, "2026-12-15T19:29:06Z", wake="2026-12-15T21:00:00Z", owner="lead", priority=1)],
    [utc_answered(1711, "2026-12-15T19:29:06Z"),
     item(1725, parent=1711, started="2026-12-15T19:29:05Z", state="blocked")],
    [utc_answered(1711, "2026-12-15T19:29:06Z"),
     item(1725, parent=1711, started="2026-12-15T19:29:06Z", state="blocked")],
    [utc_answered(1711, "2026-12-15T19:29:06Z"),
     item(1725, parent=1711, started="not-a-date", state="blocked")],
    [utc_answered(1711, "2026-12-15T19:29:06Z", parent=1700),
     item(1725, parent=1700, started="2026-12-15T20:53:05Z", state="blocked")],
    [utc_answered(1711, "2026-12-15T19:29:06Z"),
     item(1725, parent=1711, started="2026-12-15T19:29:06Z", state="blocked"),
     item(1727, parent=1725, started="2026-12-15T20:53:05Z", state="blocked")],
    [utc_answered(1711, "2026-12-15T19:29:06Z", acted_at="not-a-date")],
], ids=["generic-updated", "wake-owner-priority", "earlier-child", "equal-child",
        "malformed-child-started", "sibling-after", "grandchild-after", "malformed-acted-at"])
def test_non_action_signals_keep_answered_item_in_answer_and_idle_rows(invoke, items):
    code, out, _ = invoke(ledger_data(items), "--json")

    assert code == EXIT_IDLE_WITH_WORK
    assert [r["id"] for r in answer_rows(out)] == [1711]
    assert [i["id"] for i in idle_rows(out)[0]["items"]] == [1711]


def test_malformed_answered_at_is_not_treated_as_handled_in_idle_rows(invoke):
    code, out, _ = invoke(ledger_data([utc_answered(1711, "not-a-date", acted_at="2026-12-15T21:00:00Z")]), "--json")

    assert code == EXIT_IDLE_WITH_WORK
    assert answer_rows(out) == []
    assert [i["id"] for i in idle_rows(out)[0]["items"]] == [1711]


def test_unanswered_work_with_acted_at_or_child_is_never_suppressed(invoke):
    items = [
        item(20, acted_at="2026-12-15T21:00:00Z"),
        item(21),
        item(22, parent=21, started="2026-12-15T21:05:00Z", state="blocked"),
    ]
    code, out, _ = invoke(ledger_data(items), "--json")

    row, = idle_rows(out)
    assert code == EXIT_IDLE_WITH_WORK
    assert row["queued"] == 2 and [i["id"] for i in row["items"]] == [20, 21]


def test_handled_answered_items_are_removed_before_idle_count_sorting_and_cap(invoke):
    genuine = [item(200 + n, priority=2) for n in range(MAX_REPORTED_ITEMS + 2)]
    items = [
        utc_answered(1698, "2026-12-15T19:00:00Z", priority=1, state="dropped"),
        utc_answered(1711, "2026-12-15T19:29:06Z", priority=1),
        item(1725, parent=1711, started="2026-12-15T20:53:05Z", state="blocked"),
        utc_answered(1718, "2026-12-15T20:44:05Z", priority=1, acted_at="2026-12-15T21:07:35Z"),
        item(150, priority=1),
        *genuine,
    ]
    code, out, _ = invoke(ledger_data(items), "--json")

    row, = idle_rows(out)
    assert code == EXIT_IDLE_WITH_WORK and answer_rows(out) == []
    assert row["queued"] == MAX_REPORTED_ITEMS + 3 and len(row["items"]) == MAX_REPORTED_ITEMS
    assert [i["id"] for i in row["items"]] == [150, 200, 201, 202, 203]


def test_answered_item_inside_grace_stays_in_idle_when_p2_but_not_answer(invoke):
    code, out, _ = invoke(ledger_data([answered(5, minutes=2, priority=2)]), "--json")

    assert code == EXIT_IDLE_WITH_WORK and answer_rows(out) == []
    assert [i["id"] for i in idle_rows(out)[0]["items"]] == [5]


@pytest.mark.parametrize("flags", [
    ("--note", "handled via triage"),
    ("--state", "blocked"),
    ("--state", "dropped"),
    ("--state", "landed"),
], ids=["note", "blocked", "dropped", "landed"])
def test_real_ledger_transitions_set_acted_at_and_clear_answer_and_idle(tmp_path, monkeypatch, capsys, flags):
    run, row, _ = written(tmp_path, monkeypatch, capsys, {})
    run("set", "5", *flags)
    code = main(["idle-check", "--json"])
    out = capsys.readouterr().out

    assert row()["acted_at"] >= row()["answered_at"]
    assert (code, json.loads(out)) == (0, [])


def test_child_started_after_answer_remains_eligible_when_queued(invoke):
    items = [
        utc_answered(1711, "2026-12-15T19:29:06Z", priority=1),
        item(1725, parent=1711, started="2026-12-15T20:53:05Z", priority=2),
    ]
    code, out, _ = invoke(ledger_data(items), "--json")

    row, = idle_rows(out)
    assert code == EXIT_IDLE_WITH_WORK and answer_rows(out) == []
    assert row["queued"] == 1 and [i["id"] for i in row["items"]] == [1725]


def rotating(minutes=ROTATION_GRACE_MINUTES + 1, session="t3:lead-1", **fields):
    created = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
    row = dict({"id": "rot-1", "scope": "plush", "old": "t3:lead-1", "created": created}, **fields)
    return dict(ledger_data([], session=session), lead_rotations={"rot-1": row})


@pytest.mark.parametrize(("data", "session"), [
    (rotating(native_id="native"), "t3:lead-1"),
    (rotating(), "t3:lead-1"),
    (rotating(new="t3:lead-2", session="t3:lead-2"), "t3:lead-2"),
    (rotating(minutes=ATTEMPT_EXPIRY_HOURS * 60 * 3), "t3:lead-1"),
], ids=["in-place", "not-transferred", "successor-not-restored", "days-old"])
def test_unrestored_rotation_is_listed_for_the_thread_that_must_restore(invoke, data, session):
    code, out, _ = invoke(data, "--json")

    row, = json.loads(out)
    assert code == EXIT_IDLE_WITH_WORK
    assert row == {"kind": "rotation", "scope": "plush", "session": session, "id": "rot-1", "minutes": row["minutes"]}
    assert row["minutes"] >= ROTATION_GRACE_MINUTES


def test_unrestored_rotation_text_names_the_checkpoint(invoke):
    _, out, _ = invoke(rotating(native_id="native"))

    assert "rotation rot-1 not restored" in out and "dispatch is paused" in out


@pytest.mark.parametrize("fields", [
    {"minutes": ROTATION_GRACE_MINUTES - 1},
    {"restored_in_place": SEEN},
    {"restored": SEEN, "new": "t3:lead-2", "session": "t3:lead-2"},
    {"abandoned": {"by": COORDINATOR, "at": SEEN}},
    {"session": "t3:lead-9"},
], ids=["within-grace", "restored-in-place", "restored", "cancelled", "thread-no-longer-registered"])
def test_settled_or_fresh_rotation_is_omitted(invoke, fields):
    code, out, _ = invoke(rotating(**fields), "--json")  # built here, so a long run cannot age it past the grace

    assert (code, json.loads(out)) == (0, [])
