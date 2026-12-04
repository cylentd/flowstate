"""Shape check for the board files, where Markdown enters as data. Pure: text in, rows out, no I/O.

A planning file holds one managed section between two markers. Everything outside it is human
content and is never parsed as a table. Shape errors raise BoardError with the source and line
number; cross-file rules live in core/board.py. The format is project-management/rules/board-format.md."""
import dataclasses
import hashlib
import re
from dataclasses import dataclass

from contracts.board_markup import COMMENT_CLOSE, TASK_LINE, live_field, strip_comments

SCHEMA_VERSION = 1
START_MARKER = f"<!-- board:start v{SCHEMA_VERSION} -->"
END_MARKER = "<!-- board:end -->"

TODO_FILE = "TODO.md"
PROJECT_FILE = "PROJECT.md"
ROADMAP_FILE = "ROADMAP.md"
MILESTONES_FILE = "MILESTONES.md"
SPRINTS_FILE = "SPRINTS.md"
HISTORY_FILE = "work/history.md"
DETAIL_DIR = ("work", "items")

COLUMNS = ("Backlog", "Ready", "In Progress", "Review", "Blocked", "Done", "Cancelled")
LIVE_COLUMNS = ("Backlog", "Ready", "In Progress", "Review", "Blocked")
RESUME_STAGES = ("Ready", "In Progress", "Review")
TYPES = ("task", "bug")
PRIORITIES = ("P0", "P1", "P2", "P3")
RESERVED_PREFIXES = ("PHASE", "MS", "SPRINT")
PROFILES = ("software", "web", "game", "art", "research")

TODO_COLUMNS = ("ID", "Column", "Type", "Priority", "Owner", "Depends on", "Parent", "Sprint",
                "Milestone", "Resume", "Reason", "Item")
TODO_OPTIONAL = ("Parent", "Sprint", "Milestone", "Resume", "Reason")
ROADMAP_COLUMNS = ("ID", "Phase", "Goal", "Scope")
MILESTONE_COLUMNS = ("ID", "Phase", "Outcome", "Acceptance evidence", "Approver", "Depends on", "Decision")
SPRINT_COLUMNS = ("ID", "Goal", "Window", "Capacity", "WIP limit", "Closed")
# Each writable table's canonical columns and which of them may be left out.
TABLES = {TODO_FILE: (TODO_COLUMNS, TODO_OPTIONAL), MILESTONES_FILE: (MILESTONE_COLUMNS, ()),
          SPRINTS_FILE: (SPRINT_COLUMNS, ())}

REVISION_CHARS = 12  # 48 bits: one row's history is short, so a chance collision is out of reach
ITEM_SECTIONS = ("Acceptance criteria", "Write boundary", "Evidence")
BUG_SECTIONS = ("Expected", "Actual", "Environment", "Reproduction", "Impact", "Severity")

# An ID is PREFIX-n: uppercase letters and digits starting with a letter, n without a leading zero.
ITEM_ID = re.compile(r"([A-Z][A-Z0-9]*)-([1-9][0-9]*)")
PHASE_ID = re.compile(r"PHASE-[1-9][0-9]*")
MILESTONE_ID = re.compile(r"MS-[1-9][0-9]*")
SPRINT_ID = re.compile(r"SPRINT-[1-9][0-9]*")
ID_TOKEN = re.compile(r"\b[A-Z][A-Z0-9]*-[0-9]+\b")

COMMENT_PROBE = "probe"  # a visible word: it survives comment stripping only outside a comment
SECTION_PREFIX = "## "

# CommonMark fences: up to 3 spaces of indent, then 3 or more backticks or tildes.
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_FENCE_CLOSE = re.compile(r"^ {0,3}(`{3,}|~{3,})\s*$")
_MARKER_LIKE = re.compile(r"<!--\s*board:(start|end)")
_SEPARATOR_CELL = re.compile(r":?-+:?")
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
_LINE_BREAK = re.compile(r"\r\n|\n|\r")
_KEEP_LINE_BREAK = re.compile(r"(\r\n|\n|\r)")
_PROFILE_LINE = re.compile(r"^\*\*Profile:\*\*\s*(\S.*?)\s*$")


class BoardError(ValueError):
    """A board file is unreadable or does not match the format."""


