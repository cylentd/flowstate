"""Read a project directory into the parsed board form. Read-only: nothing here writes."""
import pathlib

from contracts.board import (Board, BoardError, DETAIL_DIR, MILESTONES_FILE, PROJECT_FILE, ROADMAP_FILE,
                             SPRINTS_FILE, TODO_FILE, parse_detail, parse_milestones, parse_project,
                             parse_roadmap, parse_sprints, parse_todo, scan_text)
from contracts.config import ConfigError, read_utf8

OPTIONAL_TABLES = (
    (ROADMAP_FILE, parse_roadmap),
    (MILESTONES_FILE, parse_milestones),
    (SPRINTS_FILE, parse_sprints),
)


def _read(root, name, required=False, texts=None):
    """File text, or None for a missing optional file. A missing required file is a BoardError.

    A name in `texts` is read from there, so the writer can check a board before it reaches disk."""
    if texts and name in texts:
        return texts[name]
    path = root / name
    if not path.is_file():
        if required:
            raise BoardError(f"{name}: required file is missing in {root}")
        return None
    try:
        return read_utf8(path)
    except ConfigError as exc:
        raise BoardError(str(exc)) from exc


def _read_details(root):
    folder = root.joinpath(*DETAIL_DIR)
    if not folder.is_dir():
        return ()
    details = []
    for path in sorted(folder.glob("*.md")):
        relative = "/".join((*DETAIL_DIR, path.name))
        if not path.is_file():
            raise BoardError(f"{relative}: not a file")
        details.append(parse_detail(_read(root, relative), relative, path.stem))
    return tuple(details)


def read_board(project, texts=None):
    root = pathlib.Path(project)
    if not root.is_dir():
        raise BoardError(f"{root}: not a directory")
    items = parse_todo(_read(root, TODO_FILE, required=True, texts=texts), TODO_FILE)
    profile = parse_project(_read(root, PROJECT_FILE, required=True, texts=texts), PROJECT_FILE)
    tables, scans = {}, []
    for name, parse in OPTIONAL_TABLES:
        text = _read(root, name, texts=texts)
        tables[name] = None if text is None else parse(text, name)
        if text is not None:
            scans.append((name, scan_text(text)))
    return Board(items, profile, tables[ROADMAP_FILE], tables[MILESTONES_FILE], tables[SPRINTS_FILE],
                 _read_details(root), tuple(scans))
