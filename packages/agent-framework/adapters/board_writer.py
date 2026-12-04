"""Apply one board operation under a lock: read, plan, check the result, then replace the files.

Nothing reaches disk unless the board has no findings before and after. Bytes outside the edited
rows survive. The rules are project-management/rules/operations.md."""
import codecs
import contextlib
import datetime
import hashlib
import os
import pathlib
import tempfile
from dataclasses import dataclass

from adapters.board_files import read_board
from adapters.file_lock import file_lock
from adapters.new_file import keep_mode, new_temp
from contracts.board import (BoardConflict, BoardError, BoardRefused, HISTORY_FILE, MILESTONES_FILE,
                             PROJECT_FILE, SPRINTS_FILE, TODO_FILE, add_row, append_line,
                             append_note, set_cells)
from contracts.lifecycle import LifecycleError
from core.board import check_board
from core.board_ops import initial_files, revision_of

LOCK_TIMEOUT_S = 10  # the same wait as the lifecycle store: a held lock means a live writer
LOCK_NAME_CHARS = 16  # enough of the path's hash that two projects never share a lock
LOCK_PREFIX = "agent-board-"
TEMP_PREFIX = ".tmp-"
TEMPLATE_DIR = pathlib.Path(__file__).resolve().parents[1] / "project-management" / "templates"
INITIAL_FILES = (PROJECT_FILE, TODO_FILE, SPRINTS_FILE)
STAMP_FORMAT = "%Y-%m-%d %H:%MZ"
WRITABLE_FILES = (TODO_FILE, SPRINTS_FILE, MILESTONES_FILE, HISTORY_FILE)


@dataclass(frozen=True)
class Receipt:
    target: str
    revision: str | None  # None when the target has no revision `--expect` could take
    summary: str

    def line(self):
        if self.revision is None:
            return f"{self.target}: {self.summary}"
        return f"{self.target} revision {self.revision}: {self.summary}"


def lock_path(project):
    """The lock sits in the system temp folder: a lock inside the project would be a tracked or
    untracked file in someone's checkout, and the handoff rules out a Git-tracked lock."""
    resolved = str(pathlib.Path(project).resolve()).encode("utf-8", "surrogatepass")
    key = hashlib.sha256(resolved).hexdigest()[:LOCK_NAME_CHARS]
    return pathlib.Path(tempfile.gettempdir()) / f"{LOCK_PREFIX}{key}.lock"


def _require_clean(board, when):
    errors = check_board(board).errors
    if errors:
        raise BoardRefused(f"{when}:\n" + "\n".join(errors))


def _read_raw(root):
    raw = {}
    for name in WRITABLE_FILES:
        try:
            if (root / name).is_file():
                raw[name] = (root / name).read_bytes()
        except OSError as exc:
            raise BoardError(f"{name}: cannot read ({exc.strerror or exc})") from exc
    return raw


def _decode(raw):
    texts = {}
    for name, data in raw.items():
        try:
            texts[name] = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise BoardError(f"{name}: not valid UTF-8") from exc
    return texts


def _encode(original, text):
    bom = codecs.BOM_UTF8 if original.startswith(codecs.BOM_UTF8) else b""
    return bom + text.encode("utf-8")


def _replace_one(path, data, replace):
    fd, temp = new_temp(path.parent, TEMP_PREFIX)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        keep_mode(path, temp)
        replace(temp, path)
    except BaseException:
        pathlib.Path(temp).unlink(missing_ok=True)
        raise


def _restore(root, raw, new, written):
    """Put back each file this update wrote, unless someone saved over it since. A file that had
    not existed goes away. The history goes last, and stays when any change stands. Returns the
    names still holding something else."""
    left = []
    for name in reversed(written):
        path = root / name
        if left and name == HISTORY_FILE:
            continue
        try:
            if path.read_bytes() != new[name]:
                left.append(name)
            elif name in raw:
                _replace_one(path, raw[name], os.replace)
            else:
                path.unlink()
        except OSError:
            left.append(name)
    return left


def _write_all(root, raw, new, before_write, replace):
    """Replace each file in order. A conflict or failed replace puts back those already written."""
    written, made = [], []
    try:
        for name, data in new.items():
            path = root / name
            if not path.parent.exists():
                made.append(path.parent)
            path.parent.mkdir(exist_ok=True)
            if before_write is not None:
                before_write(path)
            if (path.read_bytes() if path.is_file() else None) != raw.get(name):
                raise BoardConflict(f"{name}: changed on disk during the update")
            _replace_one(path, data, replace)
            written.append(name)
    except (BoardConflict, OSError) as exc:
        left = _restore(root, raw, new, written)
        for folder in made:
            with contextlib.suppress(OSError):
                folder.rmdir()  # only an empty folder goes: a file left by hand keeps it
        hint = f"; not restored, fix by hand: {', '.join(sorted(left))}" if left else ""
        if isinstance(exc, BoardConflict):
            raise BoardConflict(f"{exc}{hint}") from exc
        raise BoardError(f"{name}: could not write ({exc.strerror or exc}){hint}") from exc


