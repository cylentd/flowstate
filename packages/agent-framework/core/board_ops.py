"""Board operations on parsed data (AF-8, F2.2). Pure: each returns a Plan of cell edits, or raises.

Rules that hold at rest are left to check_board, which the writer runs on the planned result, so
only what depends on the previous state lives here. The rules are project-management/rules/operations.md."""
from dataclasses import dataclass

from contracts.board import (BoardConflict, BoardRefused, Item, ITEM_ID, LIVE_COLUMNS, Milestone, MILESTONES_FILE,
                             PROFILES, PROJECT_FILE, Sprint, SPRINTS_FILE, TODO_FILE, combined_revision,
                             row_revision)
from core.board import is_date

MOVES = {
    "Backlog": ("Ready", "Cancelled"),
    "Ready": ("Backlog", "Blocked", "Cancelled"),
    "In Progress": ("Review", "Blocked", "Cancelled"),
    "Review": ("Done", "In Progress", "Blocked", "Cancelled"),
    "Done": ("Ready",),
    "Cancelled": ("Backlog",),
}  # Blocked is left out: it returns only to its own Resume stage
OWNER_ONLY_FROM = ("In Progress", "Blocked")
NEEDS_REASON = ("Blocked", "Cancelled")
REOPENED_FROM = ("Done", "Cancelled")
DEFAULT_PRIORITY = "P3"  # a captured item is unranked until triage or a human sets it
PROFILE_PLACEHOLDER = "<profile>"  # in project-management/templates/PROJECT.md
TITLE_PLACEHOLDER = "# Project name"
KEEP = "keep"
RETURN_COLUMNS = ("Ready", "Backlog")
DECISIONS_HINT = f"use <ID>={KEEP}, <ID>=Ready or <ID>=Backlog"
ITEM_FIELDS = {"Column": "column", "Priority": "priority", "Owner": "owner", "Sprint": "sprint",
               "Resume": "resume", "Reason": "reason"}


@dataclass(frozen=True)
class Edit:
    file: str
    row_id: str
    cells: dict


@dataclass(frozen=True)
class Plan:
    target: str  # the row whose new revision the receipt prints
    summary: str
    edits: tuple
    notes: tuple = ()  # (file, line) pairs appended at the end of the file, outside the managed section
    adds: tuple = ()  # (file, {column: value}) rows added at the end of a table
    headline: str = ""  # printed first when the planned result has findings


def find_row(board, target):
    """The parsed row of an item, a sprint or a milestone. Refused when it is not on the board."""
    for rows in (board.items, board.sprints, board.milestones):
        found = next((row for row in rows or () if row.id == target), None)
        if found is not None:
            return found
    raise BoardRefused(f"{target}: not on the board")


def _linked(board, row):
    """The items a sprint or milestone row decides over, in ID order."""
    field = "sprint" if isinstance(row, Sprint) else "milestone"
    return sorted((i for i in board.items if getattr(i, field) == row.id), key=lambda i: i.id)


def revision_of(board, target):
    """An item's revision is its row. A sprint or milestone also covers its linked items, because
    closing or accepting one is a decision about all of them."""
    row = find_row(board, target)
    return row_revision(row) if isinstance(row, Item) else combined_revision((row, *_linked(board, row)))


def _checked(board, target, expect, kind, command):
    """The target's row, once the caller's revision matches. Runs before every rule, so a stale
    update is always a conflict and never reads as a rule failure. The caller held a revision, so
    a row gone since then is a conflict too."""
    try:
        row, current = find_row(board, target), revision_of(board, target)
    except BoardRefused as exc:
        raise BoardConflict(str(exc)) from exc
    if current != expect:
        raise BoardConflict(f"{target}: stale update: expected revision {expect}, found {current}")
    if not isinstance(row, kind):
        raise BoardRefused(f"{target}: {command} does not take this kind of row")
    return row


def _same(left, right):
    return left.casefold() == right.casefold()


def _date(value):
    if not is_date(value):
        raise BoardRefused(f"date must be YYYY-MM-DD, got {value!r}")
    return value


def _text(name, value, required=True):
    cleaned = value.strip()
    try:
        cleaned.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise BoardRefused(f"{name} is not valid text") from exc
    if "\n" in cleaned or "\r" in cleaned:
        raise BoardRefused(f"{name} holds a line break")
    if "<!--" in cleaned:
        raise BoardRefused(f"{name} holds a comment marker")
    if required and not cleaned:
        raise BoardRefused(f"{name} is required")
    return cleaned


