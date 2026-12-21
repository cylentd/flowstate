#!/usr/bin/env python3
"""Flowstate ledger CLI. See reference/config.md for store selection."""
import argparse
import json
import os
import sys
import time  # Legacy by-path callers patch the shared time module.
from datetime import date, datetime, timezone
from pathlib import Path  # Legacy by-path callers patch pathlib file reads.

import ledger_commands
import preflight
import ticket
from flowstate_core import aged_questions, answer_notify, batch, greet, idle_check, ledger_brief, ledger_compact, ledger_io, ledger_levels, ledger_move, play_gate, worker_fleet, write_guard
from flowstate_core import coordinator_rotation, coordinator_seen, fable_grant, lead_rotation, looks_links, taste_receipt, worker_routing
from flowstate_core.aliases import canon, register as register_rekey, reject_path_key
from flowstate_core.attempt_delivery import register as register_delivery
from flowstate_core.attempt_receipts import expired_by_item, register as register_receipts
from flowstate_core.conductor_launch import register as register_launch
from flowstate_core.conductor_registry import (
    Fail, caller_lead_scopes, hand_off, hello_entry, require_unretired,
    settle_lines, stale_coordinator_lines, t3_tokens, who_rows,
)
from flowstate_core.self_pull import answer_lines
from flowstate_core.constants import EXIT_ALREADY_ANSWERED, EXIT_INVALID_ITEM, LEDGER_FREE_COMMANDS, LEDGER_LOCK_WAIT
from flowstate_core.coordinator_reports import register as register_coordinator_reports
from flowstate_core.remote_attempt_ledger import register as register_remote_ledger
from flowstate_core.remote_attempt_worker import COMMANDS as REMOTE_WORKER_COMMANDS
from flowstate_core.remote_attempt_worker import register as register_remote_worker
from flowstate_core.ledger_brief import CLOSED, is_open_question, open_questions, question_lines
from flowstate_core.stuck_queue import flag_lines
from flowstate_core.ledger_decision import (
    add_decision_args, add_rank_args, check_ask, given, read_captures, read_options, read_status_summary,
)
from flowstate_core.ledger_io import reap_stale
from flowstate_core.resume import print_status
from flowstate_core.resume_state import park_pending
from flowstate_core.scope_conformance import emit_registration_warnings
from flowstate_core.startup_digest import register as register_digest
from flowstate_core.store import store_dir

STATES = ("queued", "running", "blocked", "needs-david", "landed", "dropped")
VIA = ("terminal", "discord", "page", "orchestrator", "coordinator")
LOCK_WAIT = LEDGER_LOCK_WAIT


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def ledger_path():
    return ledger_io.ledger_path(store_dir())


def load():
    return ledger_io.load(ledger_path())


def save(data, *, expire_attempts=True):
    ledger_io.save(data, ledger_path(), expire_attempts=expire_attempts)


def locked():
    return ledger_io.locked(store_dir(create=True), wait=LOCK_WAIT)


def check_state(state):
    if state not in STATES:
        raise Fail(f"invalid state '{state}', use one of: {', '.join(STATES)}", 2)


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
    reject_path_key(args.repo)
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
    summary = read_status_summary(args)
    taste = taste_receipt.gate(captures, args.taste_exempt)
    with locked():
        data = load()
        item = find_item(data, args.id)
        check_ask(item["title"], options, labels.values())
        stamp = now()
        park_pending(item)
        if taste:
            item["taste"] = taste
        else:
            item.pop("taste", None)
        item.update({
            "state": "needs-david", "question": args.question, "options": options,
            "captures": captures, "capture_labels": labels,
            "answer": "", "answered_via": "", "answered_at": "",
            "asked_at": stamp, "updated": stamp,
        })
        if summary:
            item["status_summary"] = summary
        else:
            item.pop("status_summary", None)
        save(data)


