"""What a dashboard data file may hold: numbers, dates, known statuses and known repo names (#1721).

The dashboard shows no free-text ledger field (Owner, 2026-12-16). A ledger value is never copied out:
it is matched against a set built here, or parsed into a number.
"""
import json
import os

import looks_api

UNKNOWN_REPO = "unidentified"
NEUTRAL_LABEL = "repo"  # an unlisted repo is published as "repo 1", "repo 2", ...
ALLOW_LIST = (".flowstate", "public-repos.json")  # under home: a JSON list of folder names safe to publish
REPO_PARENTS = ("Projects", "Github")  # the folders under home that hold repos; their names are the known set
STATES = frozenset({"landed", "running", "queued", "blocked", "needs-david"})
CANONICAL_STAGES = ("build", "review", "qa", "design")


def allowed_names():
    """Folder names Owner opted in to publish: a JSON list in the allow-list file; absent or unreadable = none."""
    try:
        with open(os.path.join(looks_api.HOME_DIR, *ALLOW_LIST), encoding="utf-8") as handle:
            listed = json.load(handle)
    except (OSError, ValueError):
        return frozenset()
    return frozenset(n.casefold() for n in listed if isinstance(n, str)) if isinstance(listed, list) else frozenset()


def known_repos():
    """{casefolded folder name: published name} for every folder directly under a repo parent.

    Only an allow-listed folder is published under its own name. Every other one is "repo N", N counting
    from 1 in folder-name order, so a private repo name never reaches a data file (#1805).
    """
    found = {}
    for parent in REPO_PARENTS:
        try:
            with os.scandir(os.path.join(looks_api.HOME_DIR, parent)) as entries:
                found.update({e.name.casefold(): e.name for e in entries if e.is_dir()})
        except OSError:
            continue
    allowed, published, count = allowed_names(), {}, 0
    for folded in sorted(found):
        if folded in allowed:
            published[folded] = found[folded]
        else:
            count += 1
            published[folded] = f"{NEUTRAL_LABEL} {count}"
    return published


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