class BoardRefused(BoardError):
    """The board is well formed and a rule refuses the update."""


class BoardConflict(BoardError):
    """The update rests on a state that is gone: read the board again and decide again."""


@dataclass(frozen=True)
class Item:
    line: int
    id: str
    column: str
    type: str
    priority: str
    owner: str
    depends_on: tuple
    parent: str
    sprint: str
    milestone: str
    resume: str
    reason: str
    title: str


@dataclass(frozen=True)
class Phase:
    line: int
    id: str
    name: str
    goal: str
    scope: str


@dataclass(frozen=True)
class Milestone:
    line: int
    id: str
    phase: str
    outcome: str
    evidence: str
    approver: str
    depends_on: tuple
    decision: str


@dataclass(frozen=True)
class Sprint:
    line: int
    id: str
    goal: str
    window: str
    capacity: str
    wip_limit: str
    closed: str


@dataclass(frozen=True)
class Scan:
    """What a file's text holds outside code fences, with 1-based line numbers."""
    id_tokens: tuple = ()  # (line, token)
    live_fields: tuple = ()  # (line, field name)
    task_lists: tuple = ()  # (line, tokens on a `- [ ]` line)


@dataclass(frozen=True)
class Section:
    name: str
    text: str  # the body with HTML comments and surrounding whitespace removed

    @property
    def filled(self):
        return bool(self.text)


@dataclass(frozen=True)
class Detail:
    src: str
    name: str  # the file stem, which must be an item ID
    sections: tuple
    scan: Scan

    def section(self, name):
        return next((s for s in self.sections if s.name == name), None)


@dataclass(frozen=True)
class Project:
    src: str
    profile: str | None  # the first Profile line's value
    lines: tuple  # line numbers of every Profile line outside code fences


@dataclass(frozen=True)
class Board:
    items: tuple
    project: Project
    phases: tuple | None  # None when ROADMAP.md does not exist
    milestones: tuple | None
    sprints: tuple | None
    details: tuple
    scans: tuple  # (src, Scan) for each optional planning file that exists


def _fail(src, line, message):
    where = f"{src}:{line}" if line else src
    raise BoardError(f"{where}: {message}")


def _split_lines(text):
    """Split on CRLF, LF and CR only: str.splitlines also breaks on form feed and U+2028."""
    lines = _LINE_BREAK.split(text)
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _fence_opening(line):
    """The run of fence characters a line opens, or None. A backtick fence's info text holds no backtick."""
    found = _FENCE_OPEN.match(line)
    if not found or (found.group(1)[0] == "`" and "`" in found.group(2)):
        return None
    return found.group(1)


def _closes(line, opening):
    found = _FENCE_CLOSE.match(line)
    return bool(found) and found.group(1)[0] == opening[0] and len(found.group(1)) >= len(opening)


def _classify(text, src):
    """Yield (line number, text, in_fence). The fence delimiter lines count as fenced.

    An unclosed fence is a BoardError, raised once the lines are exhausted."""
    opening, opened_at = None, 0
    for number, line in enumerate(_split_lines(text), 1):
        if opening is None:
            opening = _fence_opening(line)
            opened_at = number if opening else 0
            yield number, line, opening is not None
        else:
            if _closes(line, opening):
                opening = None
            yield number, line, True
    if opening is not None:
        _fail(src, opened_at, "unclosed code fence; it would hide the rest of the file from every check")


def find_id_tokens(text):
    return tuple(ID_TOKEN.findall(text))


def _markers(text, src):
    starts, ends = [], []
    for number, line, fenced in _classify(text, src):
        stripped = line.strip()
        if fenced:
            continue
        if stripped == START_MARKER:
            starts.append(number)
        elif stripped == END_MARKER:
            ends.append(number)
        elif _MARKER_LIKE.search(line):
            _fail(src, number, f"marker must be alone on its line and read exactly "
                               f"{START_MARKER} or {END_MARKER}")
    for found, what, marker in ((starts, "start", START_MARKER), (ends, "end", END_MARKER)):
        if not found:
            _fail(src, None, f"missing {what} marker {marker}")
        if len(found) > 1:
            _fail(src, found[1], f"more than one {what} marker")
    if ends[0] < starts[0]:
        _fail(src, ends[0], "end marker before start marker")
    return starts[0], ends[0]


