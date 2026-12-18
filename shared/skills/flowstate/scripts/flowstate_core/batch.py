"""`batch`: run several ledger subcommands in one process call.

A Lead's back-to-back ledger writes each cost a full model turn; one `batch` call is one turn.
Every line goes through the CLI's own main(), so the write guard and each command's validation apply.
"""
import shlex
import sys

EXIT_USAGE = 2  # Same code as an invalid item or a bad flag.


def run_line(line, run_main):
    """Exit code of one subcommand line; a bad line or argparse exit becomes a failure, not a crash."""
    try:
        argv = shlex.split(line, posix=True)
    except ValueError as err:
        print(f"conductor-ledger: batch line not parseable: {err}", file=sys.stderr)
        return EXIT_USAGE
    if not argv:
        print("conductor-ledger: batch line is empty", file=sys.stderr)
        return EXIT_USAGE
    if argv[0] == "batch":
        print("conductor-ledger: nested batch refused", file=sys.stderr)
        return EXIT_USAGE
    try:
        return run_main(argv) or 0
    except SystemExit as err:
        return err.code if isinstance(err.code, int) else EXIT_USAGE


def cmd_batch(args, run_main):
    if not args.lines:
        print("conductor-ledger: empty batch, pass one subcommand line per argument", file=sys.stderr)
        return EXIT_USAGE
    for index, line in enumerate(args.lines):
        print(f"== {line}")
        sys.stdout.flush()
        code = run_line(line, run_main)
        if code:
            skipped = len(args.lines) - index - 1
            print(f"conductor-ledger: batch stopped at line {index + 1} ({line}), exit {code}; "
                  f"{skipped} skipped", file=sys.stderr)
            return code
    return 0


def register(sub, run_main):
    batch = sub.add_parser("batch", help="run several subcommand lines in order, stopping at the first failure")
    batch.add_argument("lines", nargs="*", metavar="LINE",
                       help='one subcommand line each, e.g. "set 12 --state running"')
    batch.set_defaults(func=lambda args: cmd_batch(args, run_main))
