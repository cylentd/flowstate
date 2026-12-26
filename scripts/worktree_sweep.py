"""Remove finished git worktrees on a schedule, losing nothing that matters.

Usage: python scripts/worktree_sweep.py [--dry-run] [--repo <path>]
Why: on 2026-11-20 demo-app had 124 worktrees (~3 GB each) and filled the C drive. See the worktree-sweep
job in jobs.ps1. Clean and idle: removed. Dirty and idle: snapshotted to wip/<folder>, then removed.
Anything held by a ledger item, a running process, a lock or an unknown ignored file is kept. So is a worktree
that holds another repo or a junction, whose index is not HEAD or has flagged files, or that changes mid-sweep.
A try or review build that must stay served needs a direct dev server mount (at or inside the worktree, not a
parent folder) or `git worktree lock`.
A machine whose ledger lives elsewhere sets `worktree_holds` to `t3-threads`: open T3 threads hold instead.
`classify` is pure; the git I/O is in worktree_sweep_git.py. Output: ~/.agent-jobs/worktree-sweep.log
(one line per run) and worktree-sweep.json (the plan and result of every worktree).
"""
import argparse
import contextlib
import datetime
import glob
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
FLOWSTATE_CLI = Path(HERE).parent / "shared" / "skills" / "flowstate" / "scripts" / "flowstate.py"
sys.path.insert(0, str(FLOWSTATE_CLI.parent))
from flowstate_core.store import Fail, read_user_config, shared_store_dir  # noqa: E402
import worktree_sweep_git as g  # noqa: E402

SECONDS_PER_HOUR = 3600
CLEAN_IDLE_S = 6 * SECONDS_PER_HOUR   # a clean worktree holds nothing but its branch; a short grace for a session that just ended
DIRTY_IDLE_S = 24 * SECONDS_PER_HOUR  # dirty work gets a full day before it is snapshotted and removed
BYTES_PER_GB = 1024 ** 3              # binary gigabytes, as Windows Explorer reports drive space
CLOSED_STATES = ("landed", "dropped", "done")  # ledger states that no longer hold a worktree
PROCESS_QUERY_TIMEOUT_S = 60  # one query lists every process; slow on a loaded machine
HOLD_SOURCES = ("ledger", "t3-threads")  # worktree_holds in ~/.flowstate/config.json; the first is the default
LOG_NAME, JSON_NAME = "worktree-sweep.log", "worktree-sweep.json"


@dataclass
class Facts:
    in_home: bool
    locked: bool
    live: bool
    mid_op: bool
    ledger_open: bool
    dirty: bool
    last_active: float
    detached: bool
    contained: bool  # HEAD is reachable from origin/main
    secrets: list = field(default_factory=list)   # credential-looking untracked files
    blockers: list = field(default_factory=list)  # ignored files that are neither cache nor media
    nested: list = field(default_factory=list)    # other repos and junctions inside it, which removal would harm
    thread_open: bool = False
    served: bool = False
    unsaved_index: str = ""  # how the index differs from HEAD or which entries are flagged; either keeps


@dataclass
class Action:
    kind: str  # remove | save | keep | skip
    reason: str
    keep_branch: bool = False


@dataclass
class Config:
    projects: str
    github: str
    t3: str
    conductor: str | None
    captures: str
    jobs: str
    disk: str
    agent_land: str = ""
    t3_state: str = ""
    mounts: str = ""

    @classmethod
    def default(cls):
        home = os.path.expanduser("~")
        return cls(projects=os.path.join(home, "Projects"), github=os.path.join(home, "Github"),
                   t3=os.path.join(home, ".t3", "worktrees"),
                   conductor=None,
                   captures=os.path.join(home, ".agent-land", "captures"),
                   jobs=os.path.join(home, ".agent-jobs"), disk=home,
                   agent_land=os.path.join(home, ".agent-land", "worktrees"),
                   t3_state=os.path.join(home, ".t3", "userdata", "statev2.sqlite"),
                   mounts=os.path.join(home, ".agents", "devserver", "mounts.json"))


@dataclass
class Result:
    rows: list
    summary: str
    aborted: bool = False


