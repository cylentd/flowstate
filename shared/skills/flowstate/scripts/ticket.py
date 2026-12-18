"""Ticket commands (#798 U11): a Lead as one ledger item with a lease, an inbox and a root.

A ticket is an ordinary ledger item that also carries acs, next, workers, authority, lock, inbox
and seen. Every command runs under the ledger lock, so two wakes at once serialise and exactly one
takes the lease. Nothing here relies on a delegate_task completion reaching another thread (probe
P2): a worker's done event is read from the ledger's attempt rows. Spec: plan 798, Part 4.
"""
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from flowstate_core import ledger_brief
from flowstate_core.aliases import canon
from flowstate_core.conductor_registry import (
    Fail, ROOT_MARK, coordinator_successor, current_t3_thread, is_coordinator, is_stale, live_scope, one_thread_token,
    require_rotation_dispatch,
)
from flowstate_core.constants import EXIT_BUSY, EXIT_INVALID_ITEM

# Lease: wakes run about 22 an hour at about 6 calls each (U9 probe P6, 2026-11-29, mean 21.6 wakes/h and
# 6.2 calls/wake), so a wake lasts a few minutes. Ten minutes covers it with room; every ticket write
# renews it, and a longer wake keeps writing. The plan's first guess of 20 minutes was cut by P6.
LEASE_SECONDS = 10 * 60
WORKER_FIELDS = 3  # --worker task:stage:tier, the plan's worker fields minus the start time ticket stamps itself.
NOTE_CHARS = 200 # An inbox note is a pointer, not the payload.
LANDING_SCOPE = "agent-config"
# #798 U11 wake output contract: at most 25 lines and 2,000 chars, as takeover. Row caps below give at most
# 4 head lines + 3 section heads + 3 "... N more" + 14 rows = 24 lines of 78 chars + line ends = 1,920 chars.
WAKE_LINE_WIDTH = 78
AC_ROWS, WORKER_ROWS, INBOX_ROWS = 5, 4, 5  # Rows shown per section; the rest collapse to "... N more".


def utc_now():
    return datetime.now(timezone.utc)


def iso(moment):
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_time(text):
    try:
        stamp = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def lease_live(lock):
    expires = parse_time((lock or {}).get("expires"))
    return bool(expires and expires > utc_now())


def new_lock(session, previous=None):
    now = utc_now()
    lock = previous if lease_live(previous) and previous.get("granted") else {
        "granted": iso(now), "id": str(uuid4()),
    }
    return dict(lock, holder=session, expires=iso(now + timedelta(seconds=LEASE_SECONDS)))


def get_ticket(data, find_item, item_id):
    item = find_item(data, item_id)
    if "lock" not in item:
        raise Fail(f"item {item_id} is not a ticket (ticket open)", EXIT_INVALID_ITEM)
    return item


def require_open(item):
    if item["state"] in ledger_brief.CLOSED:
        raise Fail(f"ticket {item['id']} is {item['state']}", EXIT_INVALID_ITEM)


def root_problem(data, root):
    """Why root is not a live Coordinator or --david registration, or None when it is."""
    if root in (data.get("settled") or {}):
        return f"{root} is settled"
    if is_coordinator(data, root):
        return "is stale" if is_stale(data["coordinators"][root].get("seen")) else None
    scope = live_scope(data, root)
    entry = data["conductors"].get(scope) if scope else None
    if not entry or entry.get("root") != ROOT_MARK:
        return "is not a live orchestrator or --david registration"
    return "is stale" if is_stale(entry.get("seen")) else None


def require_holder(item, session):
    """The caller must be the lock's holder. An expired lease nobody took still belongs to its holder."""
    holder = (item.get("lock") or {}).get("holder")
    if not holder:
        raise Fail(f"ticket {item['id']} has no lock; run ticket wake first", EXIT_INVALID_ITEM)
    if holder != session:
        raise Fail(f"{session} does not hold ticket {item['id']} (held by {holder})", EXIT_INVALID_ITEM)


