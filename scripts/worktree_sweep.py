"""Remove finished git worktrees on a schedule, losing nothing that matters.

Usage: python scripts/worktree_sweep.py [--dry-run] [--repo <path>]
Why: on 2026-11-20 demo-app had 124 worktrees (~3 GB each) and filled the C drive. See the worktree-sweep
job in jobs.ps1. Clean and idle: removed. Dirty and idle: snapshotted to wip/<folder>, then removed.
Anything held by a ledger item, a running process, a lock or an unknown ignored file is kept.
`classify` is pure; the git I/O is in worktree_sweep_git.py. Output: ~/.agent-jobs/worktree-sweep.log
(one line per run) and worktree-sweep.json (the plan and result of every worktree).
"""
import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
FLOWSTATE_CLI = Path(HERE).parent / "shared" / "skills" / "flowstate" / "scripts" / "flowstate.py"
sys.path.insert(0, str(FLOWSTATE_CLI.parent))
from flowstate_core.store import Fail, shared_store_dir  # noqa: E402
import worktree_sweep_git as g  # noqa: E402

SECONDS_PER_HOUR = 3600
CLEAN_IDLE_S = 6 * SECONDS_PER_HOUR   # a clean worktree holds nothing but its branch; a short grace for a session that just ended
DIRTY_IDLE_S = 24 * SECONDS_PER_HOUR  # dirty work gets a full day before it is snapshotted and removed
BYTES_PER_GB = 1024 ** 3              # binary gigabytes, as Windows Explorer reports drive space
CLOSED_STATES = ("landed", "dropped", "done")  # ledger states that no longer hold a worktree
PROCESS_QUERY_TIMEOUT_S = 60  # one CIM query lists every command line; slow on a loaded machine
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
    nested: list = field(default_factory=list)    # folders holding their own .git, which a snapshot would lose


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

    @classmethod
    def default(cls):
        home = os.path.expanduser("~")
        return cls(projects=os.path.join(home, "Projects"), github=os.path.join(home, "Github"),
                   t3=os.path.join(home, ".t3", "worktrees"),
                   conductor=None,
                   captures=os.path.join(home, ".agent-land", "captures"),
                   jobs=os.path.join(home, ".agent-jobs"), disk=home,
                   agent_land=os.path.join(home, ".agent-land", "worktrees"))


@dataclass
class Result:
    rows: list
    summary: str
    aborted: bool = False


class LedgerError(Exception):
    """The Lead ledger could not be trusted; its repos must not change."""


def classify(f, now, clean_idle_s=CLEAN_IDLE_S, dirty_idle_s=DIRTY_IDLE_S):
    if not f.in_home or f.locked:
        return Action("skip", "outside known worktree homes" if not f.in_home else "locked")
    if f.live:
        return Action("skip", "in use by a running process")
    if f.mid_op:
        return Action("skip", "mid-operation (rebase, merge, cherry-pick, revert or bisect)")
    if f.ledger_open:
        return Action("keep", "open ledger item")
    idle = max(0.0, now - f.last_active)
    if idle < (dirty_idle_s if f.dirty else clean_idle_s):
        return Action("keep", "recent activity")
    if f.nested:
        return Action("keep", "kept: nested repo: " + ", ".join(f.nested[:g.MAX_NAMES_REPORTED]))
    if f.dirty and f.secrets:
        return Action("keep", "kept: credential-looking files: " + ", ".join(f.secrets[:g.MAX_NAMES_REPORTED]))
    if f.blockers:
        return Action("keep", "kept: ignored files: " + ", ".join(f.blockers[:g.MAX_NAMES_REPORTED]))
    if f.dirty:
        return Action("save", "dirty and idle")
    return Action("remove", "clean and idle", keep_branch=f.detached and not f.contained)


