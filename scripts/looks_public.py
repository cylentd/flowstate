"""What a dashboard data file may hold: numbers, dates, known statuses and known repo names (#1721).

The dashboard shows no free-text ledger field (Owner, 2026-12-16). A ledger value is never copied out:
it is matched against a set built here, or parsed into a number.
"""
import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path

import looks_api

UNKNOWN_REPO = "unidentified"
NEUTRAL_LABEL = "repo"  # an unlisted repo is published as "repo " and a short hash of its name
HASH_WIDTH = 6  # hex digits of the hash in a label: 16.7M values, so a clash among a few hundred repos is rare
LABEL_SHAPE = re.compile(rf"{NEUTRAL_LABEL}\s+[0-9a-f]+")  # a folded folder name that reads as a neutral label, any spacing
ALLOW_LIST = (".flowstate", "public-repos.json")  # under home: a JSON list of folder names safe to publish
REPO_PARENTS = ("Projects", "Github")  # the folders under home that hold repos; their names are the known set
STATES = frozenset({"landed", "running", "queued", "blocked", "needs-david"})
CANONICAL_STAGES = ("build", "review", "qa", "design")
# Per machine: {"machine_labels": {"<T3 environment ID>": "Mac"}}. Only these words are published.
CONFIG_FILE = (".flowstate", "config.json")
MACHINE_KEY = "machine_labels"
MACHINE_WORDS = ("PC", "Mac", "Linux")
UNKNOWN_MACHINE = "unknown"


def fold(name):
    """A folder name as compared everywhere: Unicode NFC, then casefolded, so spelling forms and case never differ."""
    return unicodedata.normalize("NFC", name).casefold()


def identity_hash(folded):
    """Stable hex digest of a folded folder name: the same name always gives the same one, nothing is stored."""
    return hashlib.sha256(folded.encode("utf-8")).hexdigest()


def allowed_names():
    """Folder names Owner opted in to publish: a JSON list in the allow-list file; absent or unreadable = none."""
    try:
        with open(os.path.join(looks_api.HOME_DIR, *ALLOW_LIST), encoding="utf-8-sig") as handle:  # PowerShell adds a BOM
            listed = json.load(handle)
    except (OSError, ValueError):
        return frozenset()
    return frozenset(fold(n) for n in listed if isinstance(n, str)) if isinstance(listed, list) else frozenset()


def machine_labels():
    """{environment ID: machine word} from this machine's config; a missing or odd file maps nothing."""
    try:
        with open(os.path.join(looks_api.HOME_DIR, *CONFIG_FILE), encoding="utf-8-sig") as handle:
            mapped = json.load(handle)[MACHINE_KEY]
        return {env: word for env, word in mapped.items() if word in MACHINE_WORDS}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def recorded_environment(attempt):
    """The T3 environment ID an attempt recorded: at check-in (observed) or at remote assignment."""
    observed, remote = attempt.get("observed"), attempt.get("remote")
    assignment = remote.get("assignment") if isinstance(remote, dict) else None
    for record in (observed, assignment):
        if isinstance(record, dict) and isinstance(record.get("environment"), str):
            return record["environment"]
    return None


def local_checkout(attempt):
    """True when the attempt's own recorded tree is a Windows folder that exists on this machine."""
    tree = (attempt.get("observed") or {}).get("tree")
    return isinstance(tree, str) and bool(re.match(r"^[a-zA-Z]:[\\/]", tree)) and Path(tree).is_dir()


def known_repos():
    """{casefolded folder name: published name} for every folder directly under a repo parent.

    Only an allow-listed folder is published under its own name. Every other one is "repo <hash>", the first
    HASH_WIDTH hex digits of the sha256 of its folded name, so a label never changes when other repos come or
    go, and a private repo name never reaches a data file (#1805, #1990). The hash is unsalted, so a guessable
    name can be confirmed by hashing guesses: a disclosure trade-off of keeping no stored state. A name that two folders share once case is ignored, or that
    looks like a label itself (whatever the spacing), or that is the unknown-repo name, is never published
    by name: it could pass for another repo.
    """
    found = {}
    for parent in REPO_PARENTS:
        try:
            with os.scandir(os.path.join(looks_api.HOME_DIR, parent)) as entries:
                for entry in entries:
                    if entry.is_dir():
                        found.setdefault(fold(entry.name), set()).add(entry.name)
        except OSError:
            continue
    allowed, published, neutral = allowed_names(), {}, {}
    for folded in sorted(found):
        (name,) = found[folded] if len(found[folded]) == 1 else (None,)
        if folded in allowed and name and folded != UNKNOWN_REPO and not LABEL_SHAPE.fullmatch(folded):
            published[folded] = name
        else:
            neutral[folded] = identity_hash(folded)
    for folded, digest in neutral.items():
        width = HASH_WIDTH  # lengthened for a colliding pair only, so every other label stays as it was
        while width < len(digest) and any(o != folded and h[:width] == digest[:width] for o, h in neutral.items()):
            width += 1
        published[folded] = f"{NEUTRAL_LABEL} {digest[:width]}"
    return published


def repo_of(key, data, known):
    """The known repo a ledger key belongs to: its registered or declaring folder, else the key itself."""
    if not isinstance(key, str) or not key:
        return UNKNOWN_REPO
    for path in (looks_api.repo_root(key, data), key, *looks_api.scope_roots(key)):
        name = fold(os.path.basename(os.path.normpath(path))) if path else ""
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
