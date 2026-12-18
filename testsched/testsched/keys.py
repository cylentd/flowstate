"""The test cache key (SPEC 9 "Key", "Hit"): input hashes, the unit key, re-hash and match.

A manifest is what one unit's run read. Its `inputs` are re-hashed against a worktree; an exact match on a
cacheable manifest is a hit. Anything in doubt is a miss (SPEC 1.3).

Manifest shape (written by plugin.py, read by cache.py):
    {"version": 1, "unit", "key", "args", "config", "date", "interp", "outcome": "passed"|"failed",
     "flags": [...], "missing_events": [...],
     "inputs": {"files": {path: blob|"absent"}, "dirs": {path: hash|"absent"},
                "pydirs": {path: hash|"absent"}, "env": {name: value|None}}}
A path under the repo root is relative with `/`; any other path is absolute.
"""
import datetime
import hashlib
import json
import os
import sys

ABSENT = "absent"
VERSION = 1
FIXED_ENV = ("PYTHONHASHSEED", "TZ", "LANG", "PYTEST_ADDOPTS")
IMPORTABLE = (".py", ".pyc", ".pyd", ".so", ".pth")
CONFIG_FILE = ".testsched.json"

_interp = None


# ---- hashes ----

def blob_hash_bytes(data):
    """git's blob hash of `data`, the same as `git hash-object`."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def blob_hash(path):
    try:
        with open(path, "rb") as fh:
            return blob_hash_bytes(fh.read())
    except (FileNotFoundError, NotADirectoryError):
        return ABSENT
    except IsADirectoryError:
        return "dir"
    except PermissionError:
        return "dir" if os.path.isdir(path) else "unreadable"


def _importable(name):
    return "." not in name or name.endswith(IMPORTABLE)


def dir_hash(path, importable=False):
    """Hash of a directory's sorted entry names. `importable` keeps only names an import could resolve."""
    try:
        names = sorted(os.listdir(path))
    except (FileNotFoundError, NotADirectoryError):
        return ABSENT
    if importable:
        names = [n for n in names if _importable(n)]
    return hashlib.sha1("\n".join(names).encode("utf-8", "surrogateescape")).hexdigest()


def tree_hash(path):
    """Hash of every file's relative path and blob under `path` (a `declared` tree, SPEC 9)."""
    if not os.path.exists(path):
        return ABSENT
    if os.path.isfile(path):
        return blob_hash(path)
    h = hashlib.sha1()
    for top, dirs, files in os.walk(path):
        dirs.sort()
        for name in sorted(files):
            full = os.path.join(top, name)
            h.update(f"{os.path.relpath(full, path)}\0{blob_hash(full)}\n".encode("utf-8", "surrogateescape"))
    return h.hexdigest()


def config_hash(root):
    return blob_hash(os.path.join(str(root), CONFIG_FILE))


# ---- date and interpreter ----

def _nth_sunday(year, month, n):
    first = datetime.date(year, month, 1)
    return first + datetime.timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))


def pacific_date(now=None):
    """Today's date in US Pacific time, from a UTC instant. US rule since 2007: daylight time from the second
    Sunday of March, 2:00 local, to the first Sunday of November, 2:00 local. Computed, not read from tzdata,
    which Windows Pythons often lack."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    utc = now.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    dst_on = datetime.datetime.combine(_nth_sunday(utc.year, 3, 2), datetime.time(10))    # 2:00 PST
    dst_off = datetime.datetime.combine(_nth_sunday(utc.year, 11, 1), datetime.time(9))   # 2:00 PDT
    offset = 7 if dst_on <= utc < dst_off else 8
    return (utc - datetime.timedelta(hours=offset)).date().isoformat()


def interpreter_fingerprint():
    """Python version, executable and every installed distribution's name and version, hashed once."""
    global _interp
    if _interp is None:
        from importlib import metadata
        dists = sorted({f"{d.metadata['Name']}=={d.version}" for d in metadata.distributions()
                        if d.metadata["Name"]})
        text = "\n".join([sys.version, sys.executable, *dists])
        _interp = hashlib.sha1(text.encode("utf-8", "surrogateescape")).hexdigest()
    return _interp


# ---- the unit key ----

def _env_lookup(environ, name):
    value = environ.get(name)
    if value is None and os.name == "nt":
        value = environ.get(name.upper())
    return value


def unit_key(unit, args, environ, repo_env=(), config="", date=None, interp=None):
    """The key of one unit: selection, repo config, fixed env, date, interpreter. Inputs are matched apart."""
    fixed = {name: _env_lookup(environ, name) for name in (*FIXED_ENV, *repo_env)}
    body = {"v": VERSION, "unit": unit, "args": list(args), "config": config, "env": fixed,
            "date": date or pacific_date(), "interp": interp or interpreter_fingerprint()}
    return hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()


# ---- re-hash and match ----

def rel(path, root):
    """`path` relative to `root` with `/`, or absolute when it is outside."""
    path = os.path.abspath(str(path))
    root = os.path.abspath(str(root))
    try:
        inside = os.path.commonpath([os.path.normcase(path), os.path.normcase(root)]) == os.path.normcase(root)
    except ValueError:      # another drive
        inside = False
    return os.path.relpath(path, root).replace(os.sep, "/") if inside else path


def resolve(path, root):
    return path if os.path.isabs(path) else os.path.join(str(root), *path.split("/"))


def rehash(inputs, root):
    """The same inputs, hashed as they are now under `root`. Env values are not re-read here."""
    return {
        "files": {p: blob_hash(resolve(p, root)) for p in inputs.get("files", {})},
        "dirs": {p: dir_hash(resolve(p, root)) for p in inputs.get("dirs", {})},
        "pydirs": {p: dir_hash(resolve(p, root), importable=True) for p in inputs.get("pydirs", {})},
        "trees": {p: tree_hash(resolve(p, root)) for p in inputs.get("trees", {})},
    }


def matches(manifest, root, environ=None):
    """True when every input of `manifest` hashes the same under `root` and every env var it read is unchanged."""
    environ = os.environ if environ is None else environ
    inputs = manifest.get("inputs", {})
    now = rehash(inputs, root)
    for kind, hashes in now.items():
        if hashes != inputs.get(kind, {}):
            return False
    return all(_env_lookup(environ, name) == value for name, value in inputs.get("env", {}).items())


def cacheable(manifest):
    """Only a pass with no never-cache flag and every audit event present may be served (SPEC 9)."""
    return (manifest.get("outcome") == "passed" and manifest.get("flags") == []
            and manifest.get("missing_events") == [])
