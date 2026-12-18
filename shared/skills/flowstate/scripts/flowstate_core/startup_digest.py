"""Read one ledger snapshot for Lead startup."""
import os
import re
from pathlib import Path, PurePosixPath, PureWindowsPath

from .aliases import canon
from .conductor_registry import (
    Fail, chain_root, coordinator_for, lead_for, lead_number, one_thread_token, session_tokens,
    stale_coordinator_lines)
from .ledger_brief import clip, flatten, one_line, open_questions
from .store import store_dir
from .worker_routing import active_mode

DIGEST_TOKEN_CAP = 1500  # #1171 startup budget, including the overflow pointer.
EXIT_MISMATCH = 2  # Same exit code as a failed chain: either one stops a Lead's startup.
CHARS_PER_TOKEN = 4  # Approximation for the CLI's plain-text output.
MAX_HEADER_FIELD = 512  # Keep malformed registrations from taking the running rows' budget.
MAX_DIAGNOSTIC_FIELD = 256  # Leave room for three fields and the existing header within the cap.
MAX_HANDOFF_CHARS = 16_384  # Read at most this prefix of the handoff's short running-item list.
NO_LIVE_REGISTRATION = 'No live registration exists for {key}.'
REGISTRATION_MISMATCH = '{session} is not the live registration for {key}. The live session is {live}.'
RULES = ('adapters/t3.md', 'adapters/t3-successor.md', 'adapters/t3-wake.md',
         'reference/startup-reads.md')
FLOWSTATE = Path(__file__).resolve().parent.parent.parent
PATH_FIELDS = ('checkout', 'brief', 'report')
PATH_VALUE = r"""(?:\x60[^\x60\r\n]+\x60|"[^"\r\n]+"|[\w~./\\:-]+)"""
NAMED_PATH = re.compile(
    rf'\b(?P<field>{"|".join(PATH_FIELDS)})(?:[ \t]+(?:path|under review))?[ \t=:-]+(?P<path>{PATH_VALUE})',
    re.IGNORECASE,
)
WORKTREE_PATH = re.compile(r'(?:[A-Za-z]:[/\\]|/)[\w./\\-]*[/\\]worktrees[/\\][\w.-]+')
HANDOFF_ITEM = re.compile(r'^\s*(?:\d+\.\s+|[-*]\s+)?(?:running\s+)?#(?P<item>\d+)\b', re.IGNORECASE)


