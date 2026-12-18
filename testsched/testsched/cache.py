"""The test result cache (SPEC 9): store passes, serve hits, keep never-cached units out, verify, catch lies.

Layout under `<LOADGATE_HOME>/tests/`:
    cache/<repo id>/<unit hash>/unit.json        {"unit": name}
    cache/<repo id>/<unit hash>/results/*.json   passing manifests, `<pacific date>-<ts us>-<key12>.json`
    cache/<repo id>/<unit hash>/never.json       the newest flagged manifest: `never` while its inputs match
    cache/<repo id>/<unit hash>/history.jsonl    {ts, ident, outcome} for 14 days: the flaky check
    cache/<repo id>/stats.json                   hits, misses, verified_hits, lies, seen (sha:unit verified)
    cache.off                                    the kill switch, {"reason", "ts"}; removed by hand only

Only passes are stored; a failure writes no result and drops any pass on the same manifest (SPEC 1.3).
A manifest's `ident` is everything but the date and fixed env: the same test on the same inputs.
"""
import contextlib
import functools
import hashlib
import json
import os
import shutil
import time
import xml.etree.ElementTree as ET

from loadgate import classes, state

from . import keys

LAND_AFTER = 500            # verified hits before a land reads the cache (Owner, 2026-10-07)
NEWEST = 8                  # manifests per unit re-hashed on a lookup
FLAKY_S = 14 * 86400        # failed then passed on one manifest within this window: flaky
CAP_GB = 2.0                # LRU cap of tests/cache (SPEC 8)
SEEN_KEEP = 5000


# ---- paths ----

def root_dir():
    return state.home() / "tests" / "cache"


def off_path():
    return state.home() / "tests" / "cache.off"


@functools.lru_cache(maxsize=64)
def _repo_id(path):
    return state.repo_id(path)


def repo_dir(repo):
    return root_dir() / _repo_id(os.path.abspath(str(repo)))


def unit_dir(repo, unit):
    return repo_dir(repo) / hashlib.sha1(unit.encode("utf-8")).hexdigest()[:16]


