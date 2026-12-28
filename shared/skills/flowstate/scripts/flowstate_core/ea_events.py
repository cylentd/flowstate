"""What an Orchestrator tells the Executive Assistant (EA), once per event.

The ledger row is the message; the T3 send only wakes the EA. Each event ID is stored once and sent at
most once, however often it is reported. With no live EA the row waits in `ea-inbox` and the command
still succeeds, so an absent EA never holds up delivery. Routine progress has no kind here: it belongs
in the ledger.
"""
import json

from . import ea_actions
from .aliases import canon
from .authority import (
    EA, EA_STEERABLE, LOCAL, ORCHESTRATOR, OWNER_HARD_GATE, decision_class, ea_manages, identify, require_role)
from .challenges import OPEN, one_line
from .conductor_registry import Fail, is_coordinator, is_stale
from .constants import EA_INBOX_ROWS, EXIT_INVALID_ITEM
from .coordinator_handoffs import ID_CHARS, claim, send_automated as send_handoff
from .executive import live_ea, live_orchestrator
from .ledger_brief import one_line as normalize_text
from .ledger_brief import open_questions
from .looks_links import looks_base, looks_link

ROTATION = "rotation"
KINDS = ("decision", "terminal", "priority", "blocked", "challenge")  # `rotation` comes from rotate-orchestrator.
WAITING = "no live Executive Assistant; the event waits in ea-inbox"


def queue(data, event, kind, text, caller, stamp, *, duplicate_of=None):
    """Store one event. The same ID again is the same event, and keeps its first text and delivery."""
    if not caller.entry.get("reports_to"):
        raise Fail(f"{caller.token} reports to no Executive Assistant; tell the user directly", EXIT_INVALID_ITEM)
    if not ID_CHARS.fullmatch(event):
        raise Fail("--event must be a stable ID without spaces", EXIT_INVALID_ITEM)
    source = caller.entry.get("project_binding") or caller.token
    rows = data.setdefault("ea_events", {})
    if event in (data.get("ea_actions") or {}):
        raise Fail(f"{event} already names a project action", EXIT_INVALID_ITEM)
    if event in rows and rows[event]["project"] != source:
        raise Fail(f"event {event} belongs to another project; prefix the ID with this project's name", EXIT_INVALID_ITEM)
    if duplicate_of is not None:
        if event in rows and event != duplicate_of:
            raise Fail(f"event {event} already has its own ledger row", EXIT_INVALID_ITEM)
        original = rows.get(duplicate_of)
        if original is None:
            raise Fail(f"no canonical event {duplicate_of}", EXIT_INVALID_ITEM)
        reported = one_line("text", text)
        if (original["project"], original["kind"], normalize_text(original["text"])) != (
                source, kind, normalize_text(reported)):
            raise Fail("--duplicate-of requires the same project, kind and text", EXIT_INVALID_ITEM)
        return original
    return rows.setdefault(event, {"id": event, "kind": kind, "text": one_line("text", text), "project": source,
                                   "by": caller.token, "created": stamp, "status": "pending"})


def deliver(event, stamp, locked, load, save):
    """Send a stored event once. An uncertain send is not repeated: the EA reads the row either way."""
    with locked():
        data = load()
        row = data["ea_events"][event]
        before = dict(row)
        thread = None if row.get("ack") else claim(row, live_ea(data), row["by"], stamp, None)
        if row["status"] == "pending":
            row["detail"] = WAITING
        if row != before:
            save(data)
    if not thread:
        return row
    status, detail = send_handoff(thread, f"Flowstate event {event} ({row['kind']}): {row['text']}\n\n"
                                          f"Next action: run ea-inbox --event {event} in {row['project']}, "
                                          f"then ea-ack {event} after handling")
    with locked():
        data = load()
        row = data["ea_events"][event]
        if row["status"] == "sending":
            row["status"] = status
            if detail:
                row["detail"] = detail
            save(data)
    return row


def wake_disposition(events, event, waiting):
    """Open asks can outlive notification handling and do not make an acknowledged wake fresh."""
    row = events.get(event)
    if row is None:
        return {"id": event, "state": "unknown", "quiet_noop": False}
    if ack := row.get("ack"):
        return {"id": event, "state": "acknowledged", "ack": ack,
                "quiet_noop": not (waiting["events"] or waiting["challenges"])}
    return {"id": event, "state": "pending", "quiet_noop": False}


def due_rotations(data, caller):
    """Acknowledgment belongs to the wake. Work follows the current reporting line."""
    ea = caller.token if caller.role == EA else live_ea(data)
    if not ea:
        return
    for key, row in (data.get("coordinator_rotations") or {}).items():
        if (row.get("status") != "prepared" or not row.get("due") or row.get("abandoned")
                or row.get("new") or row.get("id") != key or not row.get("launch_request_id")):
            continue
        old, project = row.get("old"), row.get("project")
        if not project or not is_coordinator(data, old) or old in (data.get("settled") or {}):
            continue
        entry = data["coordinators"][old]
        if (entry.get("reports_to") == ea and entry.get("project_binding") == project
                and not is_stale(entry.get("seen")) and not live_orchestrator(data, project, but=old)):
            yield {field: row[field] for field in ("id", "old", "project", "due", "launch_request_id")}