def _item_edit(item, **fields):
    cells = {column: fields[attr] for column, attr in ITEM_FIELDS.items()
             if attr in fields and fields[attr] != getattr(item, attr)}
    return Edit(TODO_FILE, item.id, cells)


def _require_owner(item, actor):
    if item.owner and not _same(item.owner, actor):
        raise BoardRefused(f"{item.id}: owned by {item.owner}")


def claim(board, item_id, actor, expect):
    item = _checked(board, item_id, expect, Item, "claim")
    actor = _text("actor", actor)
    if item.column != "Ready":
        raise BoardRefused(f"{item.id}: claim needs Ready, found {item.column}")
    _require_owner(item, actor)
    edit = _item_edit(item, column="In Progress", owner=actor)
    return Plan(item.id, f"Ready -> In Progress, owner {actor}", (edit,))


def release(board, item_id, actor, expect, takeover=False):
    item = _checked(board, item_id, expect, Item, "release")
    actor = _text("actor", actor)
    if item.column != "In Progress":
        raise BoardRefused(f"{item.id}: release needs In Progress, found {item.column}")
    if not takeover:
        _require_owner(item, actor)
    taken = f", taken from {item.owner}" if takeover else ""
    edit = _item_edit(item, column="Ready", owner="")
    return Plan(item.id, f"In Progress -> Ready by {actor}{taken}", (edit,))


def _allowed(item):
    return (item.resume, "Cancelled") if item.column == "Blocked" else MOVES.get(item.column, ())


def _move_fields(item, to, reason):
    if to == "Blocked":
        return {"column": to, "resume": item.column, "reason": reason}
    if to == "Cancelled":
        return {"column": to, "resume": "", "reason": reason}
    if item.column == "Done":
        return {"column": to, "owner": ""}
    return {"column": to, "resume": "", "reason": ""}


def _cleared(item, edit):
    """What an edit takes off the row, for the history line that keeps it."""
    fields = (("Owner", "owner", item.owner), ("Reason", "reason", item.reason))
    return [f"{label} was {old}" for column, label, old in fields if column in edit.cells and old]


def _closed_reopen(board, item):
    """The headline for a reopen into a closed sprint or an accepted milestone, or ''. The writer
    prints it above the board findings that the reopen would cause, so it never hides them."""
    sprint = next((s for s in board.sprints or () if s.id == item.sprint and s.closed), None)
    milestone = next((m for m in board.milestones or () if m.id == item.milestone and m.decision), None)
    why = [f"{row.id} is {state}" for row, state in ((sprint, "closed"), (milestone, "accepted")) if row]
    return f"{item.id}: cannot reopen: {'; '.join(why)}" if why else ""


def move(board, item_id, to, actor, expect, reason=""):
    item = _checked(board, item_id, expect, Item, "move")
    actor, reason = _text("actor", actor), _text("reason", reason, required=False)
    if to not in _allowed(item):
        raise BoardRefused(f"{item.id}: {item.column} -> {to} is not allowed; "
                           f"from {item.column}: {', '.join(_allowed(item)) or 'nothing'}, "
                           f"and claim or release set In Progress and Ready")
    needs_reason = to in NEEDS_REASON or item.column in REOPENED_FROM
    if needs_reason and not reason:
        raise BoardRefused(f"{item.id}: {to} needs a reason")
    if reason and not needs_reason:
        raise BoardRefused(f"{item.id}: a reason is only for {' and '.join(NEEDS_REASON)} or a reopen")
    if to != "Cancelled" and item.column in OWNER_ONLY_FROM:
        _require_owner(item, actor)
    if to == "Done" and _same(item.owner, actor):
        raise BoardRefused(f"{item.id}: {actor} owns it, so someone else accepts the review")
    edit = _item_edit(item, **_move_fields(item, to, reason))
    said = f": {reason}" if reason else ""
    kept = "".join(f"; {old}" for old in _cleared(item, edit))
    veto = _closed_reopen(board, item) if item.column in REOPENED_FROM else ""
    return Plan(item.id, f"{item.column} -> {to} by {actor}{said}{kept}", (edit,), headline=veto)


