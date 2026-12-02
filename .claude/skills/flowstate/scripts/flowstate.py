#!/usr/bin/env python3
"""Flowstate ledger CLI. See reference/config.md for store selection."""
import argparse
import contextlib
import json
import os
import secrets
import sys
import time
from datetime import datetime, timezone

import ledger_commands
import ticket
from flowstate_core import aged_questions, ledger_brief, ledger_levels, play_gate, schema, write_guard
from flowstate_core.aliases import canon, register as register_rekey
from flowstate_core.attempt_receipts import register as register_receipts
from flowstate_core.conductor_launch import register as register_launch
from flowstate_core.conductor_registry import Fail, check_root_claim, hand_off, hello_entry, who_rows
from flowstate_core.constants import BUSY_RETRY_SECONDS, EXIT_ALREADY_ANSWERED, EXIT_INVALID_ITEM, LOCK_RETRY_SECONDS
from flowstate_core.ledger_brief import CLOSED, is_open_question, open_questions, question_lines, with_note
from flowstate_core.ledger_decision import add_decision_args, add_rank_args, given, read_captures, read_options
from flowstate_core.schema import ASK_STATE, LEGACY_ASK_STATE, canon_state
from flowstate_core.store import store_dir

STATES = ("queued", "running", "blocked", ASK_STATE, "landed", "dropped")
VIA = ("terminal", "discord", "page", "coordinator")
LOCK_WAIT = 10.0
LOCK_STALE = 30.0
RETRIES = 40


def ledger_path():
    return store_dir() / "ledger.json"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def retry_busy(action, what):
    """Run action(); retry a Windows sharing violation (PermissionError) for ~2 s."""
    for attempt in range(RETRIES):
        try:
            return action()
        except PermissionError as err:
            if attempt == RETRIES - 1:
                raise Fail(f"cannot {what}, file is busy or locked: {err.filename or err}", 1)
            time.sleep(BUSY_RETRY_SECONDS)


def load():
    path = ledger_path()
    try:
        text = retry_busy(lambda: path.read_text(encoding="utf-8"), "read the ledger")
    except FileNotFoundError:
        return schema.new_ledger()
    try:
        data = json.loads(text)
    except ValueError:
        raise Fail(f"ledger is not valid JSON: {path}", 1)
    data.setdefault("items", [])
    data.setdefault("conductors", {})

    return schema.upgrade(data)


def save(data):
    path = ledger_path()
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(schema.stored_form(data), indent=2, ensure_ascii=False), encoding="utf-8")
        retry_busy(lambda: os.replace(tmp, path), "write the ledger")
    except (Fail, OSError) as err:
        tmp.unlink(missing_ok=True)
        if isinstance(err, Fail):
            raise
        raise Fail(f"cannot write the ledger: {err}", 1)


def read_token(lock):
    try:
        return lock.read_text(encoding="utf-8")
    except OSError:
        return None


def reap_stale(lock, seen_token):
    """Remove the stale lock whose token the caller saw. True if this call removed it.

    Moving the file aside is atomic, so only one reaper gets the stale file. A reaper that
    raced a new owner can end up holding that owner's fresh lock; it then checks token and
    age and links the lock back. Linking cannot overwrite, so a lock someone created in
    that gap is never clobbered. The gap is microseconds, against a 30 s staleness bar.
    """
    aside = lock.with_name(f"{lock.name}.reap.{os.getpid()}.{secrets.token_hex(4)}")
    try:
        os.rename(lock, aside)
    except OSError:
        return False  # already gone, or its owner holds it open (Windows): not ours
    try:
        stale = read_token(aside) == seen_token and time.time() - aside.stat().st_mtime > LOCK_STALE
        if not stale:
            with contextlib.suppress(OSError):
                os.link(aside, lock)
        return stale
    except OSError:
        return False
    finally:
        aside.unlink(missing_ok=True)


