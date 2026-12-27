"""EA intake from linked projects. An action is a reminder, never a grant or a binding hold."""
import json

from .authority import EA, identify, require_role
from .challenges import flag, one_line
from .conductor_registry import Fail
from .constants import EXIT_INVALID_ITEM
from .coordinator_handoffs import HANDOFF_ID_CHARS, ID_CHARS
from .ledger_decision import absolute_https, check_brief
from .owner_relay import FULL_SHA

FIELDS = ("project", "owner", "build", "link", "next")
EVIDENCE = ("target", "delta", "excluded", "tester", "tested", "method", "tested_build", "bugs", "walkthrough")


def details(args):
    row = {key: one_line(key, getattr(args, key)) for key in FIELDS}
    if not absolute_https(row["link"]):
        raise Fail("--link must be an absolute HTTPS URL", EXIT_INVALID_ITEM)
    row.update(id=args.id, kind=args.kind, supersedes=args.supersedes)
    if args.kind == "release":
        if not FULL_SHA.fullmatch(row["build"]):
            raise Fail("--build must be the full candidate SHA", EXIT_INVALID_ITEM)
        evidence = {key: one_line(key, getattr(args, key) or "") for key in EVIDENCE}
        if not absolute_https(evidence["walkthrough"]):
            raise Fail("--walkthrough must be an absolute HTTPS URL", EXIT_INVALID_ITEM)
        row["evidence"] = evidence
    elif any(getattr(args, key) is not None for key in EVIDENCE):
        raise Fail("release evidence requires --kind release", EXIT_INVALID_ITEM)
    if args.brief is not None:
        if args.kind != "playtest":
            raise Fail("--brief requires --kind playtest", EXIT_INVALID_ITEM)
        try:
            row["brief"] = json.loads(args.brief)
        except ValueError:
            raise Fail("--brief must be JSON", EXIT_INVALID_ITEM)
        check_brief(row["brief"], "--brief")
        if row["brief"]["build"] != row["build"]:
            raise Fail("--brief build must match --build", EXIT_INVALID_ITEM)
    return row


def close(data, key, status, caller, stamp, **outcome):
    row = (data.get("ea_actions") or {}).get(key)
    if not row:
        raise Fail(f"unknown project action {key}", EXIT_INVALID_ITEM)
    if row["status"] != "pending":
        if row["status"] == status and row["outcome"] == outcome:
            return row, False
        raise Fail(f"project action {key} already closed", EXIT_INVALID_ITEM)
    row.update(status=status, closed=stamp, closed_by=caller.token, outcome=outcome)
    data["ea_events"][key].setdefault("ack", {"at": stamp, "by": caller.token})
    return row, True


def record(data, args, caller, stamp):
    if not ID_CHARS.fullmatch(args.id) or len(args.id) > HANDOFF_ID_CHARS:
        raise Fail("use a stable project action ID without spaces", EXIT_INVALID_ITEM)
    fields = details(args)
    actions = data.setdefault("ea_actions", {})
    events = data.setdefault("ea_events", {})
    old = actions.get(args.id)
    if args.kind == "playtest" and "brief" not in fields:
        # An exact retry of a pre-brief record is a read, never a new playtest.
        if not old or "brief" in old:
            raise Fail("--kind playtest requires --brief JSON", EXIT_INVALID_ITEM)
    if old:
        if all(old.get(key) == value for key, value in fields.items()):
            return old, False
        raise Fail(f"{args.id} already recorded with different details", EXIT_INVALID_ITEM)
    if args.id in events:
        raise Fail(f"{args.id} already names a notification", EXIT_INVALID_ITEM)
    if args.supersedes is not None:
        previous = actions.get(args.supersedes)
        if not previous or previous["project"] != fields["project"]:
            raise Fail("--supersedes must name an action in the same project", EXIT_INVALID_ITEM)
        close(data, args.supersedes, "superseded", caller, stamp, replacement=args.id)
    actions[args.id] = dict(fields, status="pending", created=stamp, by=caller.token)
    events[args.id] = dict(id=args.id, project=fields["project"], kind="project-action",
                           text=fields["next"], by=caller.token, created=stamp, status="recorded")
    return actions[args.id], True


def register(sub, locked, load, save, now):
    def run(args):
        with locked():
            data = load()
            caller = identify(data)
            require_role(caller, (EA,), "manage Executive Assistant project actions")
            if args.operation == "add":
                row, changed = record(data, args, caller, now())
            else:
                row, changed = close(data, args.id, "resolved", caller, now(), reason=one_line("reason", args.reason))
            if changed:
                save(data)
        print(json.dumps(row, ensure_ascii=False))

    command = sub.add_parser("ea-action", help="track a standalone project decision without enrolling it")
    operations = command.add_subparsers(dest="operation", required=True)
    add = operations.add_parser("add", help="record a decision or replace an open action")
    add.add_argument("id")
    add.add_argument("--kind", required=True, choices=("decision", "release", "playtest", "hold"))
    for field in FIELDS:
        add.add_argument(flag(field), required=True)
    for field in EVIDENCE:
        add.add_argument(flag(field), help="required for release")
    add.add_argument("--brief", help="playtest JSON with matching build, environment, baseline, changes, "
                                      "excluded, issues, device, tested and 1-3 checks (action, expect)")
    add.add_argument("--supersedes")
    resolve = operations.add_parser("resolve", help="close a reminder without granting approval")
    resolve.add_argument("id")
    resolve.add_argument("--reason", required=True)
    command.set_defaults(func=run)