def add_event(item, task, kind, note=""):
    """Queue one event. A task id already queued or processed is a no-op, so a repeat is harmless."""
    if task in item["seen"] or any(event["task"] == task for event in item["inbox"]):
        return "duplicate"
    item["inbox"].append({"task": task, "kind": kind, "note": note[:NOTE_CHARS], "at": iso(utc_now())})
    return "queued"


def worker_status(data, worker):
    """running, or done with the outcome, read from the ledger's attempt rows for this worker's task."""
    rows = [row for row in (data.get("attempts") or {}).values() if row.get("task") == worker["task"]]
    closed = [row for row in rows if row.get("outcome") not in (None, "open")]
    if closed and len(closed) == len(rows):
        return "done", closed[-1]["outcome"]
    return "running", ""


def worker_rows(data, item):
    """Workers still on the ticket as (task, status, outcome, worker), finished ones first."""
    rows = [(w["task"], *worker_status(data, w), w) for w in item["workers"]]
    return sorted(rows, key=lambda row: row[1] != "done")


def pending_count(data, item):
    return len(item["inbox"]) + sum(1 for _, status, _, _ in worker_rows(data, item) if status == "done")


def caller_token(session):
    """The calling thread: t3:<T3CODE_THREAD_ID> when set (as takeover reads it), else the --session flag."""
    thread = os.environ.get("T3CODE_THREAD_ID", "").strip()
    return f"t3:{thread}" if thread else (session or "").strip()


def open_ticket(data, args):
    root = one_thread_token(args.root, "--root")
    caller = caller_token(args.session)
    if caller != root:
        raise Fail(f"the caller ({caller or 'no identity'}) must be --root {root}; only a root opens its ticket",
                   EXIT_INVALID_ITEM)
    problem = root_problem(data, root)
    if problem:
        raise Fail(f"--root {root} {problem}", EXIT_INVALID_ITEM)
    stamp = iso(utc_now())
    item = {"id": max((i["id"] for i in data["items"]), default=0) + 1, "repo": canon(data, args.repo),
            "title": args.title, "state": "queued", "owner": "", "branch": "", "started": stamp,
            "updated": stamp, "note": "", "from": "", "pair": "", "question": "", "answer": "",
            "answered_via": "", "answered_at": "", "goal": args.goal or args.title,
            "acs": [{"text": text, "done": False} for text in args.ac], "next": "", "workers": [],
            "coordinator": root, "authority": {"root": root, "granted": stamp}, "lock": None,
            "inbox": [], "seen": []}
    data["items"].append(item)
    return item


def fit(line):
    text = ledger_brief.one_line(line)
    return text if len(text) <= WAKE_LINE_WIDTH else text[:WAKE_LINE_WIDTH - 1] + "…"


def section(head, rows, limit):
    """A head line, then up to limit rows, then one "... N more" line for the rest."""
    lines = [fit(head)] + [fit("  " + row) for row in rows[:limit]]
    if len(rows) > limit:
        lines.append(f"  ... {len(rows) - limit} more")
    return lines


def wake_lines(data, item):
    acs = item["acs"]
    todo = [f"[ ] {n} {ac['text']}" for n, ac in enumerate(acs, 1) if not ac["done"]]
    workers = [f"{status} {task}" + (f" {outcome}" if outcome else f" {w['stage']} {w['tier']}")
               for task, status, outcome, w in worker_rows(data, item)]
    inbox = [f"{event['task']} {event['kind']} {event['note']}".rstrip() for event in item["inbox"]]
    lines = [fit(f"ticket #{item['id']} {item['repo']}: {item['title']}"),
             fit(f"lease {item['lock']['holder']} until {item['lock']['expires']}"),
             fit(f"goal: {item['goal']}"), fit(f"next: {item['next'] or 'none'}")]
    lines += section(f"acs {len(acs) - len(todo)}/{len(acs)} done", todo, AC_ROWS)
    lines += section(f"workers {len(workers)}", workers, WORKER_ROWS)
    lines += section(f"inbox {len(inbox)}", inbox, INBOX_ROWS)
    return lines


