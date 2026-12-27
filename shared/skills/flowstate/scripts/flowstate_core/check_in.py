"""The worker's check-in: the command to run, and what a refusal says to change."""
from __future__ import annotations

import re
import shlex
from pathlib import Path, PureWindowsPath
from typing import Any

from .conductor_registry import Fail

SCRIPT = Path(__file__).resolve().parents[1] / "flowstate.py"
# Text that Bash and PowerShell both pass through unquoted, and argparse never reads as a flag.
PLAIN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*")
PLAIN_PATH = re.compile(r"([A-Za-z]:)?[A-Za-z0-9_./-]+")
NEEDS_ASSIGNED = (
    "isolated worker requires assigned checkout\n"
    "add --assigned-checkout with the worktree path the host assigned"
)
BASE_AS_WORKTREE = (
    "isolated worker checkout mismatch\n"
    "the assigned checkout is the one this attempt started from; close the attempt, then "
    "restart without --isolated to work in this checkout, or assign a separate worktree"
)


def command(attempt: str, row: dict[str, Any]) -> str | None:
    """The attempt-check line a local worker runs in its checkout, or None when a value would need quoting.

    The host assigns an isolated worktree after attempt-start, so that path is left to fill in."""
    script, scope = SCRIPT.as_posix(), row["expected"]["scope"]
    if not (PLAIN_PATH.fullmatch(script) and PLAIN.fullmatch(attempt) and PLAIN.fullmatch(scope)):
        return None
    assigned = " --assigned-checkout 'WORKTREE_PATH'" if row["isolated"] else ""
    return f"python {script} attempt-check {attempt} --checkout .{assigned} --scope {scope}"


def require_assignment(request, assignment):
    from . import remote_attempt
    lines = [line.removeprefix('Assignment: ') for line in request['task'].splitlines()
             if line.startswith('Assignment: ')]
    if len(lines) != 1:
        raise Fail('expected one Assignment: line with the remote assignment JSON', 2)
    sent = remote_attempt.parse_document(lines[0].encode(), 'assignment', remote_attempt.ASSIGNMENT_FIELDS)
    if sent != assignment or sent['environment'] != request.get('target', {}).get('environmentId'):
        raise Fail('remote assignment differs from the receipt or target host', 2)


def remote_path(value):
    return re.fullmatch(r'(?:[A-Za-z]:)?/[A-Za-z0-9_./-]+', value) is not None


CHECK_LINE = re.compile(r'^\s*python3?\s+.+?flowstate\.py[\x22\x27]?\s+attempt-(?:remote-)?check\b', re.I)


def check_lines(task):
    return [line for line in task.splitlines() if CHECK_LINE.match(line)]


def same_path(value, expected):
    if PureWindowsPath(str(expected)).drive:
        return PureWindowsPath(value) == PureWindowsPath(str(expected))
    return Path(value).is_absolute() and Path(value).resolve() == Path(expected).resolve()


def local_script(script, expected):
    if same_path(script, SCRIPT):
        return True
    candidate = Path(script)
    if not candidate.is_absolute() or not candidate.is_file():
        return False
    if SCRIPT.is_file() and candidate.samefile(SCRIPT):
        return True
    relative = 'shared/skills/flowstate/scripts/flowstate.py'
    tree = expected.get('tree')
    return bool(tree and same_path(script, f'{tree}/{relative}'))


def matches_command(line, attempt, row):
    try:
        lexer = shlex.shlex(line, posix=True)
        lexer.whitespace_split = True
        lexer.escape = lexer.commenters = ''
        python, script, action, *flags = lexer
    except ValueError:
        return False
    if python not in ('python', 'python3'):
        return False
    if row.get('remote'):
        if not remote_path(script) or not script.endswith('/flowstate.py') or action != 'attempt-remote-check':
            return False
    else:
        if not local_script(script, row['expected']) or action != 'attempt-check' or flags[:1] != [attempt]:
            return False
        flags = flags[1:]
    expected = {'--scope': row['expected']['scope'], '--checkout': '.'}
    if row['isolated']:
        expected['--assigned-checkout'] = 'WORKTREE_PATH'
    actual = dict(zip(flags[::2], flags[1::2]))
    checkout = actual.get('--checkout', '')
    if not row['isolated'] and checkout and same_path(checkout, row['expected']['tree']):
        expected['--checkout'] = checkout
    if row.get('remote'):
        for key in ('--assignment', '--store'):
            path = actual.get(key, '')
            if not remote_path(path):
                return False
            expected[key] = path
    return len(flags) == 2 * len(expected) and actual == expected


def require_task(request, attempt, row):
    if row.get('remote'):
        require_assignment(request, row['remote']['assignment'])
    lines = check_lines(request['task'])
    if len(lines) != 1 or not matches_command(lines[0], attempt, row):
        raise Fail('worker check-in missing or incorrect; put the check command on its own line', 2)


def worker_tree(tree, *, require_cwd=True):
    """Check the delegated process itself, even if --checkout points elsewhere."""
    from . import git_metadata, remote_attempt
    if require_cwd:
        git_metadata.bound_tree('.', tree)
    if remote_attempt.git(tree, 'rev-parse', '--symbolic-full-name', 'HEAD') in ('refs/heads/main', 'refs/heads/master'):
        raise Fail('isolated worker checkout is on main or master; stop before work', 2)


def differing(expected: dict[str, str], observed: dict[str, str]) -> list[str]:
    return [f"{field}: assigned {value}, got {observed[field]}"
            for field, value in expected.items() if observed[field] != value]


def mismatch(expected: dict[str, str], observed: dict[str, str]) -> str:
    """The refusal, with one line for each field that differs."""
    return "\n".join(["worker checkout mismatch; stop before work", *differing(expected, observed)])


def with_scope(refusal: Fail, assigned: str, got: str) -> Fail:
    """A refused checkout stops before Git runs, so add the one other field already known."""
    return Fail("\n".join([str(refusal), *differing({"scope": assigned}, {"scope": got})]), refusal.code)