def process_cmdlines():
    """Every running command line, or None when the query fails (then nothing is treated as idle)."""
    if sys.platform != "win32":
        return []
    cmd = ["powershell", "-NoProfile", "-Command",
           "Get-CimInstance Win32_Process | ForEach-Object { $_.CommandLine }"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=PROCESS_QUERY_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return [ln for ln in r.stdout.splitlines() if ln.strip()] if r.returncode == 0 else None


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


def shared_ledger(cfg):
    """Read the shared ledger once, or return None for target-specific stores."""
    if cfg.conductor is not None:
        return open_ledger_items(cfg.conductor)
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


def gather(repo, wt, homes, ledger, cmdlines):
    path = wt["path"]
    folder = os.path.basename(path.rstrip("/\\"))
    in_home = _norm(os.path.dirname(path)) in homes
    facts = Facts(in_home=in_home, locked=wt["locked"], live=False, mid_op=False, ledger_open=False,
                  dirty=False, last_active=0.0, detached=wt["branch"] is None, contained=True)
    if not in_home or wt["locked"]:
        return facts
    facts.live = cmdlines is None or any(_norm(path) in c.lower().replace("\\", "/") for c in cmdlines)
    facts.ledger_open = ledger_holds(ledger, folder, wt["branch"])
    if facts.detached:  # asked of the repo, so a worktree folder that is already gone still gets its keep branch
        facts.contained = g.contained_in_main(repo, wt["head"])
    if not os.path.isdir(path):
        return facts
    facts.mid_op = g.mid_operation(path)
    tracked, untracked = g.changed_files(path)
    facts.dirty = bool(tracked or untracked)
    facts.last_active = g.last_activity(path, tracked + untracked)
    facts.secrets = g.secret_names(untracked)
    files, nested, unreadable = g.scan_ignored(path)
    facts.nested = nested + g.untracked_nested(path, untracked)
    facts.blockers = [i for i in files if not g.is_image(i)] + unreadable
    return facts


def execute(repo, wt, action, cfg):
    """Carry out a remove or save. Returns (outcome, detail)."""
    path, folder = wt["path"], os.path.basename(wt["path"].rstrip("/\\"))
    name = os.path.basename(os.path.abspath(repo))
    if action.kind == "remove":
        present = os.path.isdir(path)
        if present and any(g.changed_files(path)):
            return "failed", "dirty on re-check"
        if action.keep_branch and not g.make_branch(repo, f"keep/{folder}", wt["head"]):
            return "failed", "could not create keep branch"
        if not present:  # the folder is already gone: the keep branch is all that was left to do
            return "removed", ""
    else:
        sha, err = g.snapshot(path, folder)
        branch = g.make_branch(repo, f"wip/{folder}", sha) if sha else None
        if not branch:
            return "failed", "snapshot failed: " + err[-g.ERR_TAIL:]
    images = [i for i in g.scan_ignored(path)[0] if g.is_image(i)]
    if not g.copy_captures(path, images, name, cfg.captures):
        return "failed", "capture copy failed"
    ok, err = g.remove_worktree(repo, path, force=action.kind == "save")
    if not ok:
        return "failed", err
    return ("removed", "") if action.kind == "remove" else ("saved", branch)


def sweep_repo(cfg, repo, dry_run, now, clean_idle_s, dirty_idle_s, cmdlines_fn, ledger, cache, prune_refs=True):
    wts = g.list_worktrees(repo)[1:]  # the first entry is the main checkout: never touched
    if not wts:
        return []
    fetched = dry_run or g.fetch(repo)  # a stale origin/main could mislead the containment check
    if "cmd" not in cache:
        cache["cmd"] = cmdlines_fn()
    homes, rows = homes_for(cfg, repo), []
    for wt in wts:
        folder = os.path.basename(wt["path"].rstrip("/\\"))
        row = {"repo": os.path.basename(os.path.abspath(repo)), "folder": folder, "path": wt["path"],
               "branch": wt["branch"]}
        try:
            action = classify(gather(repo, wt, homes, ledger, cache["cmd"]), now, clean_idle_s, dirty_idle_s)
            if action.kind in ("remove", "save") and not fetched:
                action = Action("skip", "fetch failed: removals skipped for this repo this run")
            row.update(action=action.kind, reason=action.reason)
            if action.kind in ("remove", "save") and not dry_run:
                row["outcome"], row["detail"] = execute(repo, wt, action, cfg)
            else:
                row["outcome"] = action.kind  # a plan (dry run) or a keep or skip
        except Exception as exc:  # one broken worktree must not stop the sweep
            row.update(action="error", reason=f"{type(exc).__name__}: {exc}", outcome="failed")
        rows.append(row)
    if not dry_run:
        g.git(repo, "worktree", "prune")
        if fetched and prune_refs:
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
        shared_items = shared_ledger(cfg)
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
                items = repo_ledger_items(target) if shared_items is None else shared_items
            except LedgerError as exc:
                rows.append(dict(repo=os.path.basename(target), folder="(repository)", path=target,
                                 branch=None, action="skip", outcome="skip", reason=str(exc)))
            else:
                rows += sweep_repo(cfg, target, dry_run, now, clean_idle_s, dirty_idle_s, cmdlines, items, cache,
                                   prune_refs=prune_refs)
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