def _split_row(raw):
    stripped = raw.strip()
    if len(stripped) < 2 or stripped[0] != "|" or stripped[-1] != "|" or stripped.endswith("\\|"):
        return None
    return [cell.strip().replace("\\|", "|") for cell in _UNESCAPED_PIPE.split(stripped[1:-1])]


def _check_header(cells, canonical, optional, src, line):
    for cell in cells:
        if cell not in canonical:
            _fail(src, line, f"unknown column {cell!r}; allowed: {', '.join(canonical)}")
    for cell in cells:
        if cells.count(cell) > 1:
            _fail(src, line, f"duplicate column {cell!r}")
    for name in canonical:
        if name not in optional and name not in cells:
            _fail(src, line, f"missing required column {name!r}")
    wanted = [name for name in canonical if name in cells]
    if cells != wanted:
        _fail(src, line, f"columns out of order; expected {', '.join(wanted)}")


def _table(text, src, canonical, optional=()):
    """The data rows of the managed section as (line, {column: cell}) pairs."""
    start, end = _markers(text, src)
    lines = _split_lines(text)
    parsed = []
    for number in range(start + 1, end):
        raw = lines[number - 1]
        if not raw.strip():
            _fail(src, number, "blank line inside the managed section")
        cells = _split_row(raw)
        if cells is None:
            _fail(src, number, "text inside the managed section that is not a table row")
        parsed.append((number, cells))
    if not parsed:
        _fail(src, start + 1, "missing header row")
    header_line, header = parsed[0]
    _check_header(header, canonical, optional, src, header_line)
    if len(parsed) < 2:
        _fail(src, header_line + 1, "missing separator row")
    sep_line, separator = parsed[1]
    if len(separator) != len(header) or not all(_SEPARATOR_CELL.fullmatch(c) for c in separator):
        _fail(src, sep_line, f"second row must be the separator row, {len(header)} cells of ---")
    rows = []
    for number, cells in parsed[2:]:
        if len(cells) != len(header):
            _fail(src, number, f"expected {len(header)} cells, found {len(cells)}")
        rows.append((number, dict(zip(header, cells))))
    return rows


def _ids(cell):
    return tuple(part.strip() for part in cell.split(",")) if cell else ()


def parse_todo(text, src=TODO_FILE):
    return tuple(
        Item(n, c["ID"], c["Column"], c["Type"], c["Priority"], c["Owner"], _ids(c["Depends on"]),
             c.get("Parent", ""), c.get("Sprint", ""), c.get("Milestone", ""), c.get("Resume", ""),
             c.get("Reason", ""), c["Item"])
        for n, c in _table(text, src, TODO_COLUMNS, TODO_OPTIONAL))


def parse_roadmap(text, src=ROADMAP_FILE):
    return tuple(Phase(n, c["ID"], c["Phase"], c["Goal"], c["Scope"])
                 for n, c in _table(text, src, ROADMAP_COLUMNS))


def parse_milestones(text, src=MILESTONES_FILE):
    return tuple(
        Milestone(n, c["ID"], c["Phase"], c["Outcome"], c["Acceptance evidence"], c["Approver"],
                  _ids(c["Depends on"]), c["Decision"])
        for n, c in _table(text, src, MILESTONE_COLUMNS))


def parse_sprints(text, src=SPRINTS_FILE):
    return tuple(Sprint(n, c["ID"], c["Goal"], c["Window"], c["Capacity"], c["WIP limit"], c["Closed"])
                 for n, c in _table(text, src, SPRINT_COLUMNS))


def row_revision(row):
    """A short hash of a parsed row's values, so padding, line endings and position never change it."""
    values = repr(dataclasses.replace(row, line=0))
    return hashlib.sha256(values.encode("utf-8")).hexdigest()[:REVISION_CHARS]


def combined_revision(rows):
    """One revision over several rows: any change to any of them changes it."""
    joined = "".join(row_revision(row) for row in rows)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:REVISION_CHARS]


def append_line(text, line):
    """`text` with one more last line, in the line ending of its last line break."""
    eol = (_KEEP_LINE_BREAK.findall(text) or ["\n"])[-1]
    joined = text if not text or text.endswith(("\n", "\r")) else text + eol
    return f"{joined}{line}{eol}"


