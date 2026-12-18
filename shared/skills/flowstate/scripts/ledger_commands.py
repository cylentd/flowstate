"""Batch the ledger operations used at successor startup and after landing."""
import os
import subprocess
import sys
from pathlib import Path

from flowstate_core import ledger_brief as brief
from flowstate_core.aliases import canon
from flowstate_core.attempt_delivery import delivered_lines
from flowstate_core.attempt_receipts import expired_by_item
from flowstate_core.conductor_registry import (Fail, WORKER_PREFIX, chain_root, coordinator_for, hello_entry,
                                              one_thread_token, t3_tokens, with_fix)
from flowstate_core.greet import compact

TAKEOVER_LINES = 25  # #798 U3 successor startup output contract.
TAKEOVER_CHARS = 2000  # Includes line terminators, including CRLF on Windows.
# The brief gets a fixed share and the sections before it split the rest, so a long brief never crowds out asks
# or running items (#819). An eighth of the cap, 250 chars, fits one full-width brief row plus overflow.
TAKEOVER_BRIEF_CHARS = TAKEOVER_CHARS // 8
TAKEOVER_BRIEF_LINES = 3  # About an eighth of TAKEOVER_LINES.
TASK_PREFIX = 'task:node:delegated-task:'
# #1038: what the caller does next after a takeover refusal.
CALLER_HINT = "run takeover from the successor Lead's T3 thread, where T3CODE_THREAD_ID is set"
CHAIN_HINT = 'register this thread through handoff or launch from a chain the user marked'
SUCCESSOR_HINT = 'run takeover in the thread that handoff or launch named for this key'
SESSION_HINT = "leave out --session, or give only this thread's t3 token"


def summary(data, repo, root, entry):
    items = data['items']
    expired = expired_by_item(data)
    running = [f"#{item['id']} branch={item.get('branch') or '-'} {brief.worker_detail(item, expired)}"
               for item in brief.open_items(items, repo) if item['state'] == 'running']
    sections = [('chain', [root]), ('coordinator', [coordinator_for(data, repo) or 'none']), ('handoff', [entry.get('handoff_note') or 'none']),
                ('asks', brief.question_lines(items, repo)), ('running', running),
                ('brief', brief.brief_for_key(items, repo))]
    delivered = delivered_lines(data, repo)
    if delivered:  # only then, so it takes no share of the output cap from the other sections
        sections.insert(-1, ('delivered', delivered))
    lines = []
    remaining_chars = TAKEOVER_CHARS - len(brief.STARTUP_REFERENCE) - len(os.linesep)
    remaining_lines = TAKEOVER_LINES - 1
    for index, (label, rows) in enumerate(sections):
        if label == 'brief':
            chars, slots = remaining_chars, remaining_lines - len(lines)
        else:
            left = len(sections) - 1 - index
            chars = (remaining_chars - TAKEOVER_BRIEF_CHARS) // left
            slots = (remaining_lines - len(lines) - TAKEOVER_BRIEF_LINES) // left
        rows = rows or ['none']
        segment = []
        for count, row in enumerate(rows):
            line = f'{label}: {brief.one_line(row)}'
            line = brief.clip(line) if label == 'brief' else compact(line)
            more = f'{label}: ... {len(rows) - count} more'
            reserve = len(more) + len(os.linesep) if count + 1 < len(rows) else 0
            size = len(line) + len(os.linesep)
            if size + reserve > chars or (len(segment) + 1 == slots and reserve):
                segment.append(more)
                break
            chars -= size
            segment.append(line)
        remaining_chars -= sum(len(line) + len(os.linesep) for line in segment)
        lines.extend(segment)
    return [*lines, brief.STARTUP_REFERENCE]


def hinted(hint, check, *args):
    """Run a registry check shared with other commands, adding takeover's own fix hint to a refusal."""
    try:
        return check(*args)
    except Fail as err:
        raise with_fix(err, hint, err.code) from err


