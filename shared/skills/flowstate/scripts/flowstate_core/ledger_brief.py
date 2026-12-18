'''Read-only, bounded epic status grouped by goal.'''
from os import linesep

from .ledger_levels import EPIC, GOAL, STORY, children_by_parent, item_kind
from .play_gate import gate_label

MAX_LINES = 10
BRIEF_CAP = 25  # Public limit advertised by the plain brief command.
BRIEF_WIDTH = 200  # Keep a full startup brief under 5,000 characters of row text.
NOTE_WIDTH = 160  # Preview the note without clipping branch or owner identifiers.
EXPIRED_OWNER_LABEL = 'no live attempt (expired {attempt})'
ELLIPSIS = '...'
STARTUP_REFERENCE = 'See flowstate/reference/startup-reads.md'
RECONCILE_STATES = ('running', 'needs-david', 'blocked')
LANDED_SHOWN = 5  # Keep recent completions from crowding out live work in plain briefs.
CLOSED = ("landed", "dropped")
OPEN_STATES = ("needs-david", "running", "blocked", "queued")
MAX_BYTES = 2048
NO_GOAL = 'No goal'
NO_OPEN_EPICS = 'No open epics'
NO_EPICS = 'No epics'
NO_DETAIL = 'none'
UNCHECKED = 'not checked'
AWAITING = 'awaiting verification'
OVERFLOW = '... {count} more epics'
EPIC_LINE = '  #{id} {title} | stories {built}/{required} | Works {works} | blocker {blocker} | next ask {ask}'


def one_line(text):
    return ' '.join(text.split())


def flatten(line):
    return ' '.join(line.splitlines())


def clip(line, width=BRIEF_WIDTH):
    line = flatten(line)
    return line if len(line) <= width else line[:width - len(ELLIPSIS)] + ELLIPSIS


def with_pair_landed(items, pair_items):
    by_id = {i["id"]: i for i in pair_items}
    out = []
    for item in items:
        item = dict(item)
        if item.get("pair") not in ("", None):
            paired = by_id.get(item["pair"])
            item["pair_landed"] = bool(paired and paired["state"] == "landed")
        out.append(item)

    return out


def list_lines(items, repo, open_only, *, all_items=False):
    note_changed = False
    for item in items:
        line = f"#{item['id']} [{item['state']}] {item['repo']}: {item['title']}"
        if item['owner']:
            line += f" ({item['owner']})"
        if item['branch']:
            line += f" on {item['branch']}"
        note = item.get('note') or ''
        preview = clip(one_line(note), NOTE_WIDTH)
        note_changed = note_changed or preview != note
        yield f'{line} - {preview}' if preview else line
    if note_changed:
        scope = f' --repo {repo}' if repo else ''
        state_flag = ' --open' if open_only else ''
        if all_items and not (repo or open_only):
            state_flag = ' --all'
        yield f'For full notes, run: list{scope}{state_flag} --json'


def worker_detail(item, expired):
    attempt = expired.get((item['repo'], str(item['id'])))
    if attempt is not None:
        return EXPIRED_OWNER_LABEL.format(attempt=attempt)
    return 'owner=' + (one_line(item.get('owner') or '') or '-')


def running_lines(items, repo=None, *, expired):
    found = note_clipped = False
    for item in items:
        if item['state'] not in RECONCILE_STATES:
            continue
        found = True
        branch = one_line(item.get('branch') or '') or '-'
        note = one_line(item.get('note') or '') or '-'
        note_clipped = note_clipped or len(note) > NOTE_WIDTH
        yield f"#{item['id']} [{item['state']}] branch={branch} {worker_detail(item, expired)} note={clip(note, NOTE_WIDTH)}"
    if not found:
        empty = 'no running, needs-david or blocked items'
        yield f'{repo}: {empty}' if repo else empty.capitalize()
    elif note_clipped:
        scope = f' --repo {repo}' if repo else ''
        yield f'For full notes, run: list{scope} --open --json'


def is_open_question(item):
    return bool(item.get("question")) and not item.get("answer") and item["state"] == "needs-david"


def open_questions(items, repo=None):
    return [item for item in items if is_open_question(item) and (repo is None or item["repo"] == repo)]


def question_lines(items, repo=None):
    return [f"{item['id']} {item['repo']} · {item['question']}" for item in open_questions(items, repo)]


def item_line(item):
    line = f"#{item['id']} [{item['state']}] {item['title']}"
    if is_open_question(item):
        line += f" ? {item['question']}"
    return line


def with_note(line, item):
    return f"{line} - {item['note']}" if item.get("note") else line


def open_items(items, repo):
    return [i for i in items if i["repo"] == repo and i["state"] not in CLOSED]


def repo_lines(items, repo, indent=""):
    """Requests from other repos first, then needs-david, running, blocked, queued."""
    mine = open_items(items, repo)
    lines = []
    for item in mine:
        if item["from"]:
            asked = f" ? {item['question']}" if is_open_question(item) else ""
            lines.append(with_note(f"{indent}#{item['id']} [{item['state']}] "
                                   f"request from {item['from']}: {item['title']}{asked}", item))
    for state in OPEN_STATES:
        for item in mine:
            if item["state"] == state and not item["from"]:
                lines.append(with_note(indent + item_line(item), item))
    return lines


