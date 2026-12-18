#!/usr/bin/env python3
"""Mutation check on the code a branch changed: does a test fail when the behaviour breaks?

    mutate.py [--repo PATH] [--base origin/main] [--files F...] [--gate] [--json]
              [--floor PCT] [--target PCT] [--max-mutants N] [--max-total N] [--budget SECONDS]

One operator at a time, one mutant at a time: the mutated file is written in place, the tests that cover
it run, and the file is put back (a `finally`, SIGINT/SIGTERM/SIGBREAK and atexit all restore it, and the
sha256 is checked). A file edited under a running mutant is never overwritten: its original is saved beside
it as `<file>.mutate-orig` and the run exits 2. A hard kill cannot run a `finally`, so before the first
write a lock `<git-dir>/mutate.lock` (`.mutate.lock` outside a repo) holds the pid and every held original:
a live pid's lock refuses the run, a dead pid's lock is restored first (exit 2, so it is seen).
With mutate.c6 enabled, a timed-out selection is rerun on its own once; a repeat timeout or failure kills.
Without it, a timeout kills immediately.
At most `max_mutants` (30) mutants per file, and at most `max_total` (60) in all: the run samples evenly across
the changed files, one per file in turn, seeded by the HEAD sha, so a commit scores the same mutants every run
and the cost is a count, not a clock. `budget_s` (600) is only a hang guard; running out of it fails the gate.
Score = killed / mutants. Without --files mutate changed source lines, plus files selected by changed tests
when mutate.c6 is enabled.
The diff includes uncommitted edits and untracked files; with --files, mutate every line of those files.

Operators (text level; comments, strings and JS regex literals are skipped):
    cmp     < <= > >=  === !==  == !=          arith   + -  * /
    bool    && ||  and or  true false          return  `return X` -> `return null` / `return None`
    const   integer n -> n+1

Survivors print as `path:line: OP old -> new`. A line with `# nomutate: <reason>` (or `// nomutate: <reason>`)
gets no mutants; `nomutate:` with no reason is reported, and the line is mutated anyway.
Two percentages, from `.testing.json` `mutate` or the flags: the floor (`floor`, `--floor`, default 75) and the
target (`target`, `--target`, default 90, never below the floor). Below the floor it warns; `--gate` makes that,
a bare `nomutate:`, or a budget that ran out before every mutant was tried, exit 1. Below the target but at or
above the floor it passes and the report says "below target". A file whose tests fail before any mutation
(`baseline red`) is exit 2 under `--gate` and a warning without it, so the gate never passes on tests that
were not run. `threshold` (config) and `--threshold` are the old names of the floor, still read; the floor
wins when both are given. Exit 0 ok or warned, 1 gate failed, 2 usage, config, git or lock error.

The land gate calls gate_check(root, base, config), which returns (code, lines); no changed lines passes.
"""
import atexit
import base64
import contextlib
import hashlib
import json
import os
import pathlib
import signal
import sys
import time
from functools import lru_cache

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import land_gate as gate  # noqa: E402
from mutate_ops import lang_of, mutants_of, pragmas, sample  # noqa: E402
from mutate_report import judge, parser, render, score, summarize  # noqa: E402,F401
from mutate_select import (SelectError, config_from, diff_scope, make_runner, parses,  # noqa: E402
                           read_config, run_selections, runner_lang, sample_total, tests_for, toplevel)
from mutate_trials import TrialPlan  # noqa: E402

_HELD = {}  # path -> original bytes of a file currently mutated
_WRITTEN = {}  # path -> the mutant bytes this run put there, to tell its own bytes from someone's edit
_CONFLICTS = []  # paths edited under a running mutant: left as found, original saved beside them
_LOCK = None  # the lock file this run owns, once it has made one


class Usage(Exception):
    """A bad argument, config or ref: exit 2."""


# ---------------------------------------------------------------- the file is always put back


def digest(b):
    return hashlib.sha256(b).hexdigest()


