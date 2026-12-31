"""ts.py: the testsched CLI (SPEC 13). run, cache, land, batch-land, queue, coalesce, build.

Every command takes --dry-run and prints one line per decision. Exit codes follow the call underneath:
run 0/1, land and batch-land 0 all / 10 some / 1 none / 2 queue timeout, usage 2.
Reach: `python ~/.agents/testsched/ts.py ...`. Tests inject a fake machine through `main(argv, lg=...)`."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from testsched import approval, batch, build, cache, coalesce, queue, repoconf, runner  # noqa: E402

_SKIP_DIRS = {"node_modules", "__pycache__"}


# ---- repo discovery ----

def _git(*args, cwd=None):
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def _toplevel():
    """The working tree the caller stands in (a worktree's own root), else the current directory."""
    return os.path.normpath(_git("rev-parse", "--show-toplevel") or os.getcwd())


def _main_checkout():
    """The repo's main checkout, even from inside a worktree."""
    common = _git("rev-parse", "--path-format=absolute", "--git-common-dir")
    return os.path.normpath(os.path.dirname(common)) if common else _toplevel()


def _testpaths(root):
    """pytest's `testpaths` for the repo at root, read from the first file pytest itself would use; [] when unset.
    Without it a test_*.py script outside tests/ (sample-api model/clients/test_espn_parse.py) became a failing unit."""
    import configparser
    import tomllib
    ini = [("pytest.ini", "pytest"), ("pyproject.toml", None), ("tox.ini", "pytest"), ("setup.cfg", "tool:pytest")]
    for name, section in ini:
        path = os.path.join(root, name)
        if not os.path.isfile(path):
            continue
        if section is None:
            with open(path, "rb") as f:
                opts = tomllib.load(f).get("tool", {}).get("pytest", {}).get("ini_options")
            if opts is None:
                continue
            paths = opts.get("testpaths", [])
            return [paths] if isinstance(paths, str) else list(paths)
        cp = configparser.ConfigParser(interpolation=None)
        cp.read(path, encoding="utf-8")
        if cp.has_section(section):
            return cp.get(section, "testpaths", fallback="").split()
        if name == "pytest.ini":
            return []
    return []


def _test_files(root):
    found = []
    tops = [os.path.join(root, p) for p in _testpaths(root)] or [root]
    for base, dirs, names in (w for top in tops for w in os.walk(top)):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in _SKIP_DIRS]
        for n in names:
            if n.endswith(".py") and (n.startswith("test_") or n.endswith("_test.py")):
                found.append(os.path.relpath(os.path.join(base, n), root).replace("\\", "/"))
    return sorted(found)


def _rest(a):
    """The words after `--` (argparse leaves the `--` in a REMAINDER)."""
    return a.rest[1:] if a.rest[:1] == ["--"] else a.rest


# ---- parser ----

def _repo_flag(p, main=False):
    p.add_argument("--repo", help="repo root (default: " + ("the main checkout)" if main else "this working tree)"))


def _dry(p):
    p.add_argument("--dry-run", action="store_true", help="print what would happen; change nothing")


def _add_run(sub):
    r = sub.add_parser("run", help="run tests through the cache")
    r.add_argument("--kind", default="dev", choices=runner.KINDS)
    _repo_flag(r)
    r.add_argument("--files", nargs="+", help="test files, one cached unit each (default: every test file)")
    r.add_argument("--browser", action="store_true", help="the run drives a browser")
    _dry(r)
    r.add_argument("rest", nargs=argparse.REMAINDER, help="-- pytest args")


def _add_cache(sub):
    c = sub.add_parser("cache", help="plan, stats, purge, off, on, verify").add_subparsers(dest="sub", required=True)
    p = c.add_parser("plan", help="hits, misses and never-cached units, without running")
    p.add_argument("--kind", default="dev", choices=runner.KINDS)
    _repo_flag(p)
    p.add_argument("--files", nargs="+")
    _dry(p)
    p.add_argument("rest", nargs=argparse.REMAINDER, help="-- pytest args")
    for name, text in (("stats", "counters and size"), ("purge", "remove every stored result")):
        s = c.add_parser(name, help=text)
        _repo_flag(s)
        _dry(s)
    for name, text in (("off", "stop serving hits"), ("on", "serve hits again")):
        s = c.add_parser(name, help=text)
        s.add_argument("--reason", default="manual")
        _dry(s)
    v = c.add_parser("verify", help="check a run that skipped the cache against it")
    _repo_flag(v)
    v.add_argument("--sha", required=True)
    v.add_argument("--results", required=True, help="junit XML of that run")
    _dry(v)


