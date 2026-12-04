"""Cross-file board rules on parsed data (AF-7, F2.1). Pure, no I/O, collects every finding.

The rules are project-management/rules/{board-format,field-ownership,readiness}.md. The check sees
a board at rest: it knows no previous state, so transitions and claims are not here (F2.2)."""
import datetime
import re
from dataclasses import dataclass

from contracts.board import (BUG_SECTIONS, COLUMNS, ITEM_ID, ITEM_SECTIONS, LIVE_COLUMNS, MILESTONE_ID,
                             MILESTONES_FILE, PHASE_ID, PRIORITIES, PROFILES, RESERVED_PREFIXES,
                             RESUME_STAGES, ROADMAP_FILE, SPRINT_ID, SPRINTS_FILE, TODO_FILE, TYPES,
                             find_id_tokens)

ACCEPTANCE, WRITE_BOUNDARY, EVIDENCE = ITEM_SECTIONS
STAGE_SECTIONS = {
    "Ready": (ACCEPTANCE,),
    "In Progress": (ACCEPTANCE, WRITE_BOUNDARY),
    "Review": (ACCEPTANCE, WRITE_BOUNDARY, EVIDENCE),
    "Done": (ACCEPTANCE, WRITE_BOUNDARY, EVIDENCE),
}
NEEDS_OWNER = ("In Progress", "Review")
NEEDS_DONE_DEPENDENCIES = ("In Progress", "Review", "Done")
NOTE_COLUMNS = ("Ready", "In Progress", "Review", "Blocked", "Done")  # a task with no detail file is noted
SEVERITY_START = re.compile(r"S[1-4]\b")
# Dates and numbers are ASCII only: \d would accept other scripts' digits.
ACCEPTED = re.compile(r"accepted ([0-9]{4}-[0-9]{2}-[0-9]{2})")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
MAX_WIP_DIGITS = 6  # a sprint limit above 999,999 is not a limit, and int() refuses thousands of digits
POSITIVE_INTEGER = re.compile(rf"[1-9][0-9]{{0,{MAX_WIP_DIGITS - 1}}}")
SEVERITY_LEVELS = "S1, S2, S3 or S4"
# The words "duplicate of" in any case, then an ID of any case. The ID group is empty when none follows.
DUPLICATE_OF = re.compile(r"\bduplicate of\b(?:[ \t]+([A-Za-z][A-Za-z0-9]*-[0-9]+))?", re.IGNORECASE)


@dataclass(frozen=True)
class Progress:
    """Derived from the items linked to a milestone. A Cancelled item is descoped, never delivered."""
    id: str
    done: int
    cancelled: int
    live: int
    accepted: bool


@dataclass(frozen=True)
class Report:
    errors: tuple = ()
    notes: tuple = ()
    progress: tuple = ()


def is_date(text):
    if not DATE.fullmatch(text):
        return False
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def milestone_accepted(decision):
    """True when a milestone Decision cell reads `accepted YYYY-MM-DD` with a real date."""
    found = ACCEPTED.fullmatch(decision)
    return bool(found) and is_date(found.group(1))


def _find_cycles(graph):
    """Each cycle as a node list that ends where it began. The graph maps a node to its successors."""
    state, cycles = {}, []  # state: 1 on the current path, 2 finished
    for root in graph:
        if root in state:
            continue
        state[root] = 1
        path, stack = [root], [iter(graph[root])]
        while stack:
            for nxt in stack[-1]:
                if state.get(nxt) == 1:
                    cycles.append(path[path.index(nxt):] + [nxt])
                elif nxt not in state:
                    state[nxt] = 1
                    path.append(nxt)
                    stack.append(iter(graph.get(nxt, ())))
                    break
            else:
                state[path.pop()] = 2
                stack.pop()
    return cycles