def triage(board, item_id, priority, actor, expect, owner="", duplicate_of=""):
    item = _checked(board, item_id, expect, Item, "triage")
    actor, owner = _text("actor", actor), _text("owner", owner, required=False)
    if item.type != "bug":
        raise BoardRefused(f"{item.id}: triage is for bugs")
    if item.column != "Backlog":
        raise BoardRefused(f"{item.id}: triage needs Backlog, found {item.column}")
    fields = {"column": "Ready", "priority": priority, "owner": owner or item.owner}
    if duplicate_of:
        fields.update(column="Cancelled", reason=f"duplicate of {_text('duplicate', duplicate_of)}")
    edit = _item_edit(item, **fields)
    kept = "".join(f"; {old}" for old in _cleared(item, edit))
    return Plan(item.id, f"triaged by {actor}: {fields['column']}, {priority}{kept}", (edit,))


def _sprint_edit(item, decision):
    if decision == KEEP:
        return _item_edit(item, sprint="")
    if decision not in RETURN_COLUMNS:
        raise BoardRefused(f"{item.id}: bad decision {decision!r}; {DECISIONS_HINT}")
    if item.column == "Blocked":
        raise BoardRefused(f"{item.sprint}: {item.id} is Blocked; keep it or resume it first")
    return _item_edit(item, sprint="", column=decision, owner="")


def _decisions(pairs):
    """`HB-4=keep` pairs as a dict. A pair with no `=` keeps an empty decision, refused later."""
    decisions = {}
    for item_id, _, decision in (pair.partition("=") for pair in pairs):
        if item_id in decisions:
            raise BoardRefused(f"{item_id}: more than one decision")
        decisions[item_id] = decision
    return decisions


def _outcome(item, decision, edit):
    cleared = _cleared(item, edit)
    return f"{item.id} {decision}" + (f" ({', '.join(cleared)})" if cleared else "")


def close_sprint(board, sprint_id, date, actor, expect, pairs):
    sprint = _checked(board, sprint_id, expect, Sprint, "sprint-close")
    actor, date, decisions = _text("actor", actor), _date(date), _decisions(pairs)
    if sprint.closed:
        raise BoardRefused(f"{sprint.id}: already closed on {sprint.closed}")
    linked = [i for i in board.items if i.sprint == sprint.id]
    unfinished = [i for i in linked if i.column in LIVE_COLUMNS]
    for item in unfinished:
        if item.id not in decisions:
            raise BoardRefused(f"{sprint.id}: no decision for {item.id}; {DECISIONS_HINT}")
    extra = sorted(set(decisions) - {i.id for i in unfinished})
    if extra:
        raise BoardRefused(f"{sprint.id}: {extra[0]} is not unfinished in this sprint")
    # TODO.md goes first: a crash before SPRINTS.md leaves an open sprint and no broken item.
    edits = [_sprint_edit(item, decisions[item.id]) for item in unfinished]
    edits.append(Edit(SPRINTS_FILE, sprint.id, {"Closed": date}))
    done = [i.id for i in linked if i.column == "Done"]
    cancelled = [i.id for i in linked if i.column == "Cancelled"]
    left = ", ".join(_outcome(i, decisions[i.id], e) for i, e in zip(unfinished, edits)) or "none"
    dropped = f"cancelled {', '.join(cancelled)}; " if cancelled else ""
    outcome = f"by {actor}; done {', '.join(done) or 'none'}; {dropped}unfinished {left}"
    note = f"Closeout {date}: {sprint.id} {outcome}."
    return Plan(sprint.id, f"closed {date} {outcome}", tuple(edits), ((SPRINTS_FILE, note),))


def _next_id(prefix, ids):
    """`PREFIX-n` with n one past the largest number in use."""
    used = [int(i.rpartition("-")[2]) for i in ids if i.startswith(f"{prefix}-")]
    return f"{prefix}-{max(used, default=0) + 1}"


def _board_prefix(board, wanted):
    """`wanted` when the board's items use it or there are none yet, else the board's one prefix.
    A board whose items use several prefixes never has one picked for it."""
    prefixes = sorted({i.id.rpartition("-")[0] for i in board.items})
    if not prefixes and not wanted:
        raise BoardRefused("the board has no items; pass --prefix to name the project's IDs")
    if not prefixes or wanted in prefixes:
        return wanted
    named = ", ".join(prefixes)
    if wanted:
        raise BoardRefused(f"{wanted}: the board's prefix is {named}" if len(prefixes) == 1
                           else f"{wanted}: the board's prefixes are {named}")
    if len(prefixes) > 1:
        raise BoardRefused(f"the board mixes prefixes {named}; pass --prefix to pick one")
    return prefixes[0]