def _add_land(sub):
    n = sub.add_parser("land", help="land the current branch (a batch of one)")
    _repo_flag(n, main=True)
    n.add_argument("--branch", help="default: the current branch")
    n.add_argument("--worktree", help="default: this working tree")
    n.add_argument("--yes", action="store_true", help="the diff may change what readers see")
    n.add_argument("--full", action="store_true", help="run test_full")
    n.add_argument("--json", action="store_true")
    _dry(n)
    b = sub.add_parser("batch-land", help="land up to 4 branches with one test run and one push")
    _repo_flag(b, main=True)
    b.add_argument("--branch", action="append", required=True, metavar="NAME:WORKTREE", help="in landing order")
    b.add_argument("--yes", action="append", default=[], metavar="BRANCH", help="allow this branch's diff")
    b.add_argument("--full", action="store_true")
    b.add_argument("--json", action="store_true")
    _dry(b)


def _add_jobs(sub):
    q = sub.add_parser("queue", help="the land queue: enter, exit").add_subparsers(dest="sub", required=True)
    e = q.add_parser("enter", help="join the queue; prints the ticket once it is yours")
    _repo_flag(e, main=True)
    e.add_argument("--label", default="land")
    e.add_argument("--pid", type=int, help="hold the place for this process (default: the caller)")
    e.add_argument("--timeout", type=float, default=20, help="minutes")
    _dry(e)
    x = q.add_parser("exit", help="leave the queue")
    x.add_argument("ticket")
    _dry(x)
    c = sub.add_parser("coalesce", help="one-at-a-time job: submit").add_subparsers(dest="sub", required=True)
    s = c.add_parser("submit", help="run argv for sha, or leave the sha pending behind a live run")
    _repo_flag(s, main=True)
    s.add_argument("--name", required=True)
    s.add_argument("--sha", required=True)
    _dry(s)
    s.add_argument("rest", nargs=argparse.REMAINDER, help="-- command ...")
    b = sub.add_parser("build", help="build cache: get, put, ensure").add_subparsers(dest="sub", required=True)
    for name, text in (("get", "restore outputs on a hit"), ("put", "build and store"),
                       ("ensure", "restore, or build and store")):
        s = b.add_parser(name, help=text)
        _repo_flag(s)
        s.add_argument("--source", action="append", default=[], help="a source dir or file (repeatable)")
        s.add_argument("--output", action="append", default=[], help="an output path (repeatable)")
        s.add_argument("--external", action="append", default=[], help="a path outside the repo it reads")
        _dry(s)


def _parser():
    p = argparse.ArgumentParser(prog="ts.py", description="testsched: cached tests, batch land, build cache")
    sub = p.add_subparsers(dest="cmd", required=True)
    _add_run(sub)
    _add_cache(sub)
    _add_land(sub)
    _add_jobs(sub)
    return p


# ---- run and cache ----

def _units(a, root):
    return a.files or _test_files(root)


def _run(a, lg):
    root = a.repo or _toplevel()
    res = runner.run(root, _units(a, root), _rest(a), a.kind, browser=a.browser, lg=lg, dry_run=a.dry_run)
    return res["exit"]


def _plan(a):
    root = a.repo or _toplevel()
    hits, misses, never = runner.plan(root, _units(a, root), _rest(a), a.kind)
    print(json.dumps({"hits": hits, "misses": misses, "never": never}))
    return 0


def _cache_admin(a):
    repo = (a.repo or _toplevel()) if hasattr(a, "repo") else None
    if a.dry_run:
        would = {"stats": "print the counters", "purge": f"purge {repo}", "off": "switch the cache off",
                 "on": "switch the cache on", "verify": f"verify {repo} against {getattr(a, 'results', '')}"}
        print(f"cache {a.sub}: would {would[a.sub]}")
        return 0
    if a.sub == "stats":
        print(json.dumps(cache.stats(repo)))
    elif a.sub == "purge":
        cache.purge(repo)
        print(f"cache purge: {repo} emptied")
    elif a.sub == "off":
        cache.off(a.reason)
        print(f"cache off: {a.reason}")
    elif a.sub == "on":
        cache.on()
        print("cache on")
    else:
        print(json.dumps(cache.verify(repo, a.results, sha=a.sha)))
    return 0


def _cache(a, lg):
    return _plan(a) if a.sub == "plan" else _cache_admin(a)


# ---- land ----

def _say_result(res, as_json):
    if as_json:
        print(json.dumps(res))
        return
    for x in res.get("landed", []):
        print(f"landed {x['branch']} {x['sha']}")
    for x in res.get("ejected", []):
        print(f"ejected {x['branch']}: {x.get('reason', '')}")
    for name in res.get("requeue", []):
        print(f"requeue {name}")