def _forget(path):
    del _HELD[path]
    _WRITTEN.pop(path, None)
    _journal()


def put_back(path):
    """Restore path to the original bytes held for it, unless someone else changed it meanwhile."""
    original = _HELD.get(path)
    if original is None:
        return
    p = pathlib.Path(path)
    now = p.read_bytes() if p.exists() else None
    if now not in (_WRITTEN.get(path), original):  # not the mutant this run wrote: an edit, not ours to undo
        pathlib.Path(path + ".mutate-orig").write_bytes(original)
        _CONFLICTS.append(path)
        print(f"mutate: {path} changed while its mutant ran, so it was left as it is; "
              f"the original is in {path}.mutate-orig", file=sys.stderr)
        _forget(path)
        return
    p.write_bytes(original)
    if digest(p.read_bytes()) != digest(original):
        raise RuntimeError(f"{path} was not restored: restore it with git checkout or from your editor")
    _forget(path)
    clear_pyc(path)


def clear_pyc(path):
    """A same-size mutant inside one second would load the last mutant's bytecode."""
    p = pathlib.Path(path)
    for pyc in (p.parent / "__pycache__").glob(p.stem + ".*.pyc"):
        with contextlib.suppress(OSError):
            pyc.unlink()


@contextlib.contextmanager
def in_place(path, text):
    """path holds text inside the block, and its original bytes after it, whatever happens."""
    p = pathlib.Path(path)
    if path not in _HELD:
        _HELD[path] = p.read_bytes()
        _journal()  # the original is on disk in the lock before the first byte of it is overwritten
    _WRITTEN[path] = text.encode("utf-8")
    try:
        p.write_bytes(_WRITTEN[path])
        clear_pyc(path)
        yield
    finally:
        put_back(path)


def restore_all():
    for path in list(_HELD):
        with contextlib.suppress(Exception):
            put_back(path)


def _die(signum, frame):
    raise KeyboardInterrupt


# ---------------------------------------------------------------- the lock: a hard kill still leaves the originals


def lock_path(root):
    """`<git-dir>/mutate.lock` (a worktree has its own git-dir), `<root>/.mutate.lock` outside a repo."""
    try:
        out = gate.git(str(root), "rev-parse", "--git-dir").strip()
    except gate.GitError:
        return os.path.join(str(root), ".mutate.lock")
    return os.path.join(os.path.abspath(os.path.join(str(root), out)), "mutate.lock")


def _journal():
    """Rewrite the lock with every file now held; a replace, so a kill mid-write leaves the last good lock."""
    if _LOCK is None:
        return
    doc = {"pid": os.getpid(), "files": {p: base64.b64encode(b).decode() for p, b in _HELD.items()},
           "sha": {p: digest(b) for p, b in _HELD.items()}}
    pathlib.Path(_LOCK + ".tmp").write_text(json.dumps(doc), encoding="utf-8")
    os.replace(_LOCK + ".tmp", _LOCK)


def pid_alive(pid):
    """Is a process with this pid running. Not os.kill(pid, 0): on Windows that would terminate it."""
    if os.name == "nt":
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # access denied: it exists, it is not ours
        code = ctypes.c_ulong()
        ok = kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _put_back_from(doc):
    """Write each original in a dead run's lock back, after checking its sha; the problems, as a list."""
    problems = []
    for path, packed in doc.get("files", {}).items():
        data = base64.b64decode(packed)
        if digest(data) != doc.get("sha", {}).get(path):
            problems.append(f"{path}: the lock's copy fails its sha")
            continue
        pathlib.Path(path).write_bytes(data)
        clear_pyc(path)
        if digest(pathlib.Path(path).read_bytes()) != digest(data):
            problems.append(f"{path}: not restored")
    return problems