def cmd_answer(args):
    if not args.text.strip():
        raise Fail("answer text is empty", 2)
    with locked():
        data = load()
        item = find_item(data, args.id)
        if not item.get("question") and item["state"] != "needs-david":
            raise Fail(f"item {args.id} has no open question", 2)
        if item.get("answer"):
            print(f"already answered via {item.get('answered_via', '')} "
                  f"at {item.get('answered_at', '')}: {item['answer']}")
            return EXIT_ALREADY_ANSWERED
        if item["state"] != "needs-david":
            raise Fail(f"item {args.id} has no open question", 2)
        stamp = now()
        item["question"] = item.get("question") or item["title"]
        item.update({
            "answer": args.text, "answered_via": args.via, "answered_at": stamp,
            "state": "queued", "updated": stamp,
        })
        item.pop("acted_at", None)
        save(data)
    print("answered")
    warning = answer_notify.notify_coordinator(data, item)  # outside the lock: the send may take seconds
    if warning:
        print(warning, file=sys.stderr)


def cmd_answers(args):
    data = load()
    rows = answer_notify.answers_since(data["items"], args.since)
    if args.repo:
        scope = canon(data, args.repo)
        rows = [row for row in rows if row["repo"] == scope]
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return
    for row in rows:
        print(f"#{row['id']} {row['answered_at']} via {row.get('answered_via', '')}: "
              f"{row.get('title', '')} -> {row['answer']}")


def cmd_questions(args):
    data = load()
    repo = canon(data, args.repo) if args.repo else None
    for line in stale_coordinator_lines(data, [repo] if repo else data["conductors"]):
        print(line, file=sys.stderr)
    asks = open_questions(data["items"], repo)
    base = looks_links.looks_base()
    if asks and not base:  # #1499: an ask without its link cannot be answered
        raise Fail(looks_links.UNSET_REASON.format(ids=", ".join(f"#{a['id']}" for a in asks)), 2)
    if args.json:
        rows = [dict(a, link=looks_links.looks_link(base, a["id"])) for a in asks]
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return
    for line, ask in zip(question_lines(data["items"], repo), asks):
        print(f"{line} · {looks_links.looks_link(base, ask['id'])}")


def cmd_list(args):
    data = load()
    repo, open_only = args.repo, args.open
    own_scopes = ()
    if not (repo or open_only or args.running or args.all):
        own_scopes = caller_lead_scopes(data)
    items = data["items"]
    if own_scopes:
        items = [i for i in items if i["repo"] in own_scopes and i["state"] not in CLOSED]
    elif repo:
        scope = canon(data, repo)
        items = [i for i in items if i["repo"] == scope]
    if open_only:
        items = [i for i in items if i["state"] not in CLOSED]
    if args.json:
        pair_items = data["items"] if own_scopes else items
        print(json.dumps(ledger_brief.with_pair_landed(items, pair_items), indent=2, ensure_ascii=False))
        return
    if args.running:
        for line in ledger_brief.running_lines(items, args.repo, expired=expired_by_item(data)):
            print(line)
        return
    if len(own_scopes) == 1:
        repo, open_only = own_scopes[0], True
    for line in ledger_brief.list_lines(items, repo, open_only, all_items=args.all):
        print(line)


def cmd_brief(args):
    if args.json:
        return print_status(store_dir(), args.repo)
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
    flags = flag_lines(data, datetime.now(timezone.utc), [args.repo] if args.repo else None)  # first, so the cap never clips them (#1841)
    print("\n".join(ledger_brief.cap(flags + lines)))


def cmd_hello(args):
    reject_path_key(args.repo)
    with locked():
        data = load()
        args.repo = canon(data, args.repo)
        for token in t3_tokens(args.session):
            require_unretired(data, args.repo, token)
        fields = {"path": args.path, "heartbeat": args.heartbeat, "rotate": args.rotate, "owner": args.owner}
        old = data["conductors"].get(args.repo) or {}
        if not t3_tokens(old.get("session")) & t3_tokens(args.session):
            data.get("coordinator_bindings", {}).pop(args.repo, None)
        entry = hello_entry(old, args.session, now(), fields)
        data["conductors"][args.repo] = entry
        save(data)
    emit_registration_warnings(args.path, sys.stderr)
    preflight.emit_context_bloat_warnings(entry.get("path"), sys.stderr)