def _timed_batch(repo, branches, a, yes, lg, approved):
    """Give a direct invocation the same timing owner as the repository's land script."""
    worktree = Path(branches[-1][1])
    if a.dry_run or os.environ.get("AGENT_LAND_RUN") or not batch.LAND_TIMER.is_file():
        return batch.land(repo, branches, full=a.full, dry_run=a.dry_run, yes=yes, lg=lg, approved=approved)

    sys.path.insert(0, str(batch.LAND_TIMER.parent))
    try:
        import land_run
    finally:
        sys.path.pop(0)

    outcome = land_run.FAILED
    with land_run.recording(worktree) as path:
        try:
            land_run.mark(path, "testsched")
            result = batch.land(repo, branches, full=a.full, yes=yes, lg=lg, approved=approved)
            if result["landed"]:
                outcome = land_run.OK
            return result
        except KeyboardInterrupt:
            outcome = land_run.KILLED
            raise
        finally:
            land_run.finish(path, outcome)


def _land_all(a, branches, yes, lg, approved=None):
    repo = a.repo or _main_checkout()
    if a.dry_run:
        print(f"land: would land {', '.join(b for b, _ in branches)} from {repo}")
    res = _timed_batch(repo, branches, a, yes, lg, approved)
    _say_result(res, a.json)
    return res.get("exit", 0)


def _refuse_pin(reason):
    print(f"land: {reason}", file=sys.stderr)
    return 2


def _land(a, lg):
    try:
        approved = approval.take_env()
    except ValueError as exc:
        return _refuse_pin(exc)
    wt = a.worktree or _toplevel()
    name = a.branch or _git("rev-parse", "--abbrev-ref", "HEAD", cwd=wt)
    try:
        approval.require_single(approved, [name], "main")
    except ValueError as exc:
        return _refuse_pin(exc)
    return _land_all(a, [(name, wt)], bool(a.yes), lg, approved)


def _batch_land(a, lg):
    if approval.HEAD_ENV in os.environ or approval.BASE_ENV in os.environ:
        return _refuse_pin("batch-land does not support an approved pair; use land")
    pairs = [x.partition(":") for x in a.branch]
    if any(not name or not sep or not wt for name, sep, wt in pairs):
        _parser().error("--branch takes NAME:WORKTREE")
    return _land_all(a, [(name, wt) for name, _, wt in pairs], set(a.yes) or False, lg)


# ---- queue, coalesce ----

def _queue(a, lg):
    if a.sub == "exit":
        print(f"queue: would leave {a.ticket}" if a.dry_run else f"queue: left {a.ticket}")
        if not a.dry_run:
            queue.leave(a.ticket)
        return 0
    repo = a.repo or _main_checkout()
    if a.dry_run:
        print(f"queue: would enter for {repo} as {a.label!r}")
        return 0
    try:
        ticket = queue.enter(repo, a.label, a.timeout, a.pid or os.getppid())
    except TimeoutError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(ticket)
    return 0


def _coalesce(a, lg):
    argv = _rest(a)
    if not argv:
        _parser().error("coalesce submit: no command after --")
    repo = a.repo or _main_checkout()
    if a.dry_run:
        print(f"coalesce {a.name}: would submit {a.sha} and run {' '.join(argv)}")
        return 0
    try:
        got = coalesce.submit(repo, a.name, a.sha, work=lambda sha: subprocess.run(
            [x.replace("{sha}", sha) for x in argv], cwd=repo))
    except TimeoutError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(got)
    return 0


# ---- build ----

def _spec(a, repo):
    conf = repoconf.load(repo)
    return build.BuildSpec.from_conf(conf, a.source, a.output, a.external)


def _build(a, lg):
    repo = a.repo or _toplevel()
    if a.dry_run:
        print(f"build {a.sub}: would {a.sub} {len(a.output)} output(s) for {repo}")
        return 0
    try:
        spec = _spec(a, repo)
        if a.sub == "get":
            hit = build.get(repo, spec)
            print("hit" if hit else "miss")
            return 0 if hit else 1
        if a.sub == "put":
            refused = build.put(repo, spec)
            print("refused: " + "; ".join(refused) if refused else "stored")
            return 1 if refused else 0
        print(build.ensure(repo, spec))
        return 0
    except (repoconf.ConfigError, OSError) as exc:
        print(f"build {a.sub}: {exc}", file=sys.stderr)
        return 2
    except build.BuildFailed as exc:
        print(f"build {a.sub}: {exc}", file=sys.stderr)
        return 1


_COMMANDS = {"run": _run, "cache": _cache, "land": _land, "batch-land": _batch_land, "queue": _queue,
             "coalesce": _coalesce, "build": _build}


def main(argv=None, lg=None):
    a = _parser().parse_args(argv)
    return _COMMANDS[a.cmd](a, lg)


if __name__ == "__main__":
    sys.exit(main())