class _Check:
    def __init__(self, board):
        self.board = board
        self.errors = []
        self.notes = []
        self.items = {}
        for item in board.items:
            self.items.setdefault(item.id, item)
        self.details = {d.name: d for d in board.details}
        self.prefix = None
        self.pools = {
            "PHASE": (self._id_set(board.phases), ROADMAP_FILE),
            "MS": (self._id_set(board.milestones), MILESTONES_FILE),
            "SPRINT": (self._id_set(board.sprints), SPRINTS_FILE),
        }
        self.accepted = {m.id for m in board.milestones or () if milestone_accepted(m.decision)}

    @staticmethod
    def _id_set(rows):
        return None if rows is None else {row.id for row in rows}

    def add(self, src, line, subject, message):
        where = f"{src}:{line}" if line else src
        self.errors.append(f"{where}: {subject}: {message}" if subject else f"{where}: {message}")

    def unresolved(self, token):
        """A message when a token names something that does not exist, else None."""
        prefix = token.rsplit("-", 1)[0]
        if prefix == self.prefix:
            return None if token in self.items else f"{token} does not exist"
        if prefix not in self.pools:
            return None
        ids, filename = self.pools[prefix]
        if ids is None:
            return f"{token} does not exist (no {filename})"
        return None if token in ids else f"{token} does not exist"

    def run(self):
        self.check_identities()
        for item in self.board.items:
            self.check_enums(item)
            self.check_links(item)
            self.check_column(item)
            self.check_detail(item)
        self.check_graphs()
        self.check_phases()
        self.check_milestones()
        self.check_sprints()
        self.check_texts()
        self.check_orphans()
        self.check_project()

    def check_identities(self):
        seen, prefixes = {}, []
        for item in self.board.items:
            found = ITEM_ID.fullmatch(item.id)
            if not found:
                self.add(TODO_FILE, item.line, "", f"{item.id!r} is not a valid item ID "
                                                   f"(PREFIX-n, no leading zero)")
                continue
            if item.id in seen:
                self.add(TODO_FILE, item.line, item.id, f"duplicate ID {item.id} (first at line {seen[item.id]})")
            seen.setdefault(item.id, item.line)
            prefix = found.group(1)
            if prefix in RESERVED_PREFIXES:
                self.add(TODO_FILE, item.line, item.id, f"reserved prefix {prefix}")
            elif prefix not in prefixes:
                prefixes.append(prefix)
        if len(prefixes) > 1:
            self.add(TODO_FILE, None, "", f"mixed prefixes: {', '.join(prefixes)}; a project uses one")
        self.prefix = prefixes[0] if prefixes else None

    def check_enums(self, item):
        for field, value, allowed in (("Column", item.column, COLUMNS), ("Type", item.type, TYPES),
                                      ("Priority", item.priority, PRIORITIES)):
            if value not in allowed:
                self.add(TODO_FILE, item.line, item.id, f"{field} {value!r} is not one of {', '.join(allowed)}")
        if not item.title:
            self.add(TODO_FILE, item.line, item.id, "Item title is required")

    def check_links(self, item):
        for token in item.depends_on:
            if not ITEM_ID.fullmatch(token):
                self.add(TODO_FILE, item.line, item.id, f"Depends on: {token!r} is not an item ID")
            elif token == item.id:
                self.add(TODO_FILE, item.line, item.id, "depends on itself")
            elif token not in self.items:
                self.add(TODO_FILE, item.line, item.id, f"Depends on: {token} does not exist")
        if item.parent:
            if not ITEM_ID.fullmatch(item.parent):
                self.add(TODO_FILE, item.line, item.id, f"Parent: {item.parent!r} is not an item ID")
            elif item.parent not in self.items:
                self.add(TODO_FILE, item.line, item.id, f"Parent: {item.parent} does not exist")
        for field, value, shape, pattern in (("Sprint", item.sprint, "SPRINT-<n>", SPRINT_ID),
                                             ("Milestone", item.milestone, "MS-<n>", MILESTONE_ID)):
            self.check_reference(item, field, value, shape, pattern)
        duplicates = DUPLICATE_OF.findall(item.reason)
        for token in duplicates:
            if not token:
                self.add(TODO_FILE, item.line, item.id, "Reason: duplicate of must be followed by an item ID")
            elif token == item.id or token not in self.items:
                self.add(TODO_FILE, item.line, item.id,
                         f"Reason: duplicate of {token} must name another item on this board")
        for token in find_id_tokens(item.reason):
            message = None if token in duplicates else self.unresolved(token)
            if message:
                self.add(TODO_FILE, item.line, item.id, f"Reason: {message}")

    def check_reference(self, item, field, value, shape, pattern):
        if not value:
            return
        if not pattern.fullmatch(value):
            self.add(TODO_FILE, item.line, item.id, f"{field}: {value!r} is not a {shape} ID")
            return
        message = self.unresolved(value)
        if message:
            self.add(TODO_FILE, item.line, item.id, f"{field}: {message}")

    def check_column(self, item):
        def fail(message):
            self.add(TODO_FILE, item.line, item.id, message)

        if item.column in NEEDS_OWNER and not item.owner:
            fail(f"{item.column} needs an Owner")
        if item.column in NEEDS_DONE_DEPENDENCIES:
            for dep in item.depends_on:
                target = self.items.get(dep)
                if target and target.column != "Done":
                    fail(f"dependency {dep} is {target.column}, not Done")
        if item.column == "Done":
            for child in self.board.items:
                if child.parent == item.id and child.column in LIVE_COLUMNS:
                    fail(f"has live subtask {child.id}")
        if item.column == "Blocked":
            if not item.resume:
                fail("Blocked needs a Resume stage")
            elif item.resume not in RESUME_STAGES:
                fail(f"Resume {item.resume!r} is not one of {', '.join(RESUME_STAGES)}")
            if not item.reason:
                fail("Blocked needs a Reason")
        elif item.resume:
            fail("Resume is only for Blocked items")
        if item.column == "Cancelled" and not item.reason:
            fail("Cancelled needs a Reason")
        if item.reason and item.column not in ("Blocked", "Cancelled"):
            fail("Reason is only for Blocked and Cancelled items")

    def check_detail(self, item):
        stage = item.column
        if stage == "Blocked":
            stage = item.resume if item.resume in RESUME_STAGES else None
        if stage not in STAGE_SECTIONS:
            return
        bug = item.type == "bug"
        detail = self.details.get(item.id)
        if detail is None:
            if bug:
                self.add(TODO_FILE, item.line, item.id, f"bug needs a detail file work/items/{item.id}.md")
            elif item.column in NOTE_COLUMNS:
                self.notes.append(item.id)
            return
        for name in STAGE_SECTIONS[stage] + (BUG_SECTIONS if bug else ()):
            section = detail.section(name)
            if section is None:
                self.add(TODO_FILE, item.line, item.id, f"section {name!r} is missing from {detail.src}")
            elif not section.filled:
                self.add(TODO_FILE, item.line, item.id, f"section {name!r} is empty in {detail.src}")
            elif name == "Severity" and not SEVERITY_START.match(section.text):
                self.add(TODO_FILE, item.line, item.id, f"Severity must start with {SEVERITY_LEVELS}")

    def check_graphs(self):
        depends = {i: tuple(d for d in item.depends_on if d in self.items and d != i)
                   for i, item in self.items.items()}
        parents = {i: ((item.parent,) if item.parent in self.items else ())
                   for i, item in self.items.items()}
        for kind, graph in (("dependency", depends), ("parent", parents)):
            for cycle in _find_cycles(graph):
                self.add(TODO_FILE, self.items[cycle[0]].line, cycle[0], f"{kind} cycle: {' -> '.join(cycle)}")

    def check_unique(self, src, rows, pattern, shape):
        seen = {}
        for row in rows or ():
            if not pattern.fullmatch(row.id):
                self.add(src, row.line, "", f"{row.id!r} is not a {shape} ID")
            elif row.id in seen:
                self.add(src, row.line, row.id, f"duplicate ID {row.id} (first at line {seen[row.id]})")
            seen.setdefault(row.id, row.line)

    def check_phases(self):
        self.check_unique(ROADMAP_FILE, self.board.phases, PHASE_ID, "PHASE-<n>")

    def check_milestones(self):
        milestones = self.board.milestones or ()
        self.check_unique(MILESTONES_FILE, milestones, MILESTONE_ID, "MS-<n>")
        for ms in milestones:
            def fail(message, ms=ms):
                self.add(MILESTONES_FILE, ms.line, ms.id, message)

            if not PHASE_ID.fullmatch(ms.phase):
                fail("Phase must name one phase ID")
            for field, value in (("Outcome", ms.outcome), ("Acceptance evidence", ms.evidence),
                                 ("Approver", ms.approver)):
                if not value:
                    fail(f"{field} is required")
            for token in ms.depends_on:
                if not MILESTONE_ID.fullmatch(token):
                    fail(f"Depends on: {token!r} is not a MS-<n> ID")
                elif token == ms.id:
                    fail("depends on itself")
            if ms.decision and not milestone_accepted(ms.decision):
                fail(f"Decision must be empty or 'accepted YYYY-MM-DD', got {ms.decision!r}")
            if ms.id in self.accepted:
                self.check_acceptance(ms, fail)
        known = {ms.id: ms for ms in milestones}
        graph = {ms.id: tuple(d for d in ms.depends_on if d in known and d != ms.id) for ms in milestones}
        for cycle in _find_cycles(graph):
            self.add(MILESTONES_FILE, known[cycle[0]].line, cycle[0], f"dependency cycle: {' -> '.join(cycle)}")

    def check_acceptance(self, ms, fail):
        linked = [i for i in self.board.items if i.milestone == ms.id]
        if not linked:
            fail("accepted, but no item is linked")
        for item in linked:
            if item.column not in ("Done", "Cancelled"):
                fail(f"accepted, but {item.id} is {item.column}")
        for token in ms.depends_on:
            if token not in self.accepted:
                fail(f"accepted, but depends on {token}, which is not accepted")

    def check_sprints(self):
        sprints = self.board.sprints or ()
        self.check_unique(SPRINTS_FILE, sprints, SPRINT_ID, "SPRINT-<n>")
        for sprint in sprints:
            self.check_sprint_fields(sprint)
        open_ids = [s.id for s in sprints if not s.closed]
        if len(open_ids) > 1:
            line = next(s.line for s in sprints if s.id == open_ids[1])
            self.add(SPRINTS_FILE, line, "", f"more than one open sprint: {', '.join(open_ids)}")
        closed_ids = {s.id for s in sprints if s.closed}
        for item in self.board.items:
            if item.column in LIVE_COLUMNS and item.sprint in closed_ids:
                self.add(TODO_FILE, item.line, item.id, f"live item in closed sprint {item.sprint}")

    def check_sprint_fields(self, sprint):
        def fail(message):
            self.add(SPRINTS_FILE, sprint.line, sprint.id, message)

        if not sprint.goal:
            fail("Goal is required")
        for field, text in (("Window", sprint.window), ("Capacity", sprint.capacity)):
            named = [t for t in find_id_tokens(text) if t.rsplit("-", 1)[0] == self.prefix]
            if named:
                fail(f"{field} names item {named[0]}; membership lives in TODO.md")
        if sprint.closed and not is_date(sprint.closed):
            fail("Closed must be empty or YYYY-MM-DD")
        if not sprint.wip_limit:
            return
        if not POSITIVE_INTEGER.fullmatch(sprint.wip_limit):
            fail(f"WIP limit must be a positive integer of at most {MAX_WIP_DIGITS} digits")
            return
        busy = sum(1 for i in self.board.items if i.sprint == sprint.id and i.column == "In Progress")
        if busy > int(sprint.wip_limit):
            fail(f"{busy} In Progress items exceed the WIP limit {sprint.wip_limit}")

    def check_scan(self, src, scan, live_fields):
        for line, name in scan.live_fields if live_fields else ():
            self.add(src, line, "", f"live field {name!r} belongs in TODO.md")
        for line, tokens in scan.task_lists:
            named = [t for t in tokens if t.rsplit("-", 1)[0] == self.prefix]
            if named:
                self.add(src, line, "", f"task list line names {named[0]}; status belongs in TODO.md")
        for line, token in scan.id_tokens:
            message = self.unresolved(token)
            if message:
                self.add(src, line, "", message)

    def check_texts(self):
        for src, scan in self.board.scans:
            self.check_scan(src, scan, live_fields=False)
        for detail in self.board.details:
            self.check_scan(detail.src, detail.scan, live_fields=True)

    def check_orphans(self):
        for detail in self.board.details:
            if detail.name not in self.items:
                self.add(detail.src, None, "", f"no item {detail.name} on the board")

    def check_project(self):
        project = self.board.project
        if project.profile is None:
            self.add(project.src, None, "", f"no **Profile:** line; use one of {', '.join(PROFILES)}")
            return
        if len(project.lines) > 1:
            self.add(project.src, project.lines[1], "", "more than one **Profile:** line")
        if project.profile not in PROFILES:
            self.add(project.src, project.lines[0], "",
                     f"unknown profile {project.profile!r}; use one of {', '.join(PROFILES)}")

    def progress(self):
        rows = []
        for ms in self.board.milestones or ():
            linked = [i for i in self.board.items if i.milestone == ms.id]
            rows.append(Progress(ms.id, sum(1 for i in linked if i.column == "Done"),
                                 sum(1 for i in linked if i.column == "Cancelled"),
                                 sum(1 for i in linked if i.column in LIVE_COLUMNS), ms.id in self.accepted))
        return tuple(rows)


def check_board(board):
    check = _Check(board)
    check.run()
    notes = (f"no detail file for {', '.join(check.notes)}",) if check.notes else ()
    return Report(tuple(check.errors), notes, check.progress())
