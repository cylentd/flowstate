"""Optional hierarchy, prerequisites, and Works evidence for ledger items."""
import sys
from collections import defaultdict

from .conductor_registry import Fail
from .constants import EXIT_INVALID_ITEM
from . import play_gate
from .ledger_decision import add_rank_args, given
from .resume_state import RESUME_FIELDS, add_resume_args, edit_checkpoint

GOAL, EPIC, STORY, TASK = KINDS = ("goal", "epic", "story", "task")
REFERENCE_FIELDS = ("design_ref", "acceptance_ref", "receipt_ref")
LEVEL_FIELDS = ("kind", "parent", *REFERENCE_FIELDS)
SET_FIELDS = ("state", "note", "owner", "branch", "pair", "priority", "goal")
SETTABLE_FIELDS = (*SET_FIELDS, "kind", "parent", "after", *REFERENCE_FIELDS, *RESUME_FIELDS)
TREE_INDENT = "  "
CLOSED_ROOT_HINT = " (closed; --all shows closed items)"


def item_kind(item):
    return item.get("kind", TASK)


def option_for(field):
    return "--" + field.replace("_", "-")


def changes(args, data, item):
    edits = given(args, *LEVEL_FIELDS)
    if args.gate == play_gate.PLAY:
        edits["gate"] = args.gate
    after = args.after or []
    if after:
        edits["depends_on"] = list(dict.fromkeys([*item.get("depends_on", ()), *after]))
    links = [*after]
    if "parent" in edits:
        links.append(edits["parent"])
    if links:
        by_id = {row["id"]: row for row in data["items"]}
        for target in links:
            if target == item["id"] or reaches(by_id, target, item["id"]):
                raise Fail(f"link #{target} would create a cycle for item #{item['id']}", EXIT_INVALID_ITEM)
            if target not in by_id:
                raise Fail(f"no item with id {target}", EXIT_INVALID_ITEM)
    return edits


def reaches(by_id, source, destination):
    """Follow parent and prerequisite edges, tolerating dangling legacy pairs."""
    pending = [source]
    seen = set()
    while pending:
        current = pending.pop()
        if current == destination:
            return True
        if current in seen or current not in by_id:
            continue
        seen.add(current)
        row = by_id[current]
        pending.extend(row.get("depends_on", ()))
        pending.extend((row.get("parent"), row.get("pair")))
    return False


def children_by_parent(items):
    children = defaultdict(list)
    for item in items:
        if "parent" in item:
            children[item["parent"]].append(item)
    return children


def tree_line(item):
    parts = [f"#{item['id']} {item_kind(item)} [{item['state']}] {item['title']}"]
    if item.get("depends_on"):
        parts.append("after " + ", ".join(f"#{dep}" for dep in item["depends_on"]))
    if item.get("pair"):
        parts.append(f"pair #{item['pair']}")
    parts.extend(f"{field.removesuffix('_ref')} {item[field]}" for field in REFERENCE_FIELDS if item.get(field))
    label = play_gate.gate_label(item)
    if label:
        parts.append(label)
    if item.get("verification"):
        evidence = item["verification"]
        parts.append("Works " + " ".join(evidence[key] for key in ("status", "env", "rev") if key in evidence))
    return " | ".join(parts)


def show_tree(root, items, show_closed, closed):
    children = children_by_parent(items)
    pending = [(root, "")]
    while pending:
        item, indent = pending.pop()
        hidden = not show_closed and item["state"] in closed
        if not hidden or item is root:
            print(indent + tree_line(item) + (CLOSED_ROOT_HINT if hidden else ""))
            indent += TREE_INDENT
        pending.extend((child, indent) for child in reversed(children[item["id"]]))