class LedgerError(Exception):
    """The source of holds could not be trusted; its repos must not change."""


def classify(f, now, clean_idle_s=CLEAN_IDLE_S, dirty_idle_s=DIRTY_IDLE_S):
    if not f.in_home or f.locked:
        return Action("skip", "outside known worktree homes" if not f.in_home else "locked")
    if f.live:
        return Action("skip", "in use by a running process")
    if f.served:
        return Action("skip", "served by the dev server")
    if f.mid_op:
        return Action("skip", "mid-operation (rebase, merge, cherry-pick, revert or bisect)")
    if f.ledger_open:
        return Action("keep", "open ledger item")
    if f.thread_open:
        return Action("keep", "open T3 thread")
    idle = max(0.0, now - f.last_active)
    if idle < (dirty_idle_s if f.dirty else clean_idle_s):
        return Action("keep", "recent activity")
    if f.nested:
        return Action("keep", "kept: " + g.shown(f.nested))
    if f.dirty and f.secrets:
        return Action("keep", "kept: credential-looking files: " + g.shown(f.secrets))
    if f.blockers:
        return Action("keep", "kept: ignored files: " + g.shown(f.blockers))
    if f.unsaved_index:
        return Action("keep", "kept: " + f.unsaved_index)
    if f.dirty:
        return Action("save", "dirty and idle")
    return Action("remove", "clean and idle", keep_branch=f.detached and not f.contained)


def process_cmdlines():
    """Every running command line, or None when the query fails (then nothing is treated as idle).
    Off Windows this adds every working directory: an agent in a worktree often never names it."""
    if sys.platform == "win32":
        return _query(["powershell", "-NoProfile", "-Command",
                       "Get-CimInstance Win32_Process | ForEach-Object { $_.CommandLine }"])
    commands, folders = _query(["ps", "-A", "-ww", "-o", "command="]), working_folders()
    return commands + folders if commands and folders else None


def working_folders():
    """The working directory of every process this user can see; empty or None when that is unknown."""
    if sys.platform == "linux":
        return [os.path.realpath(p) for p in glob.glob("/proc/[0-9]*/cwd")]  # an unreadable one stays as /proc/...
    # lsof exits 1 when it could not read some process, and still lists the rest.
    lines = _query(["lsof", "-w", "-n", "-P", "-a", "-d", "cwd", "-u", str(os.getuid()), "-Fn"], codes=(0, 1))
    return lines and [ln[1:] for ln in lines if ln.startswith("n/")]


def _query(cmd, codes=(0,)):
    # In the C locale, which launchd gives a job, ps and lsof escape every accented letter in a path.
    env = dict(os.environ, LC_ALL="en_US.UTF-8")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                           timeout=PROCESS_QUERY_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return [ln for ln in r.stdout.splitlines() if ln.strip()] if r.returncode in codes else None


def served_folders(cfg):
    """Folders the shared dev server serves, or None when its mount list cannot be read. The server's own
    command line never names them."""
    try:
        text = Path(cfg.mounts).read_text(encoding="utf-8-sig") if cfg.mounts else "{}"
        return [_norm(folder) for folder in json.loads(text).values()]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def is_served(path, served):
    """True when a mount points at or inside the worktree, or when the mount list could not be read."""
    if served is None:
        return True
    prefix = path.rstrip("/") + "/"
    return any((m + "/").startswith(prefix) for m in served)


def _norm(p):
    return os.path.realpath(p).replace("\\", "/").lower()