def cmd_open(args, locked, load, save):
    with locked():
        data = load()
        item = open_ticket(data, args)
        save(data)
    print(item["id"])


def cmd_wake(args, locked, load, save, find_item):
    session = one_thread_token(args.session, "--session")
    with locked():
        data = load()
        item = get_ticket(data, find_item, args.id)
        lock = item["lock"]
        require_open(item)
        queued = False
        if args.task:  # Recorded whether this wake wins the lease or loses it.
            queued = add_event(item, args.task, args.kind, args.note) == "queued"
        try:
            require_rotation_dispatch(data, canon(data, item["repo"]), session)
        except Fail:
            if queued:
                save(data)
            raise
        if lock and lock["holder"] != session and lease_live(lock):
            if args.task:
                save(data)
            print(f"busy: {lock['holder']} holds ticket {args.id} until {lock['expires']}")
            return EXIT_BUSY
        mine = lock and lock["holder"] == session
        item["lock"] = new_lock(session, lock if mine else None)
        item["updated"] = iso(utc_now())
        save(data)
        lines = wake_lines(data, item)
    print("\n".join(lines))


def cmd_event(args, locked, load, save, find_item):
    with locked():
        data = load()
        item = get_ticket(data, find_item, args.id)
        require_open(item)
        outcome = add_event(item, args.task, args.kind, args.note)
        save(data)
    print(outcome)


def apply_ack(item, task):
    item["inbox"] = [event for event in item["inbox"] if event["task"] != task]
    item["workers"] = [w for w in item["workers"] if w["task"] != task]
    if task not in item["seen"]:
        item["seen"].append(task)


def apply_update(item, args):
    if args.next is not None:
        item["next"] = args.next
    for number in args.done:
        if not 1 <= number <= len(item["acs"]):
            raise Fail(f"ticket {item['id']} has no AC {number}", EXIT_INVALID_ITEM)
        item["acs"][number - 1]["done"] = True
    for spec in args.worker:
        parts = spec.split(":", WORKER_FIELDS - 1)
        if len(parts) != WORKER_FIELDS or not all(parts):
            raise Fail(f"--worker wants task:stage:tier, got '{spec}'", EXIT_INVALID_ITEM)
        if all(w["task"] != parts[0] for w in item["workers"]):
            item["workers"].append(dict(zip(("task", "stage", "tier"), parts), started=iso(utc_now())))


def held_write(args, locked, load, save, find_item, change):
    """Run change(data, item) as the holder, renew the lease, save."""
    with locked():
        data = load()
        item = get_ticket(data, find_item, args.id)
        require_holder(item, args.session)
        change(data, item)
        item["lock"] = new_lock(args.session, item["lock"])
        item["updated"] = iso(utc_now())
        save(data)


def cmd_release(args, locked, load, save, find_item):
    with locked():
        data = load()
        item = get_ticket(data, find_item, args.id)
        require_holder(item, args.session)
        waiting = pending_count(data, item)
        if waiting:
            raise Fail(f"ticket {item['id']} inbox has {waiting} events; ack them before release", EXIT_INVALID_ITEM)
        item["lock"] = None
        item["updated"] = iso(utc_now())
        save(data)
    print("released")


def require_authority(data, item, session):
    require_open(item)
    require_holder(item, session)
    if not lease_live(item["lock"]):
        raise Fail(f"lease of ticket {item['id']} expired at {item['lock']['expires']}", EXIT_INVALID_ITEM)
    root = item["authority"]["root"]
    problem = root_problem(data, coordinator_successor(data, root))
    if problem:
        raise Fail(f"root {root} {problem}", EXIT_INVALID_ITEM)