@contextlib.contextmanager
def locked():
    lock = store_dir(create=True) / "ledger.json.lock"
    token = f"{os.getpid()}:{secrets.token_hex(8)}"
    deadline = time.monotonic() + LOCK_WAIT
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):  # Windows raises the second while the lock is being deleted
            if time.monotonic() > deadline:
                raise Fail(f"ledger is locked: {lock}", 1)
            with contextlib.suppress(OSError):  # gone or being deleted: the next open settles it
                if time.time() - lock.stat().st_mtime > LOCK_STALE and reap_stale(lock, read_token(lock)):
                    continue
            time.sleep(LOCK_RETRY_SECONDS)
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(token)
        break
    try:
        yield
    finally:
        if read_token(lock) == token:
            lock.unlink(missing_ok=True)


def check_state(state):
    """Refuse an unknown state. Callers pass it through canon_state (the --state type) first."""
    if state not in STATES:
        raise Fail(f"invalid state '{state}', use one of: {', '.join(STATES)} ({LEGACY_ASK_STATE} is an alias)", 2)


def existing_add(items, args):
    open_items = ledger_brief.open_items(items, args.repo)
    if args.once_key is not None:
        return next((item for item in open_items if item.get("once_key") == args.once_key), None)
    return next((item for item in open_items
                 if item.get("goal") == args.goal and item["title"] == args.title), None)


def print_add_result(args, item_id, status):
    print(json.dumps({"id": item_id, "status": status}) if args.json else item_id)


def cmd_add(args):
    if args.state is not None:
        check_state(args.state)
    if args.once_key is not None and not args.once:
        raise Fail("--once-key requires --once", EXIT_INVALID_ITEM)
    with locked():
        data = load()
        args.repo, args.from_ = canon(data, args.repo), canon(data, args.from_)
        if getattr(args, "once", False):
            match = existing_add(data["items"], args)
            if match is not None:
                if args.parent is not None or args.after:
                    item_id = match["id"]
                    raise Fail(
                        f"--once matched existing item #{item_id} and links were not applied; "
                        f"use set {item_id} --parent/--after instead",
                        EXIT_INVALID_ITEM,
                    )
                print_add_result(args, match["id"], "existing")
                return
        new_id = max((i["id"] for i in data["items"]), default=0) + 1
        level_edits = ledger_levels.changes(args, data, {"id": new_id})
        play_gate.check_start(data, {"id": new_id}, level_edits, args.state)
        stamp = now()
        data["items"].append({
            "id": new_id,
            "repo": args.repo,
            "title": args.title,
            "state": args.state or "queued",
            "owner": args.owner or "",
            "branch": args.branch or "",
            "started": stamp,
            "updated": stamp,
            "note": args.note,
            "from": args.from_ or "",
            "pair": args.pair if args.pair is not None else "",
            "question": "",
            "answer": "",
            "answered_via": "",
            "answered_at": "",
            **given(args, "priority", "goal", "once_key"),
            **level_edits,
        })
        save(data)
    print_add_result(args, new_id, "filed")


def find_item(data, item_id):
    item = next((i for i in data["items"] if i["id"] == item_id), None)
    if item is None:
        raise Fail(f"no item with id {item_id}", 2)

    return item


def cmd_ask(args):
    if not args.question.strip():
        raise Fail("question is empty", 2)
    options = read_options(args.options)
    captures, labels = read_captures(args.capture, args.capture_as)
    with locked():
        data = load()
        item = find_item(data, args.id)
        stamp = now()
        item.update({
            "state": ASK_STATE, "question": args.question, "options": options,
            "captures": captures, "capture_labels": labels,
            "answer": "", "answered_via": "", "answered_at": "",
            "asked_at": stamp, "updated": stamp,
        })
        save(data)


def cmd_answer(args):
    if not args.text.strip():
        raise Fail("answer text is empty", 2)
    with locked():
        data = load()
        item = find_item(data, args.id)
        if not item.get("question") and item["state"] != ASK_STATE:
            raise Fail(f"item {args.id} has no open question", 2)
        if item.get("answer"):
            print(f"already answered via {item.get('answered_via', '')} "
                  f"at {item.get('answered_at', '')}: {item['answer']}")

            return EXIT_ALREADY_ANSWERED
        if item["state"] != ASK_STATE:
            raise Fail(f"item {args.id} has no open question", 2)
        stamp = now()
        item["question"] = item.get("question") or item["title"]
        item.update({
            "answer": args.text, "answered_via": args.via, "answered_at": stamp,
            "state": "queued", "updated": stamp,
        })
        save(data)
    print("answered")