def inbox(data, caller, event=None, action_offset=0):
    """Everything waiting for the EA in this ledger, bounded, without notes, reports or transcripts."""
    require_role(caller, (LOCAL, EA), "read the Executive Assistant inbox")

    def mine(item):
        return caller.role == LOCAL or ea_manages(data, caller.token, canon(data, item["repo"]))
    items = {item["id"]: item for item in data["items"]}
    asks = [item for item in open_questions(data["items"]) if mine(item)]
    base = looks_base()  # empty when unset: the row then has no link, and the events still arrive
    events = data.get("ea_events") or {}
    waiting = {
        "events": [row for row in events.values() if not row.get("ack")],
        "challenges": [{key: row[key] for key in ("id", "item", "conflict", "alternative")}
                       for row in (data.get("challenges") or {}).values()
                       if row["status"] == OPEN and row["to"] == EA and row["item"] in items and mine(items[row["item"]])],
        "ea_may_answer": [ask_row(item, base) for item in asks if decision_class(item) == EA_STEERABLE],
        "ask_the_user": [ask_row(item, base) for item in asks if decision_class(item) in (OWNER_HARD_GATE, None)],
    }
    if event is None and (rotations := list(due_rotations(data, caller))):
        waiting["due_rotations"] = rotations
    actions = [row for row in (data.get("ea_actions") or {}).values() if row["status"] == "pending"]
    if action_offset < 0:
        raise Fail("--action-offset must be nonnegative", EXIT_INVALID_ITEM)
    if actions:
        waiting["project_actions"] = actions[action_offset:]
    result = {**{name: rows[:EA_INBOX_ROWS] for name, rows in waiting.items()},
              "more": {name: len(rows) - EA_INBOX_ROWS for name, rows in waiting.items() if len(rows) > EA_INBOX_ROWS}}
    if event is not None:
        result["wake_event"] = wake_disposition(events, event, waiting)
    return result


def ask_row(item, base):
    return {"id": item["id"], "repo": item["repo"], "question": item["question"],
            **(item.get("decision") or {}), **({"link": looks_link(base, item["id"])} if base else {})}


def acknowledge(data, events, caller, stamp):
    """Mark events handled. Returns False when all of them already were."""
    require_role(caller, (EA,), "acknowledge events")
    rows = data.get("ea_events") or {}
    if unknown := [event for event in events if event not in rows]:
        raise Fail(f"no event {', '.join(unknown)}", EXIT_INVALID_ITEM)
    fresh = [event for event in events if not rows[event].get("ack")]
    for event in fresh:
        rows[event]["ack"] = {"at": stamp, "by": caller.token}
    return bool(fresh)


def brief(data, done, caller):
    """EA decisions the user has not been told about yet. `done` is the `through` number from the
    brief they were read, so a decision made since then stays for the next one."""
    lines = data.get("ea_audit") or []
    if done is not None:
        require_role(caller, (EA,), "mark a brief as delivered")
        if not data.get("ea_briefed", 0) <= done <= len(lines):
            raise Fail(f"--done must be a `through` number from ea-brief, got {done}", EXIT_INVALID_ITEM)
        data["ea_briefed"] = done
    rows = lines[data.get("ea_briefed", 0):]
    return {"through": len(lines), "decided": [f"#{row['item'] or '-'} {row['action']}: {row['text']}" for row in rows]}


def register(sub, locked, load, save, now):
    ea_actions.register(sub, locked, load, save, now)

    def run_report(args):
        stamp = now()
        with locked():
            data = load()
            caller = identify(data)
            require_role(caller, (ORCHESTRATOR,), "report to the Executive Assistant")
            known = args.event in (data.get("ea_events") or {})
            row = queue(data, args.event, args.kind, args.text, caller, stamp, duplicate_of=args.duplicate_of)
            if not known and args.duplicate_of is None:
                save(data)
        print(json.dumps(deliver(row["id"], stamp, locked, load, save)))

    def run_inbox(args):
        data = load()
        print(json.dumps(inbox(data, identify(data), args.event, args.action_offset), indent=2, ensure_ascii=False))

    def run_ack(args):
        with locked():
            data = load()
            if acknowledge(data, args.events, identify(data), now()):
                save(data)
        print(f"acknowledged {' '.join(args.events)}")

    def run_brief(args):
        with locked():
            data = load()
            told = brief(data, args.done, identify(data))
            if args.done is not None:
                save(data)
        print(json.dumps(told, indent=2, ensure_ascii=False))

    report = sub.add_parser("ea-report", help="tell the Executive Assistant about one event, at most once")
    report.add_argument("--event", required=True, help="stable ID; the same ID is never sent twice")
    report.add_argument("--duplicate-of", metavar="EVENT_ID", help="existing canonical ID of the same verified event")
    report.add_argument("--kind", required=True, choices=KINDS)
    report.add_argument("--text", required=True, help="one line")
    report.set_defaults(func=run_report)

    incoming = sub.add_parser("ea-inbox", help="what waits for the Executive Assistant in this ledger, as JSON")
    incoming.add_argument("--event", metavar="EVENT_ID", help="include the disposition of this wake")
    incoming.add_argument("--action-offset", type=int, default=0, help="skip this many open standalone actions")
    incoming.set_defaults(func=run_inbox)

    ack = sub.add_parser("ea-ack", help="mark events handled")
    ack.add_argument("events", nargs="+", metavar="EVENT")
    ack.set_defaults(func=run_ack)

    told = sub.add_parser("ea-brief", help="Executive Assistant decisions the user has not been told about")
    told.add_argument("--done", type=int, metavar="THROUGH", help="mark a delivered brief by its `through` number")
    told.set_defaults(func=run_brief)