def cmd_authority(args, load, find_item):
    """Exit 0 only for the holder of a live lease under a live root. Replaces `chain` for a ticket's wake."""
    caller = current_t3_thread()
    if args.session != caller:
        raise Fail("runtime thread does not match --session", EXIT_INVALID_ITEM)
    data = load()
    item = get_ticket(data, find_item, args.id)
    require_authority(data, item, caller)
    if args.landing and canon(data, item["repo"]) != canon(data, LANDING_SCOPE):
        raise Fail(f"{item['repo']} is outside the ticket landing scope for ticket {item['id']}", EXIT_INVALID_ITEM)
    root = item["authority"]["root"]
    print(f"authority ok root={root}")


def cmd_stale(args, load):
    """Open tickets with events waiting and no live lease: a wake was lost."""
    data = load()
    for item in data["items"]:
        if "lock" not in item or item["state"] in ledger_brief.CLOSED or lease_live(item["lock"]):
            continue
        waiting = pending_count(data, item)
        if waiting:
            print(f"#{item['id']} {item['repo']}: {waiting} waiting, lease {'expired' if item['lock'] else 'none'}")


def register(sub, locked, load, save, find_item):
    root = sub.add_parser("ticket", help="ticket leads: open, wake, event, ack, update, release, authority, stale")
    cmds = root.add_subparsers(dest="ticket_command", required=True)

    def add(name, func, *, item=True, session=False, helptext=""):
        parser = cmds.add_parser(name, help=helptext)
        if item:
            parser.add_argument("id", type=int)
        if session:
            parser.add_argument("--session", required=True, help="t3:<thread id>")
        parser.set_defaults(func=func)
        return parser

    opened = add("open", lambda a: cmd_open(a, locked, load, save), item=False, helptext="file a ticket")
    opened.add_argument("--repo", required=True)
    opened.add_argument("--title", required=True)
    opened.add_argument("--goal")
    opened.add_argument("--ac", action="append", default=[], help="acceptance criterion; repeatable")
    opened.add_argument("--root", required=True, help="t3:<id> of the live orchestrator or --david root")
    opened.add_argument("--session", help="caller's t3:<id> when env T3CODE_THREAD_ID is unset; must equal --root")
    wake = add("wake", lambda a: cmd_wake(a, locked, load, save, find_item), session=True,
               helptext=f"take the lease and print the ticket; exit {EXIT_BUSY} when another session holds it")
    event = add("event", lambda a: cmd_event(a, locked, load, save, find_item),
                helptext="queue an event; a repeat of a task id is a no-op")
    for target, needed in ((wake, False), (event, True)):
        target.add_argument("--task", required=needed, help="worker task id")
        target.add_argument("--kind", default="done")
        target.add_argument("--note", default="")
    add("ack", lambda a: held_write(a, locked, load, save, find_item, lambda d, i: apply_ack(i, a.task)),
        session=True, helptext="mark an event or worker processed").add_argument("--task", required=True)
    update = add("update", lambda a: held_write(a, locked, load, save, find_item, lambda d, i: apply_update(i, a)),
                 session=True, helptext="set next, mark ACs done, add workers; renews the lease")
    update.add_argument("--next")
    update.add_argument("--done", type=int, action="append", default=[], help="1-based AC number")
    update.add_argument("--worker", action="append", default=[], help="task:stage:tier")
    add("release", lambda a: cmd_release(a, locked, load, save, find_item), session=True,
        helptext="give up the lease; refused while events wait")
    add("authority", lambda a: cmd_authority(a, load, find_item), session=True,
        helptext="exit 0 only for a live lease held by --session under a live root; "
             "a closed ticket is refused").add_argument("--landing", action="store_true",
                                                      help="also require the authorized landing scope")
    add("stale", lambda a: cmd_stale(a, load), item=False, helptext="open tickets whose wake was lost")
