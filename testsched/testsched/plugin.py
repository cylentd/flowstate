"""pytest plugin, `-p testsched.plugin`: records one unit's inputs and writes its manifest (SPEC 9 "Key").

The recorder is installed before the initial conftests and the test modules are imported, so a file read
at import, by a module-level cache, is recorded. One unit runs per fresh pytest process (SPEC 9 "Unit").
Options: `--testsched-manifest PATH` writes the manifest (keys.py has its shape); `--testsched-unit NAME`
names the unit (default: the file arguments). `LOADGATE=off` (or an alias) leaves pytest untouched.
"""
import fnmatch
import json
import os

import pytest

from . import keys, trace

NEVER_MARKS = {"browser", "e2e", "network", "live", "flaky", "no_cache"}
CONFIG_NAMES = ("pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg", "conftest.py")
OWN_OPTIONS = ("--testsched-manifest", "--testsched-unit")
LIFTABLE = {"subprocess", "opaque"}

_rec = None
_state = {"failed": False, "marked": False, "tests": []}


def _enabled():
    try:
        from loadgate import state
        return state.enabled()
    except ImportError:
        off = {"off", "0", "false", "no"}
        return not any(os.environ.get(k, "").strip().lower() in off for k in ("LOADGATE", "TESTSCHED", "TW_SLOTS"))


def pytest_addoption(parser):
    group = parser.getgroup("testsched")
    group.addoption("--testsched-manifest", default=None, help="write this unit's cache manifest to PATH")
    group.addoption("--testsched-unit", default=None, help="the unit's name in the manifest")


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(early_config, parser, args):
    global _rec
    if _rec is None and _enabled():
        _rec = trace.Recorder(root=str(early_config.rootpath))
        _rec.install()


def _phase():
    if _rec is not None:
        _rec.phase(True)
    try:
        return (yield)
    finally:
        if _rec is not None:
            _rec.phase(False)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    return (yield from _phase())


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    return (yield from _phase())


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item, nextitem):
    return (yield from _phase())


def pytest_collection_finish(session):
    if _rec is None:
        return
    config = session.config
    root = str(config.rootpath)
    files = sorted({str(item.path) for item in session.items})
    _state["tests"] = [keys.rel(f, root) for f in files]
    if any(m.name in NEVER_MARKS for item in session.items for m in item.iter_markers()):
        _state["marked"] = True
    for path in _config_candidates(config, files):
        _rec.note(path)


def _config_candidates(config, test_files):
    """Files pytest finds by existence checks, which raise no audit event: ini files and conftests on the
    way from the root to each test file, recorded as hashes or `absent`."""
    root = str(config.rootpath)
    paths = {str(config.inipath)} if config.inipath else set()
    dirs = {root}
    for f in test_files:
        d = os.path.dirname(f)
        while keys.rel(d, root) != d and d not in dirs:
            dirs.add(d)
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
    if not config.inipath:          # rootdir came from a search upward; a new ini above would move it
        d = root
        while os.path.dirname(d) != d:
            d = os.path.dirname(d)
            dirs.add(d)
    for d in dirs:
        paths.update(os.path.join(d, name) for name in CONFIG_NAMES)
    return sorted(paths)


def pytest_runtest_logreport(report):
    if report.failed:
        _state["failed"] = True


def _xdist_role(config):
    """"worker", "controller" or None. Under xdist the tests run in worker processes this recorder never
    sees, so a controller's manifest misses their reads; a worker's own manifest would race it."""
    if hasattr(config, "workerinput"):
        return "worker"
    dist = getattr(config.option, "dist", "no")
    if config.pluginmanager.has_plugin("dsession") or (dist or "no") != "no":
        return "controller"
    return None


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    if _rec is None or not _rec.active:
        return
    _rec.scan_modules()
    _rec.stop()
    out = session.config.getoption("--testsched-manifest")
    if out and _xdist_role(session.config) != "worker":
        manifest = build_manifest(session.config, _rec.snapshot(), exitstatus)
        tmp = out + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=1, sort_keys=True)
        os.replace(tmp, out)


