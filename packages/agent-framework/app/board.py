"""CLI: `validate` and `show` read a project's board files; every other command changes them.

The write commands are project-management/rules/operations.md."""
import argparse
import pathlib
import sys

from adapters.board_files import read_board
from adapters.board_writer import apply_operation, initialize_project
from contracts.board import COLUMNS, BoardConflict, BoardError, BoardRefused, PRIORITIES, PROFILES, TYPES
from core.board import check_board
from core.board_ops import (DEFAULT_PRIORITY, accept_milestone, capture, claim, close_sprint, move, release,
                            revision_of, sprint_plan, triage)

EXIT_OK = 0
EXIT_RULES_FAILED = 1
EXIT_BAD_INPUT = 2
EXIT_CONFLICT = 3
DRY_RUN_PREFIX = "dry run: "


def _write_command(commands, name):
    parser = commands.add_parser(name)
    parser.add_argument("--project", required=True, type=pathlib.Path)
    parser.add_argument("--id", required=True, help="the item, sprint or milestone")
    parser.add_argument("--expect", required=True, help="the revision `show` printed")
    parser.add_argument("--actor", required=True)
    parser.add_argument("--dry-run", action="store_true")
    return parser


def build_parser():
    parser = argparse.ArgumentParser(prog="python -m app.board")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate").add_argument(
        "--project", required=True, type=pathlib.Path, help="directory that holds TODO.md and PROJECT.md")
    show = commands.add_parser("show")
    show.add_argument("--project", required=True, type=pathlib.Path)
    show.add_argument("--id", required=True)
    _write_command(commands, "claim")
    _write_command(commands, "release").add_argument("--takeover", action="store_true")
    moved = _write_command(commands, "move")
    moved.add_argument("--to", required=True, choices=COLUMNS)
    moved.add_argument("--reason", default="")
    triaged = _write_command(commands, "triage")
    triaged.add_argument("--priority", required=True, choices=PRIORITIES)
    triaged.add_argument("--owner", default="")
    triaged.add_argument("--duplicate-of", default="")
    closing = _write_command(commands, "sprint-close")
    closing.add_argument("--date", required=True)
    closing.add_argument("--unfinished", action="append", default=[], metavar="ID=DECISION")
    _write_command(commands, "milestone-accept").add_argument("--date", required=True)
    _add_commands(commands)
    return parser


def _new_row_command(commands, name):
    """A command that adds a row, so it has no target to read a revision for."""
    parser = commands.add_parser(name)
    parser.add_argument("--project", required=True, type=pathlib.Path)
    parser.add_argument("--actor", required=True)
    parser.add_argument("--dry-run", action="store_true")
    return parser


def _add_commands(commands):
    captured = _new_row_command(commands, "capture")
    captured.add_argument("--title", required=True)
    captured.add_argument("--type", dest="kind", choices=TYPES, default="task")
    captured.add_argument("--priority", choices=PRIORITIES, default=DEFAULT_PRIORITY)
    captured.add_argument("--prefix", default="", help="the ID prefix, needed only on a board with no items")
    planned = _new_row_command(commands, "sprint-plan")
    planned.add_argument("--goal", required=True)
    planned.add_argument("--window", default="")
    planned.add_argument("--capacity", default="")
    planned.add_argument("--wip-limit", default="")
    planned.add_argument("--item", dest="items", action="append", default=[], metavar="ID")
    _new_row_command(commands, "initialize").add_argument("--profile", required=True, choices=PROFILES)


def progress_line(row):
    state = "accepted" if row.accepted else "not accepted"
    return f"{row.id}: {row.done} done, {row.cancelled} cancelled, {row.live} live, {state}"


def _validate(args):
    report = check_board(read_board(args.project))
    for note in report.notes:
        print(f"note: {note}")
    for error in report.errors:
        print(error, file=sys.stderr)
    if report.errors:
        return EXIT_RULES_FAILED
    for row in report.progress:
        print(progress_line(row))
    return EXIT_OK


def _show(args):
    print(f"{args.id} revision {revision_of(read_board(args.project), args.id)}")
    return EXIT_OK


def _operation(args):
    """The core call for a write command, waiting for the board the writer reads under its lock."""
    who = (args.actor, getattr(args, "expect", None))  # capture and sprint-plan read no revision
    return {
        "claim": lambda board: claim(board, args.id, *who),
        "release": lambda board: release(board, args.id, *who, args.takeover),
        "move": lambda board: move(board, args.id, args.to, *who, args.reason),
        "triage": lambda board: triage(board, args.id, args.priority, *who, args.owner, args.duplicate_of),
        "sprint-close": lambda board: close_sprint(board, args.id, args.date, *who, args.unfinished),
        "milestone-accept": lambda board: accept_milestone(board, args.id, args.date, *who),
        "capture": lambda board: capture(board, args.title, args.actor, args.kind, args.priority, args.prefix),
        "sprint-plan": lambda board: sprint_plan(board, args.goal, args.actor, args.window, args.capacity,
                                                 args.wip_limit, args.items),
    }[args.command]


def _write(args):
    if args.command == "initialize":
        receipt = initialize_project(args.project, args.profile, args.actor, dry_run=args.dry_run)
    else:
        receipt = apply_operation(args.project, _operation(args), dry_run=args.dry_run)
    prefix = DRY_RUN_PREFIX if args.dry_run else ""
    print(f"{prefix}{receipt.line()}")
    return EXIT_OK


def main(argv=None):
    args = build_parser().parse_args(argv)
    run = {"validate": _validate, "show": _show}.get(args.command, _write)
    try:
        return run(args)
    except BoardConflict as exc:
        code = EXIT_CONFLICT
        message = str(exc)
    except BoardRefused as exc:
        code = EXIT_RULES_FAILED
        message = str(exc)
    except BoardError as exc:
        code = EXIT_BAD_INPUT
        message = f"error: {exc}"
    print(message, file=sys.stderr)
    return code


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):  # a piped cp1252 console must not crash on a title
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main())
