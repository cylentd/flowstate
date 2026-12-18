"""What a dashboard data file may hold: numbers, dates, known statuses and known repo names (#1721).

The dashboard shows no free-text ledger field (Owner, 2026-12-16). A ledger value is never copied out:
it is matched against a set built here, or parsed into a number.
"""
import os

import looks_api

UNKNOWN_REPO = "unidentified"
REPO_PARENTS = ("Projects", "Github")  # the folders under home that hold repos; their names are the known set
STATES = frozenset({"landed", "running", "queued", "blocked", "needs-david"})
CANONICAL_STAGES = ("build", "review", "qa", "design")


def known_repos():
    """{casefolded name: folder name} for every folder directly under a repo parent."""
    found = {}
    for parent in REPO_PARENTS:
        try:
            with os.scandir(os.path.join(looks_api.HOME_DIR, parent)) as entries:
                found.update({e.name.casefold(): e.name for e in entries if e.is_dir()})
        except OSError:
            continue
    return found


def repo_of(key, data, known):
    """The known repo a ledger key belongs to: its registered or declaring folder, else the key itself."""
    if not isinstance(key, str) or not key:
        return UNKNOWN_REPO
    for path in (looks_api.repo_root(key, data), key, *looks_api.scope_roots(key)):
        name = os.path.basename(os.path.normpath(path)).casefold() if path else ""
        if name in known:
            return known[name]
    return UNKNOWN_REPO


def repo_namer(data):
    """repo_of for one ledger read, looking each key up once."""
    known, seen = known_repos(), {}

    def name_of(key):
        if not isinstance(key, str):
            return UNKNOWN_REPO
        if key not in seen:
            seen[key] = repo_of(key, data, known)
        return seen[key]

    return name_of


def epoch(value):
    """A ledger timestamp as whole epoch seconds, or None when it is not one."""
    moment = looks_api.parse_time(value)
    try:
        return int(moment.timestamp()) if moment else None
    except (OverflowError, OSError, ValueError):
        return None


def number(value):
    """A ledger item number held as an int or as digits, else None."""
    if type(value) is int:
        return value
    return int(value) if isinstance(value, str) and value.isascii() and value.isdigit() else None