def cmd_who(args):
    data = load()
    rows = who_rows(data["conductors"])
    if not args.all:
        rows = [row for row in rows if not row["stale"]]
    for line in stale_coordinator_lines(data, [row["repo"] for row in rows]):
        print(line, file=sys.stderr)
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
    for line in settle_lines(data, args.from_) + answer_lines(data, scope):
        print(line)


def register_items(sub):
    add = sub.add_parser("add", help="add an item, prints its id")
    add.add_argument("--repo", required=True)
    add.add_argument("--title", required=True)
    add.add_argument("--state")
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

    ledger_levels.register_set(sub.add_parser("set", help="change an item"), locked, load, save, now, find_item, check_state)

    ledger_move.register(sub, locked, load, save, find_item)

    lst = sub.add_parser("list", help="list items",
                         description="Without filters, a registered Lead sees open items in its own scopes. "
                                     "Other callers see all items.")
    lst.add_argument("--open", action="store_true", help="show open items across scopes unless --repo is set")
    lst.add_argument("--all", action="store_true", help="show all items for retrospectives (can be filtered)")
    lst.add_argument("--repo")
    view = lst.add_mutually_exclusive_group()
    view.add_argument("--json", action="store_true")
    view.add_argument("--running", action="store_true", help="compact view of running, needs-david and blocked items")
    lst.set_defaults(func=cmd_list)

    brief = sub.add_parser("brief", help="at most 25 lines of status, 200 characters per line")
    brief.add_argument("--repo")
    brief.set_defaults(func=cmd_brief)

    ask = sub.add_parser("ask", help="park a question for the user on an item (state needs-david)")
    ask.add_argument("id", type=int)
    ask.add_argument("--question", required=True)
    ask.add_argument("--capture", action="append", help="absolute path of a capture file or folder; repeatable")
    add_decision_args(ask)
    ask.add_argument("--taste-exempt", metavar="REASON",
                     help="skip the taste receipt for non-visual captures; the reason is stored on the item")
    ask.set_defaults(func=cmd_ask)

    taste_receipt.register(sub, locked, load, save)

    answer = sub.add_parser("answer", help="answer an open question; first answer wins, else exit 3")
    answer.add_argument("id", type=int)
    answer.add_argument("--text", required=True)
    answer.add_argument("--via", required=True, choices=VIA)
    answer.set_defaults(func=cmd_answer)

    answers = sub.add_parser("answers", help="list answers recorded at or after a time (an Orchestrator sweep)")
    answers.add_argument("--since", required=True, help="ISO time, for example 2026-12-11T06:40:00Z")
    answers.add_argument("--repo")
    answers.add_argument("--json", action="store_true")
    answers.set_defaults(func=cmd_answers)

    questions = sub.add_parser("questions", help="list open questions")
    questions.add_argument("--repo")
    questions.add_argument("--json", action="store_true")
    questions.set_defaults(func=cmd_questions)