def open_ledger_items(store):
    """Open ledger items. A missing, corrupt or half-written ledger raises: it must never mean "no open items"."""
    path = os.path.join(store, "ledger.json")
    try:
        with open(path, encoding="utf-8") as fh:
            items = json.load(fh)["items"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise LedgerError(f"cannot read {path}: {type(exc).__name__}: {exc}") from exc
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise LedgerError(f"{path}: items is not a list of objects")
    return [i for i in items if str(i.get("state", "")).lower() not in CLOSED_STATES]


def open_t3_threads(cfg, now):
    """Worktrees of T3 threads that are open, pinned or recently active, as hold items."""
    query = "SELECT archived_at, deleted_at, payload_json FROM orchestration_v2_projection_threads"
    try:
        with contextlib.closing(sqlite3.connect(Path(cfg.t3_state).as_uri() + "?mode=ro", uri=True)) as db:
            threads = db.execute(query).fetchall()
        if not threads:  # a T3 machine always has threads: an empty table means the wrong or a reset database
            raise ValueError("no threads")
        live = [json.loads(payload) for archived, deleted, payload in threads if not archived and not deleted]
        return [{"worktree": _norm(t["worktreePath"])} for t in live if t.get("worktreePath") and _active(t, now)]
    except (sqlite3.Error, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise LedgerError(f"cannot read T3 threads in {cfg.t3_state}: {type(exc).__name__}: {exc}") from exc


def _active(thread, now):
    updated = datetime.datetime.fromisoformat(thread["updatedAt"].replace("Z", "+00:00")).timestamp()
    return thread["settledAt"] is None or bool(thread.get("pinnedAt")) or now - updated < CLEAN_IDLE_S


def shared_ledger(cfg, now):
    """Read the holds every repo shares once, or return None for target-specific stores."""
    if cfg.conductor is not None:
        return open_ledger_items(cfg.conductor)
    source = read_user_config(Path(os.path.expanduser("~"))).get("worktree_holds", HOLD_SOURCES[0])
    if source not in HOLD_SOURCES:
        raise LedgerError(f"worktree_holds must be one of {', '.join(HOLD_SOURCES)}")
    if source == "t3-threads":
        return open_t3_threads(cfg, now)
    store = shared_store_dir()
    return None if store is None else open_ledger_items(store)


def repo_ledger_items(repo):
    """Resolve from the target without changing the sweeper's working directory."""
    command = [sys.executable, "-X", "utf8", str(FLOWSTATE_CLI), "store-path"]
    try:
        result = subprocess.run(command, cwd=repo, capture_output=True, encoding="utf-8", timeout=g.GIT_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise LedgerError(f"cannot resolve Flowstate store: {exc}") from exc
    store = result.stdout.strip()
    if result.returncode or not store:
        raise LedgerError(f"cannot resolve Flowstate store: {result.stderr.strip()}")
    return open_ledger_items(store)


def ledger_holds(items, folder, branch):
    for item in items:
        if branch and item.get("branch") == branch:
            return True
        blob = " ".join(str(item.get(k, "")) for k in ("branch", "note", "captures", "owner", "title")).lower()
        if folder.lower() in blob:
            return True
    return False


def find_repos(cfg, only=None):
    if only:
        return [os.path.abspath(only)]
    seen, repos = set(), []
    for base in (cfg.projects, cfg.github):
        for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
            p = os.path.join(base, name)
            if os.path.isdir(os.path.join(p, ".git")) and os.path.realpath(p) not in seen:
                seen.add(os.path.realpath(p))
                repos.append(p)
    return repos


def homes_for(cfg, repo):
    name = os.path.basename(os.path.abspath(repo))
    paths = [os.path.join(repo, ".claude", "worktrees"), os.path.join(cfg.t3, name),
             os.path.join(cfg.projects, name + "-worktrees")]
    if cfg.agent_land:
        paths.append(cfg.agent_land)
    return {_norm(h) for h in paths}


def gather(repo, wt, homes, ledger, cmdlines, served=()):
    path = wt["path"]
    folder = os.path.basename(path.rstrip("/\\"))
    in_home = _norm(os.path.dirname(path)) in homes
    facts = Facts(in_home=in_home, locked=wt["locked"], live=False, mid_op=False, ledger_open=False,
                  dirty=False, last_active=0.0, detached=wt["branch"] is None, contained=True)
    if not in_home or wt["locked"]:
        return facts
    facts.live = cmdlines is None or any(_norm(path) in c.lower().replace("\\", "/") for c in cmdlines)
    facts.served = is_served(_norm(path), served)
    facts.ledger_open = ledger_holds(ledger, folder, wt["branch"])
    facts.thread_open = any(item.get("worktree") == _norm(path) for item in ledger)
    if facts.detached:  # asked of the repo, so a worktree folder that is already gone still gets its keep branch
        facts.contained = g.contained_in_main(repo, wt["head"])
    if not os.path.isdir(path):
        facts.unsaved_index = g.missing_unsaved_index(repo, path)
        return facts
    facts.mid_op = g.mid_operation(path)
    tracked, untracked = g.changed_files(path)
    facts.dirty = bool(tracked or untracked)
    facts.last_active = g.last_activity(path, tracked + untracked)
    facts.secrets = g.secret_names(untracked)
    facts.unsaved_index = g.unsaved_index(path)
    facts.blockers = g.scan_ignored(path)[1]
    return facts


def execute(repo, wt, action, cfg):
    """Carry out a remove or save. Returns (outcome, detail)."""
    path, folder = wt["path"], os.path.basename(wt["path"].rstrip("/\\"))
    captures = os.path.join(cfg.captures, os.path.basename(os.path.abspath(repo)))
    present = os.path.isdir(path)  # when the folder is already gone, only its commits and its registration are left
    sha = branch = None
    if action.kind == "save":
        sha, err = g.snapshot(path, folder)
        if not sha:
            return "failed", "snapshot failed: " + err[-g.ERR_TAIL:]
    if present:
        missing = g.copy_captures(path, g.scan_ignored(path)[0], captures)
        if missing:
            return "failed", "captures not stored: " + g.shown(missing)
    if sha or action.keep_branch:
        branch = g.make_branch(repo, f"wip/{folder}" if sha else f"keep/{folder}", sha or wt["head"])
        if not branch:
            return "failed", "could not create a branch for its commits"
    if present:
        why = g.changed_since(path, wt["head"], sha, captures)
        if why:
            return "failed", why
    ok, err = g.remove_worktree(repo, path, force=bool(sha))
    if not ok:
        return "failed", err
    return ("saved", branch) if sha else ("removed", "")


def sweep_repo(cfg, repo, dry_run, now, clean_idle_s, dirty_idle_s, cmdlines_fn, holds_fn, cache, prune_refs=True):
    wts = g.list_worktrees(repo)[1:]  # the first entry is the main checkout: never touched
    if not wts:
        return []
    fetched = dry_run or g.fetch(repo)  # a stale origin/main could mislead the containment check
    if "cmd" not in cache:
        cache["cmd"] = cmdlines_fn()
    homes, rows, ledger, served = homes_for(cfg, repo), [], holds_fn(), served_folders(cfg)

    def plan(wt, ledger, cmdlines, served):
        facts = gather(repo, wt, homes, ledger, cmdlines, served)
        action = classify(facts, now, clean_idle_s, dirty_idle_s)
        if action.kind in ("remove", "save"):  # this reads every folder, so only a worktree about to go pays for it
            facts.nested = g.foreign_folders(wt["path"]) if os.path.isdir(wt["path"]) else []
            action = classify(facts, now, clean_idle_s, dirty_idle_s)
        return action

    for wt in wts:
        folder = os.path.basename(wt["path"].rstrip("/\\"))
        row = {"repo": os.path.basename(os.path.abspath(repo)), "folder": folder, "path": wt["path"],
               "branch": wt["branch"]}
        try:
            action = plan(wt, ledger, cache["cmd"], served)
            if action.kind in ("remove", "save") and not fetched:
                action = Action("skip", "fetch failed: removals skipped for this repo this run")
            if action.kind in ("remove", "save") and not dry_run:
                # A long run outlives its first look: someone may have gone back to this worktree since.
                wt = next(w for w in g.list_worktrees(repo) if w["path"] == wt["path"])
                commands = cmdlines_fn()  # the slowest look, so it goes first
                action = plan(wt, holds_fn(), commands, served_folders(cfg))
            row.update(action=action.kind, reason=action.reason)
            if action.kind in ("remove", "save") and not dry_run:
                row["outcome"], row["detail"] = execute(repo, wt, action, cfg)
            else:
                row["outcome"] = action.kind  # a plan (dry run) or a keep or skip
        except Exception as exc:  # one broken worktree must not stop the sweep
            row.update(action="error", reason=f"{type(exc).__name__}: {exc}", outcome="failed")
        rows.append(row)
    # No blanket `git worktree prune`: it drops a held worktree whose folder is missing, and its detached commits.
    if not dry_run and fetched and prune_refs:
        g.prune_t3_refs(repo, now=now)
    return rows


def stamp():
    return datetime.datetime.now().isoformat(timespec="seconds")


def count(rows, *names):
    return sum(1 for r in rows if r["outcome"] in names)


def summarize(rows, freed_gb, dry_run):
    if dry_run:  # outcomes are the plan: remove/save/keep/skip
        return (f"dry-run would remove {count(rows, 'remove')} save {count(rows, 'save')} "
                f"keep {count(rows, 'keep')} skip {count(rows, 'skip')}")
    return (f"{stamp()} removed {count(rows, 'removed')} saved {count(rows, 'saved')} "
            f"kept {count(rows, 'keep')} skipped {count(rows, 'skip')} failed {count(rows, 'failed')} "
            f"freed {freed_gb:.1f} GB")


def sweep(cfg, repo=None, dry_run=False, now=None, clean_idle_s=CLEAN_IDLE_S, dirty_idle_s=DIRTY_IDLE_S,
          cmdlines=process_cmdlines, *, prune_refs=True):
    now = time.time() if now is None else now
    try:
        per_repo = shared_ledger(cfg, now) is None
    except (LedgerError, Fail) as exc:  # nothing is known to be unheld, so nothing is touched
        line = f"{stamp()} aborted: {exc}"
        if not dry_run:
            write_outputs(cfg, [], line, line)
        return Result([], line, aborted=True)
    before, cache, rows = shutil.disk_usage(cfg.disk).free, {}, []

    def freed_gb():
        return (shutil.disk_usage(cfg.disk).free - before) / BYTES_PER_GB
    try:
        for target in find_repos(cfg, repo):
            try:
                def holds(target=target):
                    return repo_ledger_items(target) if per_repo else shared_ledger(cfg, now)
                holds()  # before any git call: a repo without readable holds is left entirely alone
                rows += sweep_repo(cfg, target, dry_run, now, clean_idle_s, dirty_idle_s, cmdlines, holds, cache,
                                   prune_refs=prune_refs)
            except LedgerError as exc:
                rows.append(dict(repo=os.path.basename(target), folder="(repository)", path=target,
                                 branch=None, action="skip", outcome="skip", reason=str(exc)))
            if not dry_run:  # a crash in a later repo must not lose the wip/ branches already made
                write_outputs(cfg, rows, "in progress")
    except Exception as exc:
        if not dry_run:
            line = f"{summarize(rows, freed_gb(), False)} crashed: {type(exc).__name__}: {exc}"
            write_outputs(cfg, rows, line, line)
        raise
    result = Result(rows, summarize(rows, freed_gb(), dry_run))
    if not dry_run:
        write_outputs(cfg, rows, result.summary, result.summary)
    return result


def write_outputs(cfg, rows, summary, log_line=None):
    """The JSON of every worktree's plan and result, and (when log_line is given) one line in the run log."""
    os.makedirs(cfg.jobs, exist_ok=True)
    if log_line:
        with open(os.path.join(cfg.jobs, LOG_NAME), "a", encoding="utf-8") as fh:
            fh.write(log_line + "\n")
    with open(os.path.join(cfg.jobs, JSON_NAME), "w", encoding="utf-8") as fh:
        json.dump({"summary": summary, "rows": rows}, fh, indent=1)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="print the plan, change nothing")
    ap.add_argument("--repo", help="sweep one repo (a path)")
    args = ap.parse_args(argv)
    result = sweep(Config.default(), repo=args.repo, dry_run=args.dry_run)
    if args.dry_run:
        for r in result.rows:
            print(f"{r['outcome']:7} {r['repo']}/{r['folder']}  {r['reason']}")
    print(result.summary)
    return 1 if result.aborted else 0  # an abort is a visible failure of the job, not a quiet success


if __name__ == "__main__":
    sys.exit(main())
