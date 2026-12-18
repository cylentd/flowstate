#!/usr/bin/env python3
"""Run a command under a hard wall-time cap that ends its whole process family.

A timed-out command first gets a polite signal and grace_s so mutate.py can
restore its file. Descendants still running when the command ends are stopped.
"""
import collections
import subprocess
import tempfile
import time

from process_tree import spawn_owned, stop_tree

GRACE_S = 10.0  # how long a timed-out command gets to clean up: mutate.py restores one file in far less
TIMEOUT_CODE = 124  # the exit status GNU timeout uses
MISSING_CODE = 127  # the shell's "command not found"

Result = collections.namedtuple("Result", "code timed_out missing seconds output")


def run_bounded(argv, timeout_s, cwd=None, env=None, grace_s=GRACE_S):
    """Run argv for at most timeout_s; a Result. `missing` means the command could not start at all."""
    start = time.monotonic()
    with tempfile.TemporaryFile() as out:
        try:
            child = spawn_owned(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT)
        except OSError as exc:
            return Result(MISSING_CODE, False, True, time.monotonic() - start, str(exc))
        timed_out = False
        try:
            code = child.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            code = TIMEOUT_CODE
        finally:
            stop_tree(child, grace_s if timed_out else 0)
        out.seek(0)
        text = out.read().decode("utf-8", "replace")
    return Result(code, timed_out, False, time.monotonic() - start, text)