def _held_by_another(path, root):
    """Usage text for a lock that is in the way: a live run holds the repo, or a dead one's files come back."""
    try:
        doc = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
        pid = int(doc["pid"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return f"{path} is unreadable ({exc}); if no mutate.py run is going, check git status, then delete it"
    if pid_alive(pid):
        return f"another mutate.py run holds {root} (pid {pid}, lock {path}); wait for it, or delete the lock"
    problems = _put_back_from(doc)
    if problems:
        return f"a dead mutate.py run (pid {pid}) left {path}, which could not be restored: " + "; ".join(problems)
    os.remove(path)
    names = ", ".join(doc.get("files", {})) or "no files"
    return f"a dead mutate.py run (pid {pid}) left files mutated; restored {names}, lock removed; run it again"


def acquire(root):
    """Own the repo's lock before the first write; Usage when another run's lock is in the way."""
    global _LOCK
    path = lock_path(root)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise Usage(_held_by_another(path, root)) from None
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"pid": os.getpid(), "files": {}, "sha": {}}, fh)
    _LOCK = path


def release_lock():
    """Delete the lock this run owns, unless a file is still held: then it is the only copy of an original."""
    global _LOCK
    if _LOCK is not None and not _HELD:
        with contextlib.suppress(OSError):
            os.remove(_LOCK)
        _LOCK = None


# ---------------------------------------------------------------- one file


def _shown(m):
    return {"line": m["line"], "op": m["op"], "old": m["old"], "new": m["new"]}


def _run_mutants(path, text, muts, report, trials, valid, late, c6):
    for m in muts:
        if path in _CONFLICTS:  # someone edited the file under the last mutant: no more writes to it
            break
        if late():
            report["budget_hit"] = True
            break
        selections = trials.selections(m["line"])
        with in_place(path, text[:m["start"]] + m["new"] + text[m["end"]:]):
            if not valid(path):
                report["invalid"] += 1
                continue
            results = run_selections(trials.timed_run, selections, late, retry_timeout=c6)
        if results is None:
            report["budget_hit"] = True
            break
        if trials.per_test(m["line"]):
            _record_per_test(report, m, selections, results)
        report["continuation_scored"] += trials.anchored(m["line"])
        _record_mutant(report, m, any(results))


def _record_per_test(report, mutant, selections, results):
    for (test,), killed in zip(selections, results):
        entry = report.setdefault("per_test", {}).setdefault(test, {"killed": 0, "mutants": 0, "survived": []})
        _record_mutant(entry, mutant, killed)


def _record_mutant(report, mutant, killed):
    report["mutants"] += 1
    if killed:
        report["killed"] += 1
    else:
        report["survived"].append(_shown(mutant))


def plan(rel, root, lines, limit):
    """(how many mutants the file's lines allow, the at most `limit` of them this run may try)."""
    text = pathlib.Path(root, rel).read_bytes().decode("utf-8")
    every = mutants_of(text, lang_of(rel) == "py", lines)
    return len(every), sample(every, limit, rel)


def mutate_file(rel, root, lines, limit, run, tests, valid=parses, deadline=None, clock=time.monotonic, muts=None,
                *, c6=False, no_baseline=False, coverage_context=False, scaled_timeout=False):
    """One file's report. run(files) -> exit code; tests is (files, whole_suite); valid(path) -> bool.

    muts, when given, are the mutants to try (the run's sample across files); otherwise the file's own, at most
    `limit`. No mutant starts once clock() passes deadline (a `clock` value, None = no limit): budget_hit is set."""
    path = str(pathlib.Path(root) / rel)
    original = pathlib.Path(path).read_bytes()
    text = original.decode("utf-8")
    if muts is None:
        muts = plan(rel, root, lines, limit)[1]
    bare = [n for n in pragmas(text, lang_of(rel) == "py")[1] if lines is None or n in lines]
    files, whole = tests
    report = {"path": rel, "status": "ok", "tests": files or (["(whole suite)"] if whole else []), "mutants": 0,
              "killed": 0, "survived": [], "invalid": 0, "continuation_scored": 0, "planned": len(muts), "budget_hit": False,
              "usage": bare, "baseline_tail": ""}

    def late():
        return deadline is not None and clock() > deadline
    if not muts:
        return {**report, "status": "no mutants"}
    if not files and not whole:
        return {**report, "status": "untested", "mutants": len(muts), "survived": [_shown(m) for m in muts]}
    if late():
        return {**report, "status": "budget", "budget_hit": True}
    trials = TrialPlan(run, path, files, c6)
    code, tail = trials.prepare(root, path, muts, report, late, clock, skip_known=c6 and no_baseline,
                                coverage_context=coverage_context, scaled_timeout=scaled_timeout)
    if code != 0:
        return {**report, "status": "baseline red", "baseline_tail": tail}
    if not valid(path):  # a checker that rejects the original (e.g. node on TypeScript) cannot judge mutants
        valid = _always
    _run_mutants(path, text, muts, report, trials, valid, late, c6)
    if path not in _CONFLICTS and digest(pathlib.Path(path).read_bytes()) != digest(original):
        raise RuntimeError(f"{rel} differs from its original after the run")
    return report