def ident(m):
    """The same unit, args, config, interpreter and inputs, whatever the day."""
    body = {k: m.get(k) for k in ("unit", "args", "config", "interp", "repo_env", "inputs")}
    return hashlib.sha1(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()


# ---- the kill switch ----

def off(reason):
    state.atomic_write(off_path(), {"reason": reason, "ts": time.time()})
    state.event("cache-off", reason=reason)


def on():
    with contextlib.suppress(FileNotFoundError):
        os.remove(off_path())


def off_reason():
    """The reason the cache is off, or None. An unreadable switch is still off."""
    if not off_path().exists():
        return None
    rec = state.read_json(off_path())
    return (rec or {}).get("reason") or "off (unreadable switch)"


# ---- history and flakiness ----

def _history(d, now):
    try:
        lines = (d / "history.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    rows = []
    for line in lines:
        with contextlib.suppress(ValueError):
            rows.append(json.loads(line))
    return [r for r in rows if now - r.get("ts", 0) <= FLAKY_S]


def _flaky(rows):
    failed = set()
    for r in sorted(rows, key=lambda r: r.get("ts", 0)):
        if r.get("outcome") == "failed":
            failed.add(r.get("ident"))
        elif r.get("outcome") == "passed" and r.get("ident") in failed:
            return True
    return False


def _results(d):
    return sorted((d / "results").glob("*.json"), reverse=True)


def _drop(d, which=None):
    """Remove stored passes: those of manifest `which`, or all."""
    for f in _results(d):
        if which is None or (state.read_json(f) or {}).get("ident") == which:
            with contextlib.suppress(OSError):
                os.remove(f)


# ---- put, lookup, verdict ----

def put(repo, m, now=None):
    """Record one unit's manifest. Returns "stored", "failed", "flagged", "flaky" or "off"."""
    if off_reason() is not None:
        return "off"
    now = time.time() if now is None else now
    d, which = unit_dir(repo, m["unit"]), ident(m)
    with state.lock():
        if not (d / "unit.json").exists():
            state.atomic_write(d / "unit.json", {"unit": m["unit"]})
        rows = _history(d, now) + [{"ts": now, "ident": which, "outcome": m.get("outcome")}]
        state.atomic_write(d / "history.jsonl", "".join(json.dumps(r) + "\n" for r in rows))
        if m.get("flags") or m.get("missing_events"):
            state.atomic_write(d / "never.json", m)
        if m.get("outcome") != "passed":
            _drop(d, which)
            return "failed"
        if _flaky(rows):
            _drop(d)
            return "flaky"
        if not keys.cacheable(m):
            return "flagged"
        with contextlib.suppress(FileNotFoundError):
            os.remove(d / "never.json")
        name = f"{m['date']}-{int(now * 1e6):020d}-{m['key'][:12]}.json"
        state.atomic_write(d / "results" / name, {**m, "ident": which})
    return "stored"


def lookup(repo, unit, key, root, environ=None, today=None):
    """A stored pass of `unit` from today whose inputs hash the same under `root`, among its newest 8, or
    None. `key` None matches any key (verify asks about inputs, not selection)."""
    today = today or keys.pacific_date()
    for f in _results(unit_dir(repo, unit))[:NEWEST]:
        m = state.read_json(f)
        if not m or m.get("date") != today or (key is not None and m.get("key") != key):
            continue
        if keys.cacheable(m) and keys.matches(m, root, environ):
            with contextlib.suppress(OSError):
                os.utime(f)         # LRU
            return m
    return None


def verdict(repo, unit, key, root, environ=None, now=None, today=None):
    """"hit", "miss" or "never" (flaky, or flagged on inputs that still match). Off: every unit is a miss."""
    if off_reason() is not None:
        return "miss"
    now = time.time() if now is None else now
    d = unit_dir(repo, unit)
    if _flaky(_history(d, now)):
        return "never"
    flagged = state.read_json(d / "never.json")
    if flagged is not None and keys.matches(flagged, root, environ):
        return "never"
    return "hit" if lookup(repo, unit, key, root, environ, today) else "miss"


# ---- stats and the land gate ----

def _stats_path(repo):
    return repo_dir(repo) / "stats.json"


def _read_stats(repo):
    s = state.read_json(_stats_path(repo)) or {}
    return {"hits": s.get("hits", 0), "misses": s.get("misses", 0), "verified_hits": s.get("verified_hits", 0),
            "lies": s.get("lies", 0), "seen": list(s.get("seen", []))}


def count(repo, hits=0, misses=0):
    with state.lock():
        s = _read_stats(repo)
        s["hits"] += hits
        s["misses"] += misses
        state.atomic_write(_stats_path(repo), s)


def land_after():
    return int(classes.load_config().get("cache_land_after", LAND_AFTER))


def land_reads(repo, after=None):
    """True once `after` (config `cache_land_after`, else 500) verified hits are in with 0 lies."""
    s = _read_stats(repo)
    return s["lies"] == 0 and s["verified_hits"] >= (land_after() if after is None else after)


def stats(repo):
    s = _read_stats(repo)
    files = list(repo_dir(repo).glob("*/results/*.json"))
    return {"hits": s["hits"], "misses": s["misses"], "verified_hits": s["verified_hits"], "lies": s["lies"],
            "results": len(files), "bytes": sum(f.stat().st_size for f in files), "off": off_reason(),
            "land_reads": land_reads(repo)}


def purge(repo):
    """Remove every stored result and history of the repo. The counters (and so its lies) stay."""
    for d in repo_dir(repo).glob("*"):
        if d.is_dir():
            shutil.rmtree(d, ignore_errors=True)


def trim(today=None, cap_gb=None):
    """Drop results from before today (Pacific), then the least recently used past the cap."""
    today = today or keys.pacific_date()
    cap = float(cap_gb if cap_gb is not None else classes.load_config().get("cache_cap_gb", CAP_GB))
    kept = []
    for f in root_dir().glob("*/*/results/*.json"):
        if f.name[:10] < today:
            with contextlib.suppress(OSError):
                os.remove(f)
            continue
        with contextlib.suppress(OSError):
            st = f.stat()
            kept.append((st.st_mtime, st.st_size, f))
    total = sum(size for _, size, _ in kept)
    for _, size, f in sorted(kept, key=lambda row: row[0]):
        if total <= cap * 1024 ** 3:
            break
        with contextlib.suppress(OSError):
            os.remove(f)
            total -= size


# ---- verify ----

def _units(repo):
    for f in sorted(repo_dir(repo).glob("*/unit.json")):
        rec = state.read_json(f)
        if rec and rec.get("unit"):
            yield rec["unit"]


def outcome_of(results, unit):
    """A chunk unit `file#n` answers for its file."""
    return results.get(unit) or results.get(unit.split("#", 1)[0])


def verify(repo, results, root=None, sha=None, environ=None, today=None):
    """Check a run that did not read the cache against it. `results` is {unit or file: "passed"|"failed"} or
    a junit XML path. A failure where a cached pass on the same inputs exists is a lie: the cache goes off,
    a `lie` event is written and the lying passes are dropped. A pass there is a verified hit, once per sha."""
    if isinstance(results, (str, os.PathLike)):
        results = parse_junit(results, root or repo)
    root = root or repo
    lies, verified = [], []
    for unit in _units(repo):
        outcome = outcome_of(results, unit)
        if outcome in ("passed", "failed") and lookup(repo, unit, None, root, environ, today) is not None:
            (lies if outcome == "failed" else verified).append(unit)
    with state.lock():
        s = _read_stats(repo)
        seen = set(s["seen"])
        fresh = [u for u in verified if sha is None or f"{sha}:{u}" not in seen]
        s["verified_hits"] += len(fresh)
        s["seen"] = (s["seen"] + [f"{sha}:{u}" for u in fresh if sha is not None])[-SEEN_KEEP:]
        s["lies"] += len(lies)
        state.atomic_write(_stats_path(repo), s)
    if lies:
        for unit in lies:
            _drop(unit_dir(repo, unit))
        off(f"lie: {', '.join(lies)} failed at {sha} with a cached pass")
        state.event("lie", repo=_repo_id(os.path.abspath(str(repo))), sha=sha, units=lies)
    return {"lies": lies, "verified": verified}


def _file_of(classname, root):
    parts = [p for p in classname.split(".") if p]
    if root is not None:
        for i in range(len(parts), 0, -1):
            cand = "/".join(parts[:i]) + ".py"
            if os.path.isfile(os.path.join(str(root), *cand.split("/"))):
                return cand
    while len(parts) > 1 and parts[-1][:1].isupper():
        parts.pop()             # pytest's classname ends with the test class
    return "/".join(parts) + ".py"


def parse_junit(path, root=None):
    """{test file: "failed" when any case failed or errored, else "passed"} from a junit XML report."""
    out = {}
    for case in ET.parse(str(path)).iter("testcase"):
        f = (case.get("file") or _file_of(case.get("classname", ""), root)).replace("\\", "/")
        if case.find("failure") is not None or case.find("error") is not None:
            out[f] = "failed"
        else:
            out.setdefault(f, "passed")
    return out