def build_parser(batch_state=None):
    parser = argparse.ArgumentParser(prog="conductor-ledger")
    sub = parser.add_subparsers(dest="command", required=True)
    register_items(sub)
    hello = sub.add_parser("hello", help="record this repo's live conductor session")
    hello.add_argument("--repo", required=True)
    hello.add_argument("--session", required=True)
    hello.add_argument("--path", help="the conductor's repo folder; the launcher hook sends it, and a scope key needs one")
    hello.add_argument("--heartbeat", help="T3 scheduled task id that keeps this conductor awake")
    hello.add_argument("--rotate", action="store_true",
                       help="this conductor rotates to a successor thread instead of asking the user to clear")
    hello.add_argument("--david", dest="owner", action="store_true",
                       help="mark this registration a chain root: the user typed /lead in this top-level thread")
    hello.set_defaults(func=cmd_hello)

    handoff = sub.add_parser("handoff", help="move a scope from one t3 conductor to its successor")
    handoff.add_argument("--from", dest="from_", required=True, help="t3:<old thread id>")
    handoff.add_argument("--to", required=True, help="t3:<new thread id>")
    handoff.add_argument("--note", required=True, help="handoff text of 15 lines or fewer, or a path to it")
    handoff.add_argument("--scope", help="the key to move, required when --from holds more than one")
    handoff.set_defaults(func=cmd_handoff)

    who = sub.add_parser("who", help="list current conductor sessions")
    who.add_argument("--all", action="store_true", help="include registrations unseen for over 24 h")
    who.add_argument("--json", action="store_true")
    who.set_defaults(func=cmd_who)
    register_digest(sub, load)
    lead_rotation.register(sub, locked, load, save)
    coordinator_rotation.register(sub, locked, load, save)
    worker_routing.register(sub)
    worker_fleet.register(sub)
    fable_grant.register(sub, locked, load, save, now, find_item)
    register_receipts(sub, locked, load, save)
    register_delivery(sub, locked, load, save)
    register_remote_ledger(sub, locked, load, save)
    register_remote_worker(sub)
    register_launch(sub, locked, load, save, now)
    register_coordinator_reports(sub, locked, load, save, now, find_item)
    register_rekey(sub, locked, load, save, store_dir)
    ledger_commands.register(sub, locked, load, save, now, find_item)
    ticket.register(sub, locked, load, save, find_item)
    ledger_levels.register(sub, locked, load, save, now, find_item, CLOSED)
    ledger_brief.register(sub, cmd_brief, load, canon, is_open_question, CLOSED)
    greet.register(sub, load)
    aged_questions.register(sub, load)
    idle_check.register(sub, load)
    ledger_compact.register(sub, locked, load, save, ledger_path)
    batch.register(sub, lambda argv: main(argv, _batch_state=batch_state))
    sub.add_parser("store-path", help="print the resolved ledger store directory").set_defaults(func=lambda _: print(store_dir()))
    return parser


def _load_index():
    try:
        return ledger_compact.load_index(ledger_path())
    except FileNotFoundError:
        return {"conductors": {}}


def main(argv=None, *, _batch_state=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "window":
        print("conductor-ledger: the landing window retired. Refresh your landing instructions.", file=sys.stderr)
        return 2
    child_batch = {"renew": False, "notify": False}
    args = build_parser(child_batch).parse_args(argv)
    refused = write_guard.guard(write_guard.command_name(args), os.environ, date.today(), sys.stderr)
    if refused:
        return refused
    try:
        code = args.func(args) or 0
    except Fail as err:
        print(f"conductor-ledger: {err}", file=sys.stderr)
        code = err.code
    if code != 0:
        return code
    if args.command == "batch":
        want_renew = child_batch["renew"]
        want_notify = child_batch["notify"]
    else:
        skip_renew = (
            args.command in REMOTE_WORKER_COMMANDS
            or args.command in LEDGER_FREE_COMMANDS
            or (args.command == "rekey" and args.dry_run)
            or (args.command == "compact-ledger" and args.dry_run)
        )
        want_renew = not skip_renew
        want_notify = args.command in lead_rotation.CHECKPOINT_COMMANDS
    if _batch_state is not None:
        _batch_state["renew"] = _batch_state["renew"] or want_renew
        _batch_state["notify"] = _batch_state["notify"] or want_notify
        return code
    if want_renew:
        # A failed command adds no second stderr line (#1531). A dry-run preview is read-only.
        coordinator_seen.renew(locked, load, save, now, os.environ, fast_load=_load_index)
    if want_notify:
        lead_rotation.notify_if_due(locked, load, save, sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