def estimated_tokens(chars):
    return (chars + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN


def header_value(value, limit=MAX_HEADER_FIELD):
    return clip(one_line(str(value or 'none')), limit)


def check_chain(data, session):
    token = None
    try:
        token = one_thread_token(session, '--session')
        root = chain_root(data, token)
    except Fail as err:
        return f'chain: failed: {header_value(err)}', err.code, token
    return f'chain: passed: {header_value(root)}', 0, token


def registration_diagnostic(key, token, live, entry):
    if not live:
        return NO_LIVE_REGISTRATION.format(key=header_value(key, MAX_DIAGNOSTIC_FIELD))
    if token is not None and token not in session_tokens(entry):
        return REGISTRATION_MISMATCH.format(
            session=header_value(token, MAX_DIAGNOSTIC_FIELD),
            key=header_value(key, MAX_DIAGNOSTIC_FIELD),
            live=header_value(live, MAX_DIAGNOSTIC_FIELD),
        )
    return None


def absolute_path(ref, base):
    if PurePosixPath(ref).is_absolute() or PureWindowsPath(ref).is_absolute():
        return ref
    if ref.startswith(('~/', '~\\')):
        return str(Path(ref).expanduser())
    return str(base / ref)


def handoff_note(entry, store):
    note = (entry.get('handoff_note') or '').strip()
    if not note:
        return 'none', ''
    ref = note.strip('\x60"')
    if not Path(ref).is_absolute() and not re.fullmatch(PATH_VALUE, note):
        return 'inline', note[:MAX_HANDOFF_CHARS]
    if len(ref) > MAX_HEADER_FIELD or not any(sep in ref for sep in ('/', '\\', '.')):
        return 'inline', note[:MAX_HANDOFF_CHARS]
    try:
        path = Path(absolute_path(ref, store))
        if path.is_file():
            with path.open(encoding='utf-8-sig', errors='replace') as source:
                return str(path), source.read(MAX_HANDOFF_CHARS)
        return str(path), ''
    except (OSError, ValueError, RuntimeError):
        return ref, ''


def note_paths(note):
    paths = {}
    for match in NAMED_PATH.finditer(note):
        raw = match['path']
        value = raw[1:-1] if raw.startswith(('\x60', '"')) else raw.rstrip('.')
        if '/' in value or '\\' in value or value.endswith(('.md', '.txt')):
            paths.setdefault(match['field'].lower(), value)
    worktree = WORKTREE_PATH.search(note)
    if worktree:
        paths.setdefault('checkout', worktree[0].rstrip('.'))
    return paths


def handoff_paths(note):
    paths = {}
    for line in note.splitlines():
        match = HANDOFF_ITEM.match(line)
        if match:
            paths.setdefault(match['item'], note_paths(line))
    return paths


def attempt_paths(data, key):
    """Index open attempts by their linked item, including legacy numeric task IDs."""
    paths = {}
    for attempt, row in (data.get('attempts') or {}).items():
        if row.get('outcome') != 'open' or canon(data, row['expected']['scope']) != key:
            continue
        item = str(row.get('item', row.get('task', '')))
        fields = paths.setdefault(item, {})
        tree = (row.get('observed') or {}).get('tree')
        if tree:
            fields['checkout'] = tree
        if row.get('delivered'):
            fields['delivered'] = f'{attempt} (attempt-report {row["task"]})'
    return paths


def running_rows(data, key, handoff, store, repo_path):
    inherited = handoff_paths(handoff)
    attempts = attempt_paths(data, key)
    for item in data['items']:
        if item['repo'] != key or item['state'] != 'running':
            continue
        item_id = str(item['id'])
        paths = {**inherited.get(item_id, {}), **note_paths(item.get('note') or ''), **attempts.get(item_id, {})}
        fields = {'branch': one_line(item.get('branch') or '-'), 'owner': one_line(item.get('owner') or '-'),
                  'checkout': '-'}
        for label in PATH_FIELDS:
            if label in paths:
                fields[label] = absolute_path(paths[label], repo_path if label == 'checkout' else store)
        if 'delivered' in paths:
            fields['delivered'] = paths['delivered']
        details = ' '.join(f'{label}={flatten(value)}' for label, value in fields.items())
        yield f'#{item_id} {details}'


def line_chars(line):
    return len(line) + len(os.linesep)


def bounded_rows(header, rows, key):
    chars = sum(map(line_chars, header))
    if estimated_tokens(chars + sum(map(line_chars, rows))) <= DIGEST_TOKEN_CAP:
        return rows
    for index, row in enumerate(rows):
        more = f'{len(rows) - index} more: list --repo {header_value(key)} --running'
        chars += line_chars(row)
        if estimated_tokens(chars + line_chars(more)) > DIGEST_TOKEN_CAP:
            return [*rows[:index], more]
    return rows


def wake_task(store, key):
    """The scheduled task ID recorded beside wake/K.url. Never read the URL: it holds a token."""
    try:
        text = (Path(store) / 'wake' / f'{key}.task').read_text(encoding='utf-8-sig')
    except (OSError, ValueError):
        return ''
    return header_value(text.strip(), MAX_DIAGNOSTIC_FIELD) if text.strip() else ''


def render(data, key, session, store):
    key = canon(data, key)
    chain, status, token = check_chain(data, session)
    live = lead_for(data, key)
    entry = data['conductors'][key] if live else {}
    diagnostic = registration_diagnostic(key, token, live, entry)
    ref, handoff = handoff_note(entry, store)
    registration = 'none'
    if live:
        predecessor = header_value(entry.get('predecessor'))
        lead = header_value(lead_number(entry))
        registration = f'{header_value(live)} lead={lead} predecessor={predecessor} handoff={header_value(ref)}'
    rules = f'rules: {", ".join(str(FLOWSTATE / rule) for rule in RULES)}'
    if len(rules) > MAX_HEADER_FIELD * len(RULES):
        rules = f'rules (relative to Flowstate): {", ".join(RULES)}'
    asks = len(open_questions(data['items'], key))
    header = [chain, f'registration: {registration}', f'coordinator: {header_value(coordinator_for(data, key))}',
              f'parked asks: {asks}', f'worker routing: {active_mode()} (routing-status before dispatch)', rules]
    header += stale_coordinator_lines(data, [key])
    task = wake_task(store, key)
    if task:
        header.append(f'wake-task: {task}')
    if diagnostic:
        header.insert(2, diagnostic)
        status = status or EXIT_MISMATCH
    repo_path = Path(absolute_path(entry.get('path') or str(store), store))
    rows = list(running_rows(data, key, handoff, store, repo_path))
    return '\n'.join([*header, *bounded_rows(header, rows, key)]), status


def register(sub, load):
    parser = sub.add_parser('digest', help='show one bounded Lead startup snapshot')
    parser.add_argument('--repo', required=True)
    parser.add_argument('--session', required=True)

    def execute(args):
        block, status = render(load(), args.repo, args.session, store_dir())
        print(block)
        return status

    parser.set_defaults(func=execute)
