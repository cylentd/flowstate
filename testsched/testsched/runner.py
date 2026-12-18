"""The cache-aware test runner (SPEC 9 "Unit", "Who reads it"; SPEC 13 "Run tests with the cache", "Plan only").

A unit is a test file, or a named selection such as one chunk of a big file (`file#n`). Each cacheable unit
the cache cannot serve runs alone in a fresh `pytest -p testsched.plugin` process and its manifest goes to
cache.put. Units the cache cannot judge (`never`) run together in one plain pytest run (xdist when present)
with the workers left over. The run's workers come from one loadgate floor-mode claim of its class, RAM per
worker included, and every child runs at that class's OS priority.

| kind     | reads the cache                       | writes it |
|----------|---------------------------------------|-----------|
| dev      | yes                                   | yes       |
| land     | once 500 verified hits, 0 lies        | yes       |
| postland | never: one plain run                  | no        |
"""
import concurrent.futures
import importlib.util
import os
import subprocess
import sys
import typing
import uuid

from loadgate import admit, capacity, classes, ledger, live, state

from . import cache, keys, runcost

CODE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # holds loadgate/ and testsched/
KINDS = ("dev", "land", "postland")
FULL_ENV = "TESTSCHED_FULL"     # set on a `--full` land's branch checks, so a check that selects runs everything
PLUGIN = ["-p", "testsched.plugin"]
QUIET = ["-p", "no:cacheprovider"]
PRIORITY_NT = {"land": 0x20, "dev": 0x4000, "postland": 0x40}     # NORMAL, BELOW_NORMAL, IDLE (SPEC 4)
NICE = {"land": 0, "dev": 5, "postland": 19}
TAIL = 40


class Unit(typing.NamedTuple):
    name: str
    select: list


def as_unit(u):
    """A file path, a (name, select) pair, a {"name", "select"} dict or a Unit."""
    if isinstance(u, Unit):
        return u
    if isinstance(u, str):
        return Unit(u, [u])
    if isinstance(u, dict):
        return Unit(u["name"], list(u["select"]))
    name, select = u
    return Unit(name, list(select))


def child_env(environ=None):
    """The children's environment: `environ` with this package's folder first on PYTHONPATH."""
    env = dict(os.environ if environ is None else environ)
    rest = [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p and p != CODE]
    env["PYTHONPATH"] = os.pathsep.join([CODE, *rest])
    return env


def _serial():
    """`-n 0` when xdist is installed: an own-process unit must run its tests in the recorded process, not
    in workers the plugin never sees. Last on the line, it overrides `-n` in args and in addopts, where
    `-p no:xdist` would make addopts' `-n` an unknown argument (sample-api's pytest.ini has `-n 8`)."""
    return ["-n", "0"] if importlib.util.find_spec("xdist") else []


def selection(unit, args):
    """The pytest args of one cached unit; the plugin keys on exactly these."""
    return [*PLUGIN, *QUIET, *unit.select, *args, *_serial()]


def _repo_env(root):
    conf = state.read_json(os.path.join(str(root), keys.CONFIG_FILE))
    return list(conf.get("env") or []) if isinstance(conf, dict) else []


def unit_key(root, unit, args, env):
    """The key the plugin will write for this unit run with `args` in `env`."""
    return keys.unit_key(unit.name, selection(unit, args), env, _repo_env(root), keys.config_hash(root))


def _reads(kind, env):
    """True when this run goes through the cache at all (one process per cacheable unit)."""
    return kind != "postland" and state.enabled(env) and cache.off_reason() is None


def plan(repo, units, args=(), kind="dev", root=None, environ=None):
    """(hits, misses, never), unit names in the given order. Postland, LOADGATE=off and cache.off: all misses.
    A land run treats hits as misses until the land gate is open."""
    root, args, env = str(root or repo), list(args), child_env(environ)
    units = [as_unit(u) for u in units]
    if not _reads(kind, env):
        return [], [u.name for u in units], []
    out = {"hit": [], "miss": [], "never": []}
    for u in units:
        out[cache.verdict(repo, u.name, unit_key(root, u, args, env), root, env)].append(u.name)
    if kind == "land" and not cache.land_reads(repo):
        served = set(out["hit"]) | set(out["miss"])
        return [], [u.name for u in units if u.name in served], out["never"]
    return out["hit"], out["miss"], out["never"]