def take_over(args, locked, load, save, now):
    thread = 't3:' + os.environ.get('T3CODE_THREAD_ID', '')
    token = hinted(CALLER_HINT, one_thread_token, thread, 'calling thread')
    with locked():
        data = load()
        root = hinted(CHAIN_HINT, chain_root, data, token)
        repo = canon(data, args.repo)
        old = data['conductors'].get(repo) or {}
        if token not in t3_tokens(old.get('session')) or not old.get('predecessor'):
            raise with_fix(f'{token} is not the successor live registration for {repo}', SUCCESSOR_HINT)
        if args.session and t3_tokens(args.session) - {token}:
            raise with_fix('--session names another T3 thread', SESSION_HINT)
        session = args.session or old['session']
        if token not in t3_tokens(session):
            session = f'{session} {token}'
        entry = hello_entry(old, session, now(), {})
        data['conductors'][repo] = entry
        save(data)
        lines = summary(data, repo, root, entry)
    print('\n'.join(lines))


def git(*args):
    return subprocess.run(['git', 'worktree', *args], capture_output=True, encoding='utf-8', errors='replace')


def registered_trees():
    result = git('list', '--porcelain', '-z')
    if result.returncode:
        raise Fail(result.stderr.strip(), 1)
    return [Path(field.removeprefix('worktree ')).resolve() for field in result.stdout.split('\0')
            if field.startswith('worktree ')]


def remove_tree(value):
    target = Path(value).resolve()
    trees = registered_trees()
    if target not in trees and not target.exists():
        print(f'warning: worktree path does not exist, treated as already removed: {value}', file=sys.stderr)
        return '; worktree already removed'
    if target not in trees[1:]:
        raise Fail(f'not a linked worktree in this repository: {target}', 1)
    result = git('remove', '--', str(target))
    if not result.returncode:
        return ''
    if 'permission denied' in result.stderr.lower() and target not in registered_trees():
        return f'; delete later: {value}'
    raise Fail(result.stderr.strip(), 1)


def child_ids(owner):
    seen = set()
    for value in (owner or '').replace(',', ' ').split():
        token = value.removeprefix('t3:')
        if token.startswith(TASK_PREFIX):
            token = WORKER_PREFIX + token.removeprefix(TASK_PREFIX)
        if token.startswith(WORKER_PREFIX) and token != WORKER_PREFIX and token not in seen:
            seen.add(token)
            yield token
        elif token.startswith('task:'):
            print(f'unresolved owner: {value}', file=sys.stderr)


def land_record(args, load, find_item, setter):
    checked = subprocess.run(['git', '-C', str(Path.cwd()), 'merge-base', '--is-ancestor', '--', args.hash,
                              'origin/main'], capture_output=True, encoding='utf-8', errors='replace')
    if checked.returncode:
        detail = checked.stderr.strip() or 'not an ancestor'
        raise Fail(f'Cannot verify {args.hash} on origin/main: {detail}', 1)
    owner = find_item(load(), args.id).get('owner')
    note = f'{args.hash}: {args.note}'
    try:
        if args.worktree:
            note += remove_tree(args.worktree)
    except (Fail, OSError) as exc:
        for thread in child_ids(owner):
            print(thread)
        raise Fail(f'{exc}; ledger unchanged, re-run is safe', 1) from exc
    update = setter.parse_args([str(args.id), '--state', 'landed', '--note', note])
    update.func(update)
    for thread in child_ids(owner):
        print(thread)


def register(sub, locked, load, save, now, find_item):
    takeover = sub.add_parser('takeover', help='validate successor and summarize its scope')
    takeover.add_argument('--repo', required=True)
    takeover.add_argument('--session')
    takeover.set_defaults(func=lambda args: take_over(args, locked, load, save, now))
    land = sub.add_parser('land-record', help='record landing, remove checkout and print child thread IDs; '
                                                  'the ancestor check uses the local origin/main, so fetch first')
    land.add_argument('id', type=int)
    land.add_argument('--hash', required=True)
    land.add_argument('--note', required=True)
    land.add_argument('--worktree')
    land.set_defaults(func=lambda args: land_record(args, load, find_item, sub.choices['set']))