def _always(path):
    return True


# ---------------------------------------------------------------- the run


def _targets(files, base, root, cfg, select):
    """[(repo-relative path, changed lines or None for every line)]; Usage when a --files entry is unusable."""
    if not files:
        try:
            return diff_scope(base, root, cfg, select)
        except gate.GitError as exc:
            raise Usage(f"git failed ({exc}); is {base} fetched?") from exc
    out = []
    for f in files:
        rel = gate.normalise(os.path.relpath(f, root) if os.path.isabs(f) else f)
        if lang_of(rel) is None:
            raise Usage(f"{rel} is not a .py, .js, .mjs, .cjs or .ts file")
        if not (pathlib.Path(root) / rel).is_file():
            raise Usage(f"{rel} does not exist under {root}")
        out.append((rel, None))
    return out


def _root(a):
    try:
        return toplevel(a.repo)
    except gate.GitError as exc:
        if a.files and os.path.isdir(a.repo):
            return os.path.abspath(a.repo)
        raise Usage(f"git failed ({exc})") from exc


def _seed(root):
    """The first 7 characters of HEAD's sha: the same commit scores the same mutants. `no-git` outside a repo."""
    try:
        return gate.git(str(root), "rev-parse", "HEAD").strip()[:7] or "no-git"
    except gate.GitError:
        return "no-git"


def _score(root, cfg, base, files, limits, run, valid):
    """The run's summary. limits is a dict of floor, target, max_mutants, max_total and budget_s; files None = the
    diff. Each file's mutants are cut to max_mutants, then all files' to max_total, spread evenly."""
    m = cfg["mutate"]
    acquire(root)
    deadline = time.monotonic() + limits["budget_s"]
    @lru_cache(maxsize=None)
    def select(rel):
        try:
            return tests_for(rel, root, cfg)
        except SelectError as exc:
            raise Usage(str(exc)) from exc

    targets = _targets(files, base, root, cfg, select)
    planned = {rel: plan(rel, root, lines, limits["max_mutants"]) for rel, lines in targets}
    seed = _seed(root)
    chosen = sample_total({rel: muts for rel, (_, muts) in planned.items()}, limits["max_total"], seed)
    reports = []
    for rel, lines in targets:
        tests = select(rel)
        runner = run or make_runner(m, runner_lang(rel, tests[0]), root)  # the tests' language, not the source's
        reports.append(mutate_file(rel, root, lines, limits["max_mutants"], run=runner, tests=tests, valid=valid,
                                   deadline=deadline, muts=chosen[rel], c6=m["c6"], no_baseline=m["no_baseline"],
                                   coverage_context=m["coverage_context"], scaled_timeout=m["scaled_timeout"]))
    out = summarize(reports, limits["floor"], limits["target"])
    return {**out, "sampled": sum(len(v) for v in chosen.values()), "generated": sum(n for n, _ in planned.values()),
            "max_total": limits["max_total"], "seed": seed}


