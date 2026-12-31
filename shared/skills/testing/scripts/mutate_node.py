"""Carry a `node --test` file list that is too long for Windows CreateProcess (WinError 206).

Only the plain shape `node [--import X]... --test {tests}` is rewritten: the same preloads launch
mutate_node_runner.mjs, which reads the full list from stdin and gives it to `node:test` run().
Anything else, any other system and any command that fits keep their normal argv.
run() takes file names literally, so a glob in an overlong list is refused. The runner answers only with its own
exit codes: any other one means it did not finish the tests.
"""
import contextlib
import json
import os
import pathlib
import re
import shlex
import subprocess
import tempfile

COMMAND_LINE_LIMIT = 32767  # CreateProcessW lpCommandLine: UTF-16 units, the closing NUL included
# mutate_node_runner.mjs exit codes, none of which Node uses itself
PASSED_EXIT = 80  # every test ran and none failed
FAILED_EXIT = 81  # every test ran and at least one failed
TRANSPORT_EXIT = 86  # it could not read its list
TAIL_CHARS = 2000  # about 20 output lines, the baseline tail mutate_select keeps; chosen for a readable error
GLOB = re.compile(r"[*?\[\]{}]|[@+!]\(")  # what `node --test` expands and run() does not
RUNNER = str(pathlib.Path(__file__).resolve().with_name("mutate_node_runner.mjs"))


class TransportError(RuntimeError):
    """The long list was not run to the end, so the mutant was neither killed nor survived."""


def _preloads(tokens):
    """The `--import` tokens of `node [--import X]... --test {tests}`; None for any other command."""
    if tokens[:1] != ["node"] or tokens[-2:] != ["--test", "{tests}"]:
        return None
    options = tokens[1:-2]
    paired = len(options) % 2 == 0 and all(flag == "--import" for flag in options[::2])
    return options if paired else None


def long_form(template, files, system=os.name):
    """(argv, stdin bytes) that run exactly `files`, or None when the normal command serves."""
    preloads = _preloads(shlex.split(template))
    if system != "nt" or preloads is None:
        return None
    normal = subprocess.list2cmdline(["node", *preloads, "--test", *files])
    if len(normal.encode("utf-16-le")) // 2 < COMMAND_LINE_LIMIT:
        return None
    globs = [name for name in files if GLOB.search(name)]
    if globs:
        raise TransportError(f"an overlong node --test list cannot hold a glob: {globs[0][-120:]}")
    return ["node", *preloads, RUNNER], json.dumps(list(files)).encode("utf-8")


@contextlib.contextmanager
def stdin_file(feed):
    """A rewound private file holding `feed`, to pass as stdin=; None (inherit stdin) when there is no feed.

    Not input=: on Windows that pipe write blocks until the child reads it, before the timeout starts."""
    if feed is None:
        yield None
        return
    with tempfile.TemporaryFile() as handle:
        handle.write(feed)
        handle.seek(0)
        yield handle


def exit_code(code, output=None):
    """The `node --test` exit status (0 or 1) behind the runner's; TransportError for any other."""
    if code == PASSED_EXIT:
        return 0
    if code == FAILED_EXIT:
        return 1
    why = "could not read its test file list" if code == TRANSPORT_EXIT else "did not finish the tests"
    tail = (output or b"").decode("utf-8", "replace").strip()[-TAIL_CHARS:]
    raise TransportError(f"the Node runner {why} (exit {code}) {tail}".rstrip())
