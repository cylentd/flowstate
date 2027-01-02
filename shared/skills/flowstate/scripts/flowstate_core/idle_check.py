"""`idle-check`: list live Leads that sit idle while their scope holds eligible queued work (#1498).

The Coordinator sweep runs it and fails on a nonzero exit. It shares the Lead reply guard's
eligibility code (self_pull), so the Stop hook and the sweep agree on who is idle. Read-only.
"""
import json
import re
from datetime import datetime, timezone

from .aliases import canon
from .attempt_receipts import DISPATCH_KINDS
from .rotation_recovery import incomplete_transfers, missing_progress
from .conductor_registry import Fail, session_tokens, settle_call, t3_tokens, with_fix
from .constants import (
    EXIT_IDLE_WITH_WORK, MAX_REPORTED_ITEMS, MINUTES_PER_HOUR, QUIET_MINUTES, ROTATION_GRACE_MINUTES,
    UNSETTLED_GRACE_MINUTES, UNSETTLED_WINDOW_HOURS)
from .self_pull import (
    _minutes_since, _parse_utc, delivered_unclosed, effective_priority, eligible_queue, is_handled_answer,
    item_is_held, scope_has_live_work, scope_has_open_attempt, scope_is_held, scope_items, sweep_session,
    unacted_answers)
from .stuck_queue import SOURCE_PHRASES, rotate_line, rotation_hints, stuck_leads

UNREADABLE_FIX = "repair or restore the ledger file (see `store-path`), then re-run idle-check"


def idle_leads(data, now):
    """One row per checked Lead with no live work, no open attempt and no hold in its scope but
    eligible queued P1/P2 items: scope, session and its top MAX_REPORTED_ITEMS items."""
    rows = []
    for scope, entry in sorted((data.get("conductors") or {}).items()):
        session = sweep_session(data, entry)
        if not session:
            continue
        if scope_is_held(data, scope) or scope_has_live_work(data, scope, now):
            continue
        if queue := queue_fields(data, scope):
            rows.append({"kind": "idle", "scope": scope, "session": session, **queue})
    return rows


def queue_fields(data, scope):
    """The `queued` and `items` fields for the scope's eligible work, or None when it has none."""
    eligible = [item for item in eligible_queue(data, scope) if not is_handled_answer(data, item)]
    if not eligible:
        return None
    return {"queued": len(eligible),
            "items": [{"id": i["id"], "priority": effective_priority(i), "title": i.get("title", "")}
                      for i in eligible[:MAX_REPORTED_ITEMS]]}


def quiet_leads(data, now, idle_since):
    """One row per owner whose recent `running` label hides eligible work from `idle_leads`, with no open
    attempt, and whose thread and newest label are both silent for QUIET_MINUTES (#2753). `idle_since`
    (thread ID -> last activity stamp, or None) is asked only about ledger candidates. Only the
    scheduled wake uses this: it reads threads, which `idle-check` never does."""
    rows = []
    for scope, entry in sorted((data.get("conductors") or {}).items()):
        session = sweep_session(data, entry)
        if not session or scope_is_held(data, scope) or scope_has_open_attempt(data, scope):
            continue
        masking = quiet_label(data, scope, now)
        queue = masking is not None and scope_has_live_work(data, scope, now) and queue_fields(data, scope)
        tokens = sorted(t3_tokens(session))
        if queue and tokens and all(is_quiet(idle_since(t.removeprefix("t3:")), now) for t in tokens):
            rows.append({"kind": "quiet", "scope": scope, "session": session, "id": masking, **queue})
    return rows


def is_quiet(stamp, now):
    # A ledger date alone parses as midnight. Only a timestamp with a known offset proves inactivity.
    if not isinstance(stamp, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:[0-5]\d)", stamp):
        return False
    minutes = _minutes_since(stamp, now)
    return minutes is not None and minutes >= QUIET_MINUTES


def quiet_label(data, scope, now):
    """The ID of the scope's most recently updated running item, when every running item has a readable
    stamp at least QUIET_MINUTES old. Otherwise None."""
    running = [item for item in scope_items(data, scope) if item.get("state") == "running"]
    if not running or not all(is_quiet(item.get("updated"), now) for item in running):
        return None
    newest = max(running, key=lambda item: _parse_utc(item["updated"])).get("id")
    return newest if type(newest) is int else None


def waiting_answers(data, now):
    """One row per answered item no one acted on, in a scope with a checked Lead. Running work or an
    open attempt does not hide it (#1505)."""
    rows = []
    for scope, entry in sorted((data.get("conductors") or {}).items()):
        session = sweep_session(data, entry)
        if not session:
            continue
        for item, minutes in unacted_answers(data, now):
            if item.get("repo") == scope:
                rows.append({"kind": "answer", "scope": scope, "session": session, "id": item["id"],
                             "title": item.get("title", ""), "answered_via": item.get("answered_via", ""),
                             "minutes": minutes})
    return rows