def cmd_questions(args):
    data = load()
    repo = canon(data, args.repo) if args.repo else None
    if args.json:
        print(json.dumps(open_questions(data["items"], repo), indent=2, ensure_ascii=False))
        return
    for line in question_lines(data["items"], repo):
        print(line)


def with_pair_landed(items):
    by_id = {i["id"]: i for i in items}
    out = []
    for item in items:
        item = dict(item)
        if item.get("pair") not in ("", None):
            paired = by_id.get(item["pair"])
            item["pair_landed"] = bool(paired and paired["state"] == "landed")
        out.append(item)

    return out


def cmd_list(args):
    data = load()
    items = data["items"]
    if args.repo:
        items = [i for i in items if i["repo"] == canon(data, args.repo)]
    if args.open:
        items = [i for i in items if i["state"] not in CLOSED]
    if args.json:
        print(json.dumps(with_pair_landed(items), indent=2, ensure_ascii=False))
        return
    if args.running:
        for line in ledger_brief.running_lines(items, args.repo):
            print(line)
        return
    for item in items:
        line = f"#{item['id']} [{item['state']}] {item['repo']}: {item['title']}"
        if item["owner"]:
            line += f" ({item['owner']})"
        if item["branch"]:
            line += f" on {item['branch']}"
        print(with_note(line, item))


def cmd_brief(args):
    data = load()
    items = data["items"]
    if args.repo:
        args.repo = canon(data, args.repo)
        lines = ledger_brief.brief_for_key(items, args.repo)
        if not lines:
            lines = [f"{args.repo}: nothing open"]
    else:
        lines = []
        repos = sorted({i["repo"] for i in items if i["state"] not in CLOSED})
        for repo in repos:
            lines.append(repo)
            lines += ledger_brief.repo_lines(items, repo, indent="  ")
        landed = ledger_brief.landed_items(items)
        if landed:
            lines.append("landed")
            lines += ["  " + ledger_brief.item_line(i) for i in landed]
        if not lines:
            lines = ["ledger empty"]
    print("\n".join(ledger_brief.cap(lines)))


def cmd_hello(args):
    if args.root:
        check_root_claim(args.session, os.environ.get("T3CODE_THREAD_ID", "").strip())
    with locked():
        data = load()
        args.repo = canon(data, args.repo)
        fields = {"path": args.path, "heartbeat": args.heartbeat, "rotate": args.rotate, "root": args.root}
        data["conductors"][args.repo] = hello_entry(data["conductors"].get(args.repo), args.session, now(), fields)
        save(data)


def cmd_who(args):
    rows = who_rows(load()["conductors"])
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return
    for row in rows:
        line = f"{row['repo']}  {row['session']}  {row['seen']}"
        if "path" in row:
            line += f"  {row['path']}"
        print(f"{line}  stale" if row["stale"] else line)


def cmd_handoff(args):
    with locked():
        data = load()
        args.scope = canon(data, args.scope) if args.scope else None
        scope, old = hand_off(data, args.from_, args.to, args.note, now(), args.scope)
        save(data)
    print(f"scope {scope}")
    print(f"heartbeat {old.get('heartbeat') or 'none'}")
    print(f"lead {data['conductors'][scope]['lead']}")


