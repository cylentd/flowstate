"""What a batch land prints when it ejects a branch (#876, split out of batch.py by #878): the reason, and for a
failed branch check the command, its exit code and the tail of its output.
`eject_report.report(name, reason, failing, check, log)`"""
import sys

from testsched.gitproc import say

EJECT_TAIL_LINES = 40     # #876: a failed branch check prints this many lines of its output when it ejects
EJECT_LINE_CHARS = 400    # #876: one minified line must not flood the terminal; the log holds it whole


def cap_line(line):
    """`line`, cut to EJECT_LINE_CHARS with a marker saying how much was dropped."""
    if len(line) <= EJECT_LINE_CHARS:
        return line
    return f"{line[:EJECT_LINE_CHARS]} ...[truncated {len(line) - EJECT_LINE_CHARS} chars]"


def printable(text):
    """`text` with what stdout's encoding cannot hold replaced by `?`, so printing never raises (an agent's
    piped stdout is cp1252, and `run` puts U+FFFD in output it could not decode)."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    return text.encode(encoding, errors="replace").decode(encoding, errors="replace")


def report(name, reason, failing, check, log):
    """Print the eject lines. `check` is the CheckFailure of a failed branch check, or None."""
    say(printable(f"ejected {name}: {reason}" + (f" ({', '.join(failing)})" if failing else "")))
    if check:
        say(printable(f"  check: $ {check.command}"))
        say(printable(f"  exit code {check.code}; log: {log}"))
        for line in check.output.splitlines()[-EJECT_TAIL_LINES:]:
            say(f"  | {printable(cap_line(line))}")