def waiting_delivered(data, now):
    """One row per open attempt delivered but not closed, in a scope with a checked Lead: the Lead
    is likely waiting on a worker whose report is in (#1503). Running work does not hide it."""
    rows = []
    for scope, entry in sorted((data.get("conductors") or {}).items()):
        session = sweep_session(data, entry)
        if not session:
            continue
        for attempt_id, record, minutes in delivered_unclosed(data, now):
            if canon(data, record["expected"]["scope"]) == scope:
                rows.append({"kind": "delivered", "scope": scope, "session": session,
                             "attempt": attempt_id, "id": record.get("task", ""),
                             "stage": record.get("stage", ""), "minutes": minutes})
    return rows


def unsettled_leads(data, now):
    """One row per retired Lead whose T3 thread was never acknowledged as settled (#1508): settled
    over UNSETTLED_GRACE_MINUTES and under UNSETTLED_WINDOW_HOURS ago, no `thread_settled` stamp,
    not a Coordinator rotation, and the scope now points at another thread. A script cannot read
    whether the thread still runs a task, so the row tells the Coordinator to check the thread first."""
    rows = []
    coordinators = data.get("coordinators") or {}
    for token, entry in sorted((data.get("settled") or {}).items()):
        scope = entry.get("scope")
        if not token.startswith("t3:") or not entry.get("settled") or entry.get("thread_settled"):
            continue
        if entry.get("coordinator_successor") or token in coordinators:
            continue
        current = (data.get("conductors") or {}).get(scope)
        if not current or token in session_tokens(current):
            continue
        waited = _minutes_since(entry["settled"], now)
        if waited is not None and UNSETTLED_GRACE_MINUTES <= waited < UNSETTLED_WINDOW_HOURS * MINUTES_PER_HOUR:
            rows.append({"kind": "unsettled", "scope": scope, "session": token, "successor": current.get("session", ""),
                         "minutes": int(waited), "call": settle_call(token)[1]})
    return rows


def unrestored_rotations(data, now):
    """One row per Lead rotation prepared over ROTATION_GRACE_MINUTES ago and neither restored nor
    cancelled: dispatch stays paused until then. Skipped once the thread that must restore it (the
    successor after a transfer) no longer holds the scope. Holds, running work and staleness do not hide it."""
    rows = []
    for key, rotation in sorted((data.get("lead_rotations") or {}).items()):
        if any(rotation.get(field) for field in ("restored", "restored_in_place", "abandoned")):
            continue
        scope, session = rotation["scope"], rotation.get("new") or rotation["old"]
        if session not in session_tokens((data.get("conductors") or {}).get(scope) or {}):
            continue
        waited = _minutes_since(rotation.get("created"), now)
        if waited is not None and waited >= ROTATION_GRACE_MINUTES:
            rows.append({"kind": "rotation", "scope": scope, "session": session, "id": key,
                         "minutes": int(waited)})
    return rows


def unreviewed_builds(data):
    """One advisory row per running, unblocked item of a checked Lead whose latest build is delivered and
    has no review started since that build started (#2725). Text output only; never fails the sweep."""
    history = work_history(data)
    rows = []
    for scope, entry in sorted((data.get("conductors") or {}).items()):
        session = sweep_session(data, entry)
        if not session or scope_is_held(data, scope):
            continue
        for item in scope_items(data, scope):
            if item.get("state") != "running" or item.get("id") is None or item_is_held(data, item):
                continue
            attempts = history.get((scope, str(item["id"])), [])
            # A renamed or case-changed history needs a separate review of its identity (#2731).
            if any(record["expected"]["scope"] != scope for _, record in attempts):
                continue
            if build := unreviewed_build(attempts):
                rows.append({"scope": scope, "session": session, "id": item["id"], "attempt": build})
    return rows


def work_history(data):
    """Source and review attempts by (scope, item ID), in insertion order. Records too malformed to
    place on an item are skipped: old history must not break the sweep."""
    history = {}
    for attempt_id, record in (data.get("attempts") or {}).items():
        expected = record.get("expected") if isinstance(record, dict) else None
        scope = expected.get("scope") if isinstance(expected, dict) else None
        if not isinstance(scope, str) or record.get("kind") not in (*DISPATCH_KINDS, "review"):
            continue
        try:
            current = canon(data, scope)
        except Fail:
            # An ambiguous legacy registration cannot establish ownership for a hint.
            continue
        key = current, str(record.get("item") or record.get("task"))
        history.setdefault(key, []).append((attempt_id, record))
    return history


def unreviewed_build(attempts):
    """The attempt ID to review, or None. The newest build decides, so a rework still in progress or a
    rejected one never falls back to an older delivery; the later insertion wins a same-second tie. A
    review counts from the build's start because a delivery can be recorded after its review was
    dispatched. An attempt with no readable start leaves the order unknown, so nothing is hinted."""
    dated = [(_parse_utc(record.get("started")), attempt_id, record) for attempt_id, record in attempts]
    if not all(started for started, _, _ in dated):
        return None
    builds = [row for row in dated if row[2]["kind"] != "review"]
    if not builds:
        return None
    started, attempt_id, record = max(reversed(builds), key=lambda build: build[0])
    finished = record.get("outcome") in ("open", "accepted") and _parse_utc(record.get("delivered"))
    reviewed = any(at >= started for at, _, row in dated if row["kind"] == "review")
    return attempt_id if finished and not reviewed else None