def register_items(sub):
    add = sub.add_parser("add", help="add an item, prints its id")
    add.add_argument("--repo", required=True)
    add.add_argument("--title", required=True)
    add.add_argument("--state", type=canon_state)
    add.add_argument("--owner")
    add.add_argument("--branch")
    add.add_argument("--from", dest="from_")
    add.add_argument("--pair", type=int)
    add.add_argument("--note", default="", help="initial item note")
    add.add_argument("--once", action="store_true", help="reuse an open item with the same repo, goal and title")
    add.add_argument("--once-key", help="with --once, reuse an open item with this key in the same repo")
    add.add_argument("--json", action="store_true", help="report the item ID and whether it was filed or reused")
    add_rank_args(add)
    add.set_defaults(func=cmd_add)

    setp = sub.add_parser("set", help="change an item")
    ledger_levels.register_set(setp, locked, load, save, now, find_item, check_state)

    lst = sub.add_parser("list", help="list items")
    lst.add_argument("--open", action="store_true")
    lst.add_argument("--repo")
    view = lst.add_mutually_exclusive_group()
    view.add_argument("--json", action="store_true")
    view.add_argument("--running", action="store_true", help=f"compact view of running, {ASK_STATE} and blocked items")
    lst.set_defaults(func=cmd_list)

    brief = sub.add_parser("brief", help="at most 25 lines of status, 200 characters per line")
    brief.add_argument("--repo")
    brief.set_defaults(func=cmd_brief)

    ask = sub.add_parser("ask", help=f"park a question for the user on an item (state {ASK_STATE})")
    ask.add_argument("id", type=int)
    ask.add_argument("--question", required=True)
    ask.add_argument("--capture", action="append", help="absolute path of a capture file or folder; repeatable")
    add_decision_args(ask)
    ask.set_defaults(func=cmd_ask)

    answer = sub.add_parser("answer", help="answer an open question; first answer wins, else exit 3")
    answer.add_argument("id", type=int)
    answer.add_argument("--text", required=True)
    answer.add_argument("--via", required=True, choices=VIA)
    answer.set_defaults(func=cmd_answer)

    questions = sub.add_parser("questions", help="list open questions")
    questions.add_argument("--repo")
    questions.add_argument("--json", action="store_true")
    questions.set_defaults(func=cmd_questions)


def build_parser():
    parser = argparse.ArgumentParser(prog="conductor-ledger")
    sub = parser.add_subparsers(dest="command", required=True)
    register_items(sub)
    hello = sub.add_parser("hello", help="record this repo's live conductor session")
    hello.add_argument("--repo", required=True)
    hello.add_argument("--session", required=True)
    hello.add_argument("--path", help="the conductor's repo folder; the launcher hook sends it, and a scope key needs one")
    hello.add_argument("--heartbeat", help="host scheduled-task id that keeps this conductor awake")
    hello.add_argument("--rotate", action="store_true",
                       help="this conductor rotates to a successor thread instead of asking the user to clear")
    hello.add_argument("--root", "--david", dest="root", action="store_true",
                       help="mark this registration a chain root: the user typed /lead in this top-level thread "
                            "(--david is the legacy spelling)")
    hello.set_defaults(func=cmd_hello)

    handoff = sub.add_parser("handoff", help="move a scope from one conductor thread to its successor")
    handoff.add_argument("--from", dest="from_", required=True, help="t3:<old thread id>")
    handoff.add_argument("--to", required=True, help="t3:<new thread id>")
    handoff.add_argument("--note", required=True, help="handoff text of 15 lines or fewer, or a path to it")
    handoff.add_argument("--scope", help="the key to move, required when --from holds more than one")
    handoff.set_defaults(func=cmd_handoff)

    who = sub.add_parser("who", help="list conductor sessions; stale = unseen for over 24 h")
    who.add_argument("--json", action="store_true")
    who.set_defaults(func=cmd_who)
    register_receipts(sub, locked, load, save)
    register_launch(sub, locked, load, save, now)
    register_rekey(sub, locked, load, save, store_dir)
    ledger_commands.register(sub, locked, load, save, now, find_item)
    ticket.register(sub, locked, load, save, find_item)
    ledger_levels.register(sub, locked, load, save, now, find_item, CLOSED)
    ledger_brief.register(sub, cmd_brief, load, canon, is_open_question, CLOSED)
    aged_questions.register(sub, load)
    sub.add_parser("store-path", help="print the resolved ledger store directory").set_defaults(
        func=lambda _: print(store_dir()))
    return parser


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    refused = write_guard.guard(write_guard.command_name(args), os.environ, sys.stderr)
    if refused:
        return refused
    try:
        return args.func(args) or 0
    except Fail as err:
        print(f"conductor-ledger: {err}", file=sys.stderr)
        return err.code


if __name__ == "__main__":
    sys.exit(main())
