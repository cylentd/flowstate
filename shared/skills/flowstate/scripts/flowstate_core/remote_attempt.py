"""The assignment and receipt a worker on a linked host exchanges with the PC (#1734).

Nothing is shared between the hosts except these two JSON documents. Neither authenticates itself:
the PC Lead supplies the environment, thread and checkout it reads from trusted T3 metadata.
For launch IDs the Lead also supplies the delegator, which import checks against the assignment's ledger row.
"""
import json
import os
import re
import subprocess
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from .attempt_delivery import REPORT_MAX_LINES
from .conductor_registry import WORKER_PREFIX, Fail
from .constants import REMOTE_MAX_FILE_BYTES, REMOTE_MAX_REPORT_CHARS

VERSION = 1
LAUNCH_PREFIX = 'mcp:launch:'
ASSIGNMENT_FIELDS = ('version', 'attempt', 'scope', 'repo_roots', 'revision', 'environment', 'correlation', 'expires')
RECEIPT_FIELDS = (*ASSIGNMENT_FIELDS, 'thread', 'checkout', 'head', 'report')
OBJECT_ID = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')
MCP_THREAD = re.compile(r'mcp:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')  # lowercase, as T3 writes it
CORRELATION = re.compile(r'[0-9a-f]{32}')  # secrets.token_hex(16); also safe as a file name


def run_git(checkout, *args):
    return subprocess.run(['git', '-C', str(checkout), *args], capture_output=True, text=True,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def contains(checkout, base, head):
    """Exit 1 from --is-ancestor is the answer 'no', including for unrelated histories."""
    return run_git(checkout, 'merge-base', '--is-ancestor', base, head).returncode == 0


def git(checkout, *args):
    result = run_git(checkout, *args)
    if result.returncode:
        raise Fail('cannot identify the repository history; inspect the checkout and the starting revision', 2)
    return result.stdout.strip()


def repo_roots(checkout, revision):
    """The root commits behind a revision: the same in every full clone, whatever its path or remote."""
    return sorted(git(checkout, 'rev-list', '--max-parents=0', revision).split())


def same_checkout(seen, claimed):
    """Exact strings, plus the one respelling Git Bash applies to a POSIX argument on its way to Python.

    cygpath performs that same conversion, so only this claimed path can match. The remote host's path is
    never resolved here.
    """
    if seen == claimed:
        return True
    if not (os.environ.get('MSYSTEM') and claimed.startswith('/')):
        return False
    try:
        done = subprocess.run(['cygpath', '-m', '--', claimed], capture_output=True, text=True, encoding='utf-8',
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, UnicodeError):
        return False
    return done.returncode == 0 and seen == done.stdout.rstrip('\r\n')


def launched(thread):
    return thread.startswith(LAUNCH_PREFIX) and bool(thread[len(LAUNCH_PREFIX):])


def plain_mcp(thread):
    """A bare MCP thread ID, mcp:<uuid> (#1942); like a launch ID, import checks its delegator."""
    return bool(MCP_THREAD.fullmatch(thread))


def needs_delegator(thread):
    return launched(thread) or plain_mcp(thread)


def worker_thread_shape(thread):
    """A launch ID or plain MCP ID needs a separate delegation check on the PC."""
    return thread.startswith(WORKER_PREFIX) or launched(thread) or plain_mcp(thread)


def expired(stamp, current=None):
    """Due at the stamp itself; both hosts draw the line here."""
    return datetime.fromisoformat(stamp.replace('Z', '+00:00')) <= (current or datetime.now(timezone.utc))


def read_bytes(path, kind):
    try:
        with Path(path).open('rb') as stream:
            return stream.read(REMOTE_MAX_FILE_BYTES + 1)
    except OSError as err:
        raise Fail(f'cannot read {kind}: {err}', 2) from err


def parse_document(raw, kind, fields):
    try:
        if len(raw) > REMOTE_MAX_FILE_BYTES:
            raise ValueError('too large')
        data = json.loads(raw.decode('utf-8-sig'))
    except (ValueError, RecursionError) as err:
        raise Fail(f'cannot read {kind}: {err}', 2) from err
    # type() rather than ==, because true and 1.0 both equal 1.
    if (not isinstance(data, dict) or set(data) != set(fields)
            or type(data['version']) is not int or data['version'] != VERSION):
        raise Fail(f'unsupported {kind}: expected version {VERSION} with fields {", ".join(fields)}', 2)
    return data


def check_types(data, kind):
    roots = data['repo_roots']
    texts = [value for key, value in data.items() if key not in ('version', 'repo_roots')]
    valid = (all(isinstance(value, str) and value for value in texts)
             and isinstance(roots, list) and roots and all(isinstance(root, str) for root in roots)
             and OBJECT_ID.fullmatch(data['revision']) and CORRELATION.fullmatch(data['correlation']))
    if not valid:
        raise Fail(f'unsupported {kind}: a field has the wrong type or form', 2)
    return data


def read_assignment(path):
    raw = read_bytes(path, 'assignment')
    data = check_types(parse_document(raw, 'assignment', ASSIGNMENT_FIELDS), 'assignment')
    try:
        old = expired(data['expires'])
    except (TypeError, ValueError) as err:
        raise Fail('unsupported assignment: unreadable expiry', 2) from err
    if old:
        raise Fail('assignment expired; ask the Lead for a new attempt', 2)
    return data


def check_report(report):
    """Both hosts apply this, so a delivered report is always one the PC can store."""
    if not report.strip():
        raise Fail('report is empty', 2)
    if len(report) > REMOTE_MAX_REPORT_CHARS:
        raise Fail(f'report is over {REMOTE_MAX_REPORT_CHARS} characters', 2)
    if len(report.splitlines()) > REPORT_MAX_LINES:  # Counted as the worker clips: str.splitlines.
        raise Fail(f'report is over {REPORT_MAX_LINES} lines', 2)
    if any(unicodedata.category(char) in ('Cc', 'Cs') and char not in '\n\t' for char in report):
        raise Fail('report has a control or unpaired surrogate character', 2)


def parse_receipt(raw):
    data = check_types(parse_document(raw, 'receipt', RECEIPT_FIELDS), 'receipt')
    if not OBJECT_ID.fullmatch(data['head']):
        raise Fail('unsupported receipt: bad head revision', 2)
    check_report(data['report'])
    return data


def read_receipt(path):
    return parse_receipt(read_bytes(path, 'receipt'))


def wire_receipt(receipt):
    """The line a worker prints, checked with the PC's own reader before the delivery is spent.

    ASCII-escaped, so any terminal or completion message carries it intact. The check adds the byte
    order mark and CRLF a Windows save can add, which count against the file cap.
    """
    line = json.dumps(receipt)
    parse_receipt(f'\ufeff{line}\r\n'.encode('utf-8'))
    return line