def review_line(row):
    return (f"{row['scope']}  {row['session']}  source finished, no review started, no blocker recorded: "
            f"#{row['id']} (build {row['attempt']})")


def actionable_rows(data, now):
    """Every row the sweep reports, all from the one ledger snapshot `data`."""
    return (idle_leads(data, now) + waiting_answers(data, now) + waiting_delivered(data, now)
            + unsettled_leads(data, now) + unrestored_rotations(data, now) + stuck_leads(data, now)
            + missing_progress(data, now) + incomplete_transfers(data, now))


def format_row(row):
    if row["kind"] == "orchestrator-rotation":
        return [f"Orchestrator rotation {row['id']} to {row['session']} lacks settlement after {row['minutes']} min. "
                "Verify successor resume and wake binding before settlement. Do not launch again."]
    if row["kind"] == "rotation-progress":
        return [f"{row['scope']}  {row['session']}  rotation {row['id']}: no work recorded {row['minutes']} min "
                f"after {row['phase']}. Inspect open items and attempts, verify the Lead acted or report the blocker. "
                "Do not refresh or replay the checkpoint."]
    if row["kind"] == "refresh-ended":
        return [f"{row['scope']}  {row['session']}  rotation {row['id']} ended without restore. "
                "Check delivery and the ledger, do not refresh again. Only the live bound Orchestrator can "
                "cancel a pending checkpoint. Verify work resumes."]
    if row["kind"] == "unsettled":
        return [f"{row['scope']}  {row['session']}  retired Lead thread unsettled {row['minutes']} min: "
                f"run settle call, then thread-settled {row['session']}", f"  {row['call']}"]
    if row["kind"] == "rotation":
        return [f"{row['scope']}  {row['session']}  rotation {row['id']} not restored {row['minutes']} min, "
                "dispatch is paused: check that thread (adapters/t3-rotation.md)"]
    if row["kind"] == "stuck":
        return [f"{row['scope']}  {row['session']}  stuck {row['minutes']} min {SOURCE_PHRASES[row['source']]}: {row['ask']}"]
    if row["kind"] == "answer":
        return [f"{row['scope']}  {row['session']}  answer waiting {row['minutes']} min on "
                f"#{row['id']} ({row['answered_via']}): {row['title']}"]
    if row["kind"] == "delivered":
        return [f"{row['scope']}  {row['session']}  worker {row['attempt']} delivered {row['minutes']} min ago "
                f"on #{row['id']} ({row['stage']}): close it or read its report"]
    state = f"idle with {row['queued']} eligible queued"
    if row["kind"] == "quiet":
        state = (f"quiet behind running #{row['id']}: it and the serving thread show no activity for "
                 f"{QUIET_MINUTES}+ min, {row['queued']} eligible queued. Inspect the thread and #{row['id']} "
                 "first; this does not authorize new work. Leave held items on hold.")
    return [f"{row['scope']}  {row['session']}  {state}",
            *(f"  #{i['id']} P{i['priority']} {i['title']}" for i in row["items"])]


def format_rows(rows):
    """One line per row, except two or more unsettled rows in a scope collapse to one summary line (#1514)."""
    unsettled = {}
    for row in rows:
        if row["kind"] == "unsettled":
            unsettled.setdefault(row["scope"], []).append(row)
    lines = []
    for row in rows:
        group = unsettled.get(row["scope"], []) if row["kind"] == "unsettled" else []
        if len(group) < 2:
            lines += format_row(row)
        elif row is group[0]:
            lines.append(f"{row['scope']}  {len(group)} retired Lead threads unsettled "
                         f"(oldest {max(r['minutes'] for r in group)} min): settle each, then thread-settled "
                         "TOKEN... (idle-check --json lists tokens)")
    return lines


def register(sub, load):
    parser = sub.add_parser("idle-check", help="list live Leads idle with eligible queued P1/P2 work; "
                            f"exit {EXIT_IDLE_WITH_WORK} when any")
    parser.add_argument("--json", action="store_true")

    def run(args):
        try:
            data = load()
            now = datetime.now(timezone.utc)
            rows = actionable_rows(data, now)
            hints = [] if args.json else [review_line(row) for row in unreviewed_builds(data)]
            hints += [rotate_line(row) for row in rotation_hints(data, now)]  # hints never fail the sweep
        except (Fail, AttributeError, TypeError, ValueError) as err:
            raise with_fix(f"idle-check cannot read the ledger ({err})", UNREADABLE_FIX, 1)
        if args.json:
            print(json.dumps(rows, indent=2, ensure_ascii=False))  # hints are text-only: the wake job validates every row kind
        else:
            lines = format_rows(rows) if rows else ["no live Lead is idle with queued work"]
            print("\n".join(lines + hints))
        return EXIT_IDLE_WITH_WORK if rows else 0

    parser.set_defaults(func=run)