def _comment_is_open(text):
    """True when `text` ends inside an HTML comment: a line added now would be hidden."""
    probe = append_line(text, COMMENT_PROBE)
    classified = ((line, fenced) for _, line, fenced in _classify(probe, "text"))
    return list(strip_comments(classified))[-1][0] == ""


def append_note(text, line):
    """`append_line`, after closing any comment the file leaves open, so a rendered page shows the note."""
    if _comment_is_open(text):
        text = append_line(text, COMMENT_CLOSE)
    return append_line(text, line)


def _render_row(cells):
    escaped = (cell.replace("|", "\\|") for cell in cells)
    return "|" + "|".join(f" {cell} " if cell else " " for cell in escaped) + "|"


def set_cells(text, src, changes):
    """The file text with `changes` ({row ID: {column: value}}) applied.

    Only changed rows are rewritten, so all other bytes survive. Only a column that does not exist
    yet rewrites the table, in canonical order."""
    if not changes:
        return text
    canonical, optional = TABLES[src]
    rows = _table(text, src, canonical, optional)
    ids = {cells["ID"] for _, cells in rows}
    for row_id in changes:
        if row_id not in ids:
            _fail(src, None, f"{row_id}: no such row")
    header = list(rows[0][1])
    wanted = {column for cells in changes.values() for column in cells}
    columns = [c for c in canonical if c in header or c in wanted]
    parts = _KEEP_LINE_BREAK.split(text)  # lines at even indexes, each line's break after it

    def put(number, line):
        parts[2 * (number - 1)] = line

    for number, cells in rows:
        if columns != header or cells["ID"] in changes:
            merged = {**cells, **changes.get(cells["ID"], {})}
            put(number, _render_row([merged.get(c, "") for c in columns]))
    if columns != header:
        put(rows[0][0] - 2, _render_row(columns))
        put(rows[0][0] - 1, "|" + "---|" * len(columns))
    return "".join(parts)


def add_row(text, src, cells):
    """The file text with one more data row ({column: value}) last in the managed section.

    The row takes the table's own columns and line ending; a column it does not name stays empty."""
    start, end = _markers(text, src)
    parts = _KEEP_LINE_BREAK.split(text)  # lines at even indexes, each line's break after it
    header = _split_row(parts[2 * start])
    eol = parts[2 * start - 1]
    parts[2 * (end - 1):2 * (end - 1)] = [_render_row([cells.get(c, "") for c in header]), eol]
    return "".join(parts)


def scan_text(text, src="text"):
    tokens, live, tasks = [], [], []
    classified = list(_classify(text, src))
    for index, (number, line, fenced) in enumerate(classified):
        if fenced:
            continue
        found = ID_TOKEN.findall(line)
        tokens.extend((number, token) for token in dict.fromkeys(found))
        after = classified[index + 1:index + 2]
        underline = after[0][1] if after and not after[0][2] else None
        before = classified[index - 1] if index else None
        previous = before[1] if before and not before[2] else None
        name = live_field(line, underline, previous)
        if name:
            live.append((number, name))
        if found and TASK_LINE.match(line):
            tasks.append((number, tuple(found)))
    return Scan(tuple(tokens), tuple(live), tuple(tasks))


def parse_detail(text, src, name):
    """Split a detail file into its `## ` sections; headings in code fences or comments do not count."""
    bodies = []
    classified = ((line, fenced) for _, line, fenced in _classify(text, src))
    for line, fenced in strip_comments(classified):
        if not fenced and line.startswith(SECTION_PREFIX):
            bodies.append((line[len(SECTION_PREFIX):].strip(), []))
        elif bodies:
            bodies[-1][1].append(line)
    sections = tuple(Section(title, "\n".join(body).strip()) for title, body in bodies)
    return Detail(src, name, sections, scan_text(text, src))


def parse_project(text, src=PROJECT_FILE):
    hits = []
    for number, line, fenced in _classify(text, src):
        found = None if fenced else _PROFILE_LINE.match(line)
        if found:
            hits.append((number, found.group(1)))
    if not hits:
        return Project(src, None, ())
    return Project(src, hits[0][1], tuple(number for number, _ in hits))