def capture(board, title, actor, kind="task", priority=DEFAULT_PRIORITY, prefix=""):
    """A new Backlog item. The ID is computed from the board the writer holds under its lock, so two
    captures never share one and no `--expect` is needed."""
    actor, title = _text("actor", actor), _text("title", title)
    prefix = _board_prefix(board, _text("prefix", prefix, required=False))
    new_id = _next_id(prefix, (i.id for i in board.items))
    if not ITEM_ID.fullmatch(new_id):
        raise BoardRefused(f"{new_id}: not a valid ID (PREFIX-n, uppercase letters and digits)")
    cells = {"ID": new_id, "Column": "Backlog", "Type": kind, "Priority": priority, "Item": title}
    return Plan(new_id, f"captured by {actor}: Backlog, {priority}, {kind}", (), adds=((TODO_FILE, cells),))


def initial_files(templates, folder, profile, actor):
    """The files of a new board, from the template texts ({file name: text}), and the receipt summary."""
    actor = _text("actor", actor)
    if profile not in PROFILES:
        raise BoardRefused(f"profile must be one of {', '.join(PROFILES)}, got {profile!r}")
    files = dict(templates)
    files[PROJECT_FILE] = (files[PROJECT_FILE].replace(PROFILE_PLACEHOLDER, profile)
                           .replace(TITLE_PLACEHOLDER, f"# {_text('folder name', folder)}"))
    return files, f"initialized a {profile} board by {actor}; wrote {', '.join(sorted(files))}"


def _join_edit(board, item_id, sprint_id):
    item = next((i for i in board.items if i.id == item_id), None)
    if item is None:
        raise BoardRefused(f"{item_id}: not an item on the board")
    if item.column not in LIVE_COLUMNS:
        raise BoardRefused(f"{item_id}: {item.column} work cannot join a sprint")
    if item.sprint:
        raise BoardRefused(f"{item_id}: already in {item.sprint}")
    return _item_edit(item, sprint=sprint_id)


def sprint_plan(board, goal, actor, window="", capacity="", wip_limit="", items=()):
    """A new open sprint, and the live items that join it. SPRINTS.md is written first, so a crash
    leaves an empty sprint and never an item pointing at a sprint that is not there."""
    actor, goal = _text("actor", actor), _text("goal", goal)
    if board.sprints is None:
        raise BoardRefused(f"{SPRINTS_FILE}: not found; run initialize or add the file")
    for sprint in board.sprints:
        if not sprint.closed:
            raise BoardRefused(f"{sprint.id}: still open; close it first")
    if len(set(items)) != len(items):
        raise BoardRefused(f"{next(i for i in items if items.count(i) > 1)}: listed twice")
    new_id = _next_id("SPRINT", (s.id for s in board.sprints))
    cells = {"ID": new_id, "Goal": goal, "Window": _text("window", window, required=False),
             "Capacity": _text("capacity", capacity, required=False),
             "WIP limit": _text("wip limit", wip_limit, required=False)}
    edits = tuple(_join_edit(board, item_id, new_id) for item_id in items)
    joined = f"; items {', '.join(items)}" if items else ""
    return Plan(new_id, f"planned by {actor}: {goal}{joined}", edits, adds=((SPRINTS_FILE, cells),))


def accept_milestone(board, milestone_id, date, actor, expect):
    milestone = _checked(board, milestone_id, expect, Milestone, "milestone-accept")
    actor, date = _text("actor", actor), _date(date)
    if milestone.decision:
        raise BoardRefused(f"{milestone.id}: already {milestone.decision}")
    if not _same(actor, milestone.approver):
        raise BoardRefused(f"{milestone.id}: the approver is {milestone.approver}, not {actor}")
    linked = _linked(board, milestone)
    if all(i.column == "Cancelled" for i in linked):
        raise BoardRefused(f"{milestone.id}: nothing was delivered")
    decision = f"accepted {date}"
    delivered = ", ".join(i.id for i in linked if i.column == "Done") or "none"
    descoped = ", ".join(i.id for i in linked if i.column == "Cancelled") or "none"
    return Plan(milestone.id, f"{decision} by {actor}; delivered {delivered}; descoped {descoped}",
                (Edit(MILESTONES_FILE, milestone.id, {"Decision": decision}),))