# ---- child processes ----

def _priority(kind):
    if os.name == "nt":
        return {"creationflags": PRIORITY_NT[kind]}
    n = NICE[kind]
    return {"preexec_fn": (lambda: os.nice(n))} if n else {}


def _pytest(argv, root, env, kind):
    return subprocess.run([sys.executable, "-m", "pytest", *argv], cwd=str(root), env=env, capture_output=True,
                          text=True, errors="replace", **_priority(kind))


def _scratch(suffix):
    d = state.home() / "tests" / "tmp"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{os.getpid()}-{uuid.uuid4().hex}{suffix}"


def _run_unit(root, unit, args, env, kind):
    """(manifest or None, returncode, output) of one unit in its own process. A nonzero exit is a failure
    whatever the manifest says."""
    path = _scratch(".json")
    proc = _pytest([*selection(unit, args), "--testsched-manifest", str(path), "--testsched-unit", unit.name],
                   root, env, kind)
    m = state.read_json(path)
    if path.exists():
        os.remove(path)
    if m is not None and proc.returncode != 0:
        m["outcome"] = "failed"
    return m, proc.returncode, proc.stdout + proc.stderr


def run_unit(root, unit, args, environ=None, kind="dev"):
    """One unit in its own recorded process; its manifest, or None when the plugin wrote none."""
    return _run_unit(root, as_unit(unit), list(args), child_env(environ), kind)[0]


def _xdist(workers):
    return ["-n", str(workers)] if workers > 1 and importlib.util.find_spec("xdist") else []


# ---- workers from loadgate (shared with batch land) ----

def claim_workers(kind, label, browser=False, lg=None, **sizes):
    """(claim or None, workers): one floor-mode loadgate claim of `kind`, at least 1 worker.
    `lg` passes test doubles (cap, cfg, readers, today, now) to loadgate.admit.claim. `sizes` (`cpu`,
    `ram_per_worker`) replace the class's figures for a caller that knows its own workers."""
    claim = admit.claim(kind, browser_workers=browser, label=label, **sizes, **(lg or {}))
    return claim, (max(1, int(claim.granted["cpu"])) if claim else 1)


def preview_workers(kind, browser=False, lg=None):
    """(workers, fits) a claim of `kind` would get now, claiming nothing: for dry runs."""
    options = dict(lg or {})
    options["cap"] = options.get("cap") or capacity.read(persist=False)
    e = admit._env(**options)
    req = classes.request(kind, e.budget, e.cfg, browser_workers=browser)
    if not state.enabled():
        return max(1, req["cpu"]), {"ok": True, "waiting_on": []}
    checked_at = e.now()
    claims, waiters = ledger.active(checked_at)
    snap = live.snapshot(claims, e.readers)
    w = admit.World(e.cap, e.budget, e.cfg, snap, claims, waiters, checked_at)
    return max(1, int(admit.decide(kind, req, w)["granted"]["cpu"])), admit._fits(kind, req, w)


def runs_pytest(argv):
    """True when `argv` runs pytest (`python -m pytest`, `pytest`) in an interpreter that has xdist, so
    `-n` is understood. Any other command (a repo's own runner) claims its own workers."""
    names = {os.path.splitext(os.path.basename(a))[0] for a in argv[:3]}
    return "pytest" in names and importlib.util.find_spec("xdist") is not None


def with_workers(argv, workers):
    """`argv` with `-n <workers>` appended when it runs pytest. Appended last, it overrides an `-n` in
    pytest.ini addopts; 0 means serial."""
    return [*argv, "-n", str(workers)] if runs_pytest(argv) else list(argv)


def _run_plain(root, units, args, env, kind, workers):
    """One ordinary run of `units`: (failed unit names, output). Failures are placed by its junit report."""
    junit = _scratch(".xml")
    selects = [s for u in units for s in u.select]
    proc = _pytest([*QUIET, *_xdist(workers), "--junitxml", str(junit), *selects, *args], root, env, kind)
    try:
        results = cache.parse_junit(junit, root)
    except (OSError, SyntaxError):       # no report, or a broken one (ET.ParseError): blame every unit below
        results = {}
    finally:
        if junit.exists():
            os.remove(junit)
    failed = [u.name for u in units if cache.outcome_of(results, u.name) == "failed"]
    if proc.returncode != 0 and not failed:
        failed = [u.name for u in units]
    return failed, proc.stdout + proc.stderr