def waiting_lines(items, repo):
    return [
        with_note(f"#{i['id']} [{i['state']}] waiting on {i['repo']}: {i['title']}", i)
        for i in items
        if i["from"] == repo and i["repo"] != repo and i["state"] not in CLOSED
    ]


def landed_items(items, repo=None):
    done = [i for i in items if i["state"] == "landed" and (repo is None or i["repo"] == repo)]
    done.sort(key=lambda i: (i["updated"], i["id"]))
    return done[-LANDED_SHOWN:]


def cap(lines):
    preview = [flatten(line) for line in lines[:BRIEF_CAP]]
    clipped = [clip(line) for line in preview]
    pointer = [STARTUP_REFERENCE] if clipped != preview else []
    slots = BRIEF_CAP - len(pointer)
    if len(lines) <= slots:
        return clipped + pointer
    visible = slots - 1
    more = f'... {len(lines) - visible} more'
    footer = [more, *pointer] if pointer else [f'{STARTUP_REFERENCE}; {more}']
    return clipped[:visible] + footer


def brief_for_key(items, repo):
    return repo_lines(items, repo) + waiting_lines(items, repo) + [item_line(i) for i in landed_items(items, repo)]


def goal_group(epic, goals):
    parent = goals.get(epic.get('parent'))
    if parent is not None:
        return ('parent', parent['id']), parent['title']
    label = epic.get('goal') or NO_GOAL
    return ('label', epic['repo'], epic.get('goal')), label


def epic_groups(items, repo, show_closed, closed):
    goals = {item['id']: item for item in items if item_kind(item) == GOAL}
    groups = {}
    for epic in items:
        if item_kind(epic) != EPIC or (repo and epic['repo'] != repo):
            continue
        if not show_closed and epic['state'] in closed:
            continue
        key, label = goal_group(epic, goals)
        groups.setdefault(key, (label, []))[1].append(epic)
    return groups.values()


def works_status(epic, built, required):
    evidence = epic.get('verification')
    if evidence:
        return ' '.join(evidence[key] for key in ('status', 'env', 'rev') if key in evidence)
    return AWAITING if required and built == required else UNCHECKED


def first_detail(items, predicate, describe):
    item = next((item for item in items if predicate(item)), None)
    if item is None:
        return NO_DETAIL
    item_id = item['id']
    return f'#{item_id} {describe(item)}'


def epic_line(epic, children, is_open_question):
    stories = [item for item in children if item_kind(item) == STORY and item['state'] != 'dropped']
    built = sum(item['state'] == 'landed' for item in stories)
    items = [epic, *stories]
    blocker = first_detail(items, lambda item: item['state'] == 'blocked',
                           lambda item: item.get('note') or item['title'])
    ask = first_detail(items, is_open_question, lambda item: item['question'])
    line = EPIC_LINE.format(id=epic['id'], title=one_line(epic['title']), built=built, required=len(stories),
                            works=one_line(works_status(epic, built, len(stories))),
                            blocker=one_line(blocker), ask=one_line(ask))
    label = gate_label(epic)
    return f'{line} | {label}' if label else line


def fits(lines):
    return len(lines) <= MAX_LINES and sum(len((line + linesep).encode('utf-8')) for line in lines) <= MAX_BYTES


def bounded_lines(groups, children, is_open_question):
    remaining = sum(len(epics) for _, epics in groups)
    lines = []
    for label, epics in groups:
        heading = [one_line(label)]
        for epic in epics:
            candidate = [*lines, *heading, epic_line(epic, children[epic['id']], is_open_question)]
            after = remaining - 1
            reserve = [OVERFLOW.format(count=after)] if after else []
            if not fits([*candidate, *reserve]):
                return [*lines, OVERFLOW.format(count=remaining)]
            lines, remaining, heading = candidate, after, []
    return lines


def register(sub, plain_brief, load, canon, is_open_question, closed):
    parser = sub.choices['brief']
    parser.add_argument('--by-epic', action='store_true', help='show epic status grouped by goal')
    parser.add_argument('--all', action='store_true', help='include closed epics with --by-epic')
    parser.add_argument('--json', action='store_true', help='show read-only checkpoint status as JSON')

    def brief(args):
        if args.json and (args.by_epic or args.all):
            parser.error('--json cannot be combined with --by-epic or --all')
        if not args.by_epic:
            if args.all:
                parser.error('--all requires --by-epic')
            return plain_brief(args)
        data = load()
        items = data['items']
        repo = canon(data, args.repo) if args.repo else None
        groups = epic_groups(items, repo, args.all, closed)
        lines = bounded_lines(groups, children_by_parent(items), is_open_question)
        print('\n'.join(map(clip, lines)) if lines else (NO_EPICS if args.all else NO_OPEN_EPICS))

    parser.set_defaults(func=brief)