# ---- the manifest ----

def _read_conf(root):
    """The `.testsched.json` keys the key needs. Unreadable config fails closed."""
    try:
        with open(os.path.join(root, keys.CONFIG_FILE), encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {"env": [], "never_cache": [], "declared": {}}, []
    except (OSError, ValueError):
        return {"env": [], "never_cache": [], "declared": {}}, ["config-unreadable"]
    conf = {"env": list(data.get("env") or []), "never_cache": list(data.get("never_cache") or []),
            "declared": dict(data.get("declared") or {})}
    return conf, []


def _selection_args(config):
    """The invocation args that select the unit, without this plugin's own options."""
    out, skip = [], False
    for arg in config.invocation_params.args:
        if skip:
            skip = False
        elif arg in OWN_OPTIONS:
            skip = True
        elif not arg.startswith(tuple(o + "=" for o in OWN_OPTIONS)):
            out.append(str(arg))
    return out


def _excluded_dirs(config):
    """Dirs whose contents the run makes: pytest's basetemp (and its pytest-of-<user> parent), the cache dir."""
    dirs = [os.path.join(str(config.rootpath), ".pytest_cache")]
    factory = getattr(config, "_tmp_path_factory", None)
    base = getattr(factory, "_basetemp", None) or config.option.basetemp
    if base:
        base = os.path.abspath(str(base))
        dirs.append(base)
        if os.path.basename(os.path.dirname(base)).startswith("pytest-of-"):
            dirs.append(os.path.dirname(base))
    cache = getattr(config, "cache", None)
    if cache is not None and getattr(cache, "_cachedir", None):
        dirs.append(str(cache._cachedir))
    return tuple(os.path.normcase(os.path.abspath(d)) + os.sep for d in dirs)


def _keep(paths, root, excluded):
    return {keys.rel(p, root): h for p, h in sorted(paths.items())
            if not (p + os.sep).startswith(excluded)}


def _lift_declared(conf, tests, flags, root):
    """A repo may lift subprocess/opaque for a glob by declaring the trees the child reads (SPEC 9)."""
    for glob, trees in conf["declared"].items():
        if tests and all(fnmatch.fnmatch(t, glob) for t in tests):
            return flags - LIFTABLE, {t: keys.tree_hash(keys.resolve(t, root)) for t in trees}
    return flags, {}


def build_manifest(config, snap, exitstatus):
    root = str(config.rootpath)
    conf, conf_missing = _read_conf(root)
    excluded = _excluded_dirs(config)
    tests = _state["tests"]
    unit = config.getoption("--testsched-unit") or " ".join(tests)
    flags = set(snap["flags"])
    if _state["marked"] or any(fnmatch.fnmatch(t, g) for t in tests for g in conf["never_cache"]):
        flags.add("marked")
    flags, trees = _lift_declared(conf, tests, flags, root)
    args = _selection_args(config)
    date, interp, config_hash = keys.pacific_date(), keys.interpreter_fingerprint(), keys.config_hash(root)
    passed = exitstatus == 0 and not _state["failed"]
    xdist = ["xdist"] if _xdist_role(config) else []      # fails closed: never cacheable
    return {
        "version": keys.VERSION, "unit": unit, "args": args, "config": config_hash, "repo_env": conf["env"],
        "date": date, "interp": interp,
        "key": keys.unit_key(unit, args, os.environ, conf["env"], config_hash, date, interp),
        "outcome": "passed" if passed else "failed",
        "flags": sorted(flags),
        "missing_events": sorted(set(snap["missing_events"]) | set(conf_missing) | set(xdist)),
        "inputs": {
            "files": _keep(snap["files"], root, excluded),
            "dirs": _keep(snap["dirs"], root, excluded),
            "pydirs": _keep(snap["pydirs"], root, excluded),
            "trees": trees,
            "env": dict(sorted(snap["env"].items())),
        },
    }