def _split(workers, n_own, has_plain):
    """(workers for own-process units, workers for the plain run)."""
    if not has_plain:
        return max(1, workers), 0
    if not n_own:
        return 0, max(1, workers)
    own = min(n_own, workers - 1) if workers > 1 else 1
    return own, max(1, workers - own)


def _execute(repo, root, own, plain, args, env, kind, workers):
    """Run `own` units one process each and `plain` units as one run: (failed names, {name: output}, tests
    pytest counted or None)."""
    own_w, plain_w = _split(workers, len(own), bool(plain))
    together = own_w + plain_w <= workers
    logs, failed, seen = {}, [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, own_w) + 1) as pool:
        later = None
        if plain and together:
            later = pool.submit(_run_plain, root, plain, args, env, kind, plain_w)
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, own_w)) as own_pool:
            done = list(own_pool.map(lambda u: _run_unit(root, u, args, env, kind), own))
        for u, (m, code, text) in zip(own, done):
            seen.append(runcost.count_tests(text))
            if m is not None:
                cache.put(repo, m)
            if code != 0:
                failed.append(u.name)
                logs[u.name] = text
        if plain and not together:
            later = pool.submit(_run_plain, root, plain, args, env, kind, max(1, workers))
        if later is not None:
            bad, text = later.result()
            failed += bad
            logs.update({name: text for name in bad})
            seen.append(runcost.count_tests(text))
    counted = [n for n in seen if n is not None]
    return failed, logs, (sum(counted) if counted else None)


# ---- the run ----

def _report(out, kind, hits, misses, never, workers=None):
    out(f"testsched {kind}: {len(hits)} hit, {len(misses)} miss, {len(never)} never"
        + (f", {workers} workers" if workers is not None else ""))


def run(repo, units, args=(), kind="dev", root=None, environ=None, browser=False, lg=None, dry_run=False,
        out=print, cpu=None):
    """Run `units` through the cache. Returns {kind, hits, misses, never, ran, failed, workers, exit}.
    `lg` passes test doubles (cap, cfg, readers, today, now) to loadgate.admit.claim.
    A dry run prints one line per unit and claims nothing. `cpu` bounds the caller's worker request."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}; one of {', '.join(KINDS)}")
    root, args, env = str(root or repo), list(args), child_env(environ)
    units = [as_unit(u) for u in units]
    hits, misses, never = plan(repo, units, args, kind, root, environ)
    result = {"kind": kind, "hits": hits, "misses": misses, "never": never, "ran": [], "failed": [],
              "workers": 0, "exit": 0}
    if dry_run:
        word = {**{n: "miss" for n in misses}, **{n: "never" for n in never}, **{n: "hit" for n in hits}}
        for u in units:
            out(f"testsched {kind} {u.name}: {word[u.name]}")
        return result
    sizes = {} if cpu is None else {"cpu": cpu}
    claim, workers = claim_workers(kind, f"testsched {kind} {os.path.basename(root)}", browser, lg, **sizes)
    result["workers"] = workers
    _report(out, kind, hits, misses, never, workers)
    reads = _reads(kind, env)
    by_name = {u.name: u for u in units}
    own = [by_name[n] for n in misses] if reads else []
    plain = [by_name[n] for n in never] if reads else [u for u in units if u.name not in hits]
    try:
        with runcost.Cost(kind, claim, f"testsched {kind} {os.path.basename(root)}", [sys.executable, "-m", "pytest"],
                          lg) as cost:
            failed, logs, cost.tests = _execute(repo, root, own, plain, args, env, kind, workers)
            cost.code = 1 if failed else 0
    finally:
        if claim:
            claim.release()
    if reads:
        cache.count(repo, hits=len(hits), misses=len(misses))
        cache.trim()
    for name in failed:
        out(f"FAILED {name}\n" + "\n".join(logs.get(name, "").splitlines()[-TAIL:]))
    ran = {u.name for u in own + plain}
    result.update(ran=[u.name for u in units if u.name in ran], failed=[u.name for u in units if u.name in failed],
                  exit=1 if failed else 0)
    return result