def verify_item(data, item, args, stamp, closed):
    if item_kind(item) != EPIC:
        raise Fail(f"item #{item['id']} is not an epic", EXIT_INVALID_ITEM)
    stories = [
        row for row in data["items"]
        if row.get("parent") == item["id"] and item_kind(row) == STORY and row["state"] != "dropped"
    ]
    if not stories:
        raise Fail(f"epic #{item['id']} has no stories: nothing to verify", EXIT_INVALID_ITEM)
    open_stories = [f"#{row['id']}" for row in stories if row["state"] != "landed"]
    if open_stories:
        raise Fail("required stories still open: " + ", ".join(open_stories), EXIT_INVALID_ITEM)
    if not args.receipt.strip():
        raise Fail("verification receipt is empty", EXIT_INVALID_ITEM)
    item["verification"] = {"status": "fail" if args.fail else "pass", **given(args, "env", "rev")}
    item["receipt_ref"] = args.receipt
    item["updated"] = stamp
    if not args.fail:
        item["state"] = "landed"
    elif item["state"] in closed:
        item["state"] = "queued"


def add_level_args(parser):
    play_gate.add_gate_arg(parser)
    parser.add_argument("--kind", choices=KINDS)
    parser.add_argument("--parent", type=int, metavar="ID")
    parser.add_argument("--after", type=int, metavar="ID", action="append", help="add a prerequisite; repeatable")
    for field in REFERENCE_FIELDS:
        parser.add_argument(option_for(field), metavar="REF")


def register_set(parser, locked, load, save, now, find_item, check_state):
    parser.add_argument("id", type=int)
    for field in ("state", "note", "owner", "branch"):
        parser.add_argument(option_for(field))
    parser.add_argument("--pair", type=int)
    add_rank_args(parser)
    add_level_args(parser)
    add_resume_args(parser)

    def set_item(args):
        if args.state is not None:
            check_state(args.state)
        if not given(args, *SETTABLE_FIELDS) and args.gate is None:
            *flags, last = map(option_for, SETTABLE_FIELDS)
            raise Fail(f"nothing to set: give {', '.join(flags)} or {last}", EXIT_INVALID_ITEM)
        warn_missing_ask = False
        with locked():
            data = load()
            item = find_item(data, args.id)
            edits = changes(args, data, item)
            play_gate.check_start(data, item, edits, args.state)
            edit_checkpoint(item, args)
            item.update(given(args, *SET_FIELDS), **edits)
            play_gate.apply_gate(item, args.gate)
            item["updated"] = now()
            if args.note is not None or args.state not in (None, "queued"):
                item["acted_at"] = item["updated"]  # #1505: only a note or a state change acts on an answer
            warn_missing_ask = (
                args.state == "needs-david"
                and (not str(item.get("question") or "").strip() or bool(item.get("answer")))
            )
            save(data)
        if warn_missing_ask:
            print(
                f"warning: item #{args.id} moved to needs-david without an open ask record; "
                f"run `flowstate.py ask {args.id} --question \"...\"` with captures, play link, and options "
                "so it appears on the Flowstate page",
                file=sys.stderr,
            )

    parser.set_defaults(func=set_item)


def register(sub, locked, load, save, now, find_item, closed):
    add_level_args(sub.choices["add"])

    def tree(args):
        data = load()
        show_tree(find_item(data, args.id), data["items"], args.all, closed)

    def verify(args):
        with locked():
            data = load()
            verify_item(data, find_item(data, args.id), args, now(), closed)
            save(data)

    tree_parser = sub.add_parser("tree", help="show a ledger item and its descendants")
    tree_parser.add_argument("id", type=int)
    tree_parser.add_argument("--all", action="store_true", help="include closed items")
    tree_parser.set_defaults(func=tree)
    verify_parser = sub.add_parser("verify", help="record the Works check for an epic")
    verify_parser.add_argument("id", type=int)
    verify_parser.add_argument("--receipt", required=True, metavar="REF")
    verify_parser.add_argument("--env", metavar="E")
    verify_parser.add_argument("--rev", metavar="R")
    verify_parser.add_argument("--fail", action="store_true", help="record a failed check and leave the epic open")
    verify_parser.set_defaults(func=verify)