def _planned(texts, plan):
    """The new text of each file the plan touches, and the order to write them in."""
    updated = dict(texts)
    order = list(dict.fromkeys([name for name, _ in plan.adds] + [edit.file for edit in plan.edits]))
    for name in order:
        changes = {e.row_id: e.cells for e in plan.edits if e.file == name and e.cells}
        updated[name] = set_cells(texts[name], name, changes)
        for added, cells in plan.adds:
            if added == name:
                updated[name] = add_row(updated[name], name, cells)
    for name, line in plan.notes:
        updated[name] = append_note(updated[name], line)
    return updated, order


def history_line(receipt, now):
    return f"{now.astimezone(datetime.timezone.utc).strftime(STAMP_FORMAT)} {receipt.line()}"


def _apply_locked(root, operation, dry_run, before_write, replace):
    raw = _read_raw(root)
    texts = _decode(raw)
    board = read_board(root, texts)
    _require_clean(board, "the board has findings; fix them first")
    plan = operation(board)
    updated, order = _planned(texts, plan)
    after = read_board(root, updated)
    try:
        _require_clean(after, "refused")
    except BoardRefused as exc:
        raise BoardRefused(f"{plan.headline}\n{exc}" if plan.headline else str(exc)) from exc
    receipt = Receipt(plan.target, revision_of(after, plan.target), plan.summary)
    if not dry_run:
        # The history goes first: a crash then leaves a line too many, never a reopen with no record.
        now = datetime.datetime.now(datetime.timezone.utc)
        updated[HISTORY_FILE] = append_line(texts.get(HISTORY_FILE, ""), history_line(receipt, now))
        new = {name: _encode(raw.get(name, b""), updated[name]) for name in (HISTORY_FILE, *order)
               if updated[name] != texts.get(name)}
        _write_all(root, raw, new, before_write, replace)
    return receipt


def _under_lock(project, action):
    """`action(root)` under the project's lock, with a busy lock or an OS failure as a board error."""
    root = pathlib.Path(project)
    if not root.is_dir():
        raise BoardError(f"{root}: not a directory")
    try:
        with file_lock(lock_path(root), LOCK_TIMEOUT_S):
            return action(root)
    except LifecycleError as exc:
        raise BoardConflict(f"board is busy: {exc}") from exc
    except OSError as exc:
        raise BoardError(f"board lock or files: {exc}") from exc


def apply_operation(project, operation, dry_run=False, before_write=None, replace=os.replace):
    """Run `operation(board)` and write its plan. `before_write(path)` and `replace(src, dst)` are
    seams for tests only."""
    return _under_lock(project, lambda root: _apply_locked(root, operation, dry_run, before_write, replace))


def _templates():
    return {name: (TEMPLATE_DIR / name).read_bytes().decode("utf-8").replace("\r\n", "\n")
            for name in INITIAL_FILES}


def _initialize_locked(root, profile, actor, dry_run, replace):
    for name in INITIAL_FILES:
        if (root / name).exists():
            raise BoardRefused(f"{name}: already exists; initialize never overwrites")
    raw = _read_raw(root)
    files, summary = initial_files(_templates(), root.resolve().name, profile, actor)
    _require_clean(read_board(root, files), "refused")
    receipt = Receipt(TODO_FILE, None, summary)  # a file has no revision; `show` reads an item's
    if not dry_run:
        now = datetime.datetime.now(datetime.timezone.utc)
        history = append_line(_decode(raw).get(HISTORY_FILE, ""), history_line(receipt, now))
        # The history first, and TODO.md last: the board exists only once its files all do.
        order = {HISTORY_FILE: history, **{name: files[name] for name in sorted(files)}}
        _write_all(root, raw, {n: _encode(raw.get(n, b""), t) for n, t in order.items()}, None, replace)
    return receipt


def initialize_project(project, profile, actor, dry_run=False, replace=os.replace):
    """Write a new board into an existing folder. Refused when any of its files already exists."""
    return _under_lock(project, lambda root: _initialize_locked(root, profile, actor, dry_run, replace))