def _limits(a, m):
    """The config's floor, target, max_mutants and budget_s, each replaced by the flag that overrides it.

    --floor beats --threshold (its old name) beats the config; the target never ends up below the floor."""
    floor = next((v for v in (a.floor, a.threshold, m["floor"]) if v is not None))
    target = m["target"] if a.target is None else a.target
    max_total = m["max_total"] if a.max_total is None else a.max_total
    if max_total < 1:
        raise Usage("--max-total: max_total must be a positive integer")
    return {"floor": floor, "target": max(target, floor),
            "max_mutants": m["max_mutants"] if a.max_mutants is None else a.max_mutants,
            "max_total": max_total,
            "budget_s": m["budget_s"] if a.budget is None else a.budget}


def _execute(a, run, valid):
    root = _root(a)
    try:
        cfg = read_config(root)
    except ValueError as exc:
        raise Usage(str(exc)) from exc
    settings = cfg["mutate"]
    if settings["c6"]:
        a.floor = max(settings["floor"], _limits(a, settings)["floor"])
    measured = settings["c6"] or settings["coverage_context"]
    return _score(root, cfg, a.base, a.files, _limits(a, settings), run, valid), measured, settings["c6"]


def _protected(call):
    """(call(), None), or (None, why) when it ended in an error. Whatever happens, the mutated files go back first.

    SIGINT, SIGTERM and SIGBREAK are trapped for the duration, and the lock is released after."""
    atexit.register(restore_all)
    trapped = [signal.SIGINT, signal.SIGTERM] + ([signal.SIGBREAK] if hasattr(signal, "SIGBREAK") else [])
    old = {}
    with contextlib.suppress(ValueError):  # signal() works in the main thread only
        old = {s: signal.signal(s, _die) for s in trapped}
    why = None
    try:
        return call(), None
    except Usage as exc:
        why = str(exc)
    except KeyboardInterrupt:
        restore_all()
        why = "interrupted; the mutated file was restored"
    except Exception as exc:  # noqa: BLE001 - whatever broke, the file goes back first and the exit says so
        restore_all()
        why = str(exc)
    finally:
        for s, handler in old.items():
            signal.signal(s, handler)
        restore_all()
        release_lock()
    return None, why


def main(argv=None, run=None, valid=parses):
    """run(files) -> exit code replaces the configured test command (tests inject it)."""
    a = parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8")
    result, why = _protected(lambda: _execute(a, run, valid))
    if why is not None:
        print(f"mutate: {why}", file=sys.stderr)
        return 2
    summary, measured, c6 = result
    print(json.dumps(summary, indent=1) if a.json else render(summary, c6=measured))
    code, notes = judge(summary, a.gate, _CONFLICTS)
    for note in notes:
        print(note, file=sys.stderr)
    return code or int(c6 and not summary["pass"])


def gate_check(root, base, config, run=None, valid=parses):
    """The land gate's mutation check: (code, lines), what `mutate.py --repo root --base base --gate` decides.

    config is the parsed `.testing.json` ({} when absent). Prints nothing itself: the report, the survivors
    and the reasons come back as lines. 0 passes (no changed source lines passes), 1 fails (below the floor,
    a bare `nomutate:`, or a budget that ran out), 2 is an error (bad config or ref, red baseline, lock).
    `run` and `valid` are for tests, as in main()."""
    try:
        cfg = config_from(config)
    except ValueError as exc:
        return 2, [str(exc)]
    m = cfg["mutate"]
    limits = {k: m[k] for k in ("floor", "target", "max_mutants", "max_total", "budget_s")}
    summary, why = _protected(lambda: _score(str(root), cfg, base, None, limits, run, valid))
    if why is not None:
        return 2, [f"mutate: {why}"]
    code, notes = judge(summary, True, _CONFLICTS)
    return code, render(summary, c6=m["c6"] or m["coverage_context"]).splitlines() + notes


if __name__ == "__main__":
    sys.exit(main())
