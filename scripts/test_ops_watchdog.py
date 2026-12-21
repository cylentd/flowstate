import os
import subprocess
import time

import pytest

import ops_watchdog as ops
import worktree_sweep_git as sweep_git


def test_keep_default_and_checked_out_branches():
    rows = "main\0\nmaster\0\nbusy\0worktree\nfinished\0\n"
    assert ops.candidates(rows) == ["finished"]


@pytest.mark.parametrize("count,packs,run", [(500, 3, False), (501, 3, True), (0, 4, True)])
def test_gc_threshold(count, packs, run):
    assert ops.needs_gc(f"count: {count}\npacks: {packs}") is run


def test_linux_commit_pressure_even_with_free_ram():
    info = "MemTotal: 100 kB\nMemAvailable: 80 kB\nCommitLimit: 200 kB\nCommitted_AS: 172 kB"
    assert ops.linux_pressure(info) == 86
    assert ops.alert(86) == 2
    assert ops.alert(85) == 0


def test_maintenance_protects_linked_branch_and_dry_run(tmp_path, monkeypatch):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), *args], text=True)
    git("init", "-b", "seed")
    git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "--allow-empty", "-m", "base")
    git("branch", "-m", "main")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("branch", "finished")
    git("worktree", "add", "-b", "busy", "linked")
    monkeypatch.setattr(ops.worktree_sweep, "sweep", lambda *a, **kw: ops.worktree_sweep.Result([], "idle"))
    plan = {}
    ops.maintain(tmp_path, True, plan)
    assert plan["branches"] == ["finished"]
    assert git("branch", "--list", "finished").strip() == "finished"
    ops.maintain(tmp_path, False, {})
    assert git("branch", "--format=%(refname:short)").splitlines() == ["busy", "main"]


@pytest.fixture
def checkpoints(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(tmp_path), "-c", "user.name=Test",
                                        "-c", "user.email=test@example.org", *args], text=True).strip()
    git("init", "-b", "seed")
    git("commit", "--allow-empty", "-m", "base")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("update-ref", "refs/t3/merged", "HEAD")
    git("commit", "--allow-empty", "-m", "private")
    git("update-ref", "refs/t3/private", "HEAD")
    return git


def test_prune_retains_private_and_recent_checkpoints(tmp_path, checkpoints):
    day = 86400
    sweep_git.prune_t3_refs(tmp_path, now=time.time() + 29 * day)
    assert checkpoints("rev-parse", "refs/t3/merged") == checkpoints("rev-parse", "HEAD^")
    sweep_git.prune_t3_refs(tmp_path, now=time.time() + 31 * day)
    assert checkpoints("for-each-ref", "--format=%(refname)", "refs/t3/") == "refs/t3/private"


def test_recent_loose_ref_protects_old_commit(tmp_path, checkpoints):
    future = time.time() + 31 * 86400
    ref = tmp_path / ".git/refs/t3/merged"
    os.utime(ref, (future, future))
    sweep_git.prune_t3_refs(tmp_path, now=future)
    assert ref.read_text().strip() == checkpoints("rev-parse", "HEAD^")


def test_prune_preserves_concurrently_moved_checkpoint(tmp_path, checkpoints, monkeypatch):
    run = subprocess.run

    def move_before_delete(args, **kwargs):
        if "update-ref" in args and "--stdin" in args:
            checkpoints("update-ref", "refs/t3/merged", "HEAD")
        return run(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", move_before_delete)
    sweep_git.prune_t3_refs(tmp_path, now=time.time() + 31 * 86400)
    assert checkpoints("rev-parse", "refs/t3/merged") == checkpoints("rev-parse", "HEAD")


def test_only_claude_local_settings_are_cache():
    assert sweep_git.is_cache(".claude/settings.local.json")
    assert not sweep_git.is_cache("settings.local.json")
    assert not sweep_git.is_cache("app/settings.local.json")


FAR_FUTURE = 4102444800
IDENT = ["-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "core.hooksPath=/nonexistent-hooks"]


def _idle_sweep(monkeypatch):
    monkeypatch.setattr(ops.worktree_sweep, "sweep", lambda *a, **kw: ops.worktree_sweep.Result([], "idle"))


def _git(cwd, *args):
    return subprocess.check_output(["git", "-C", str(cwd), *IDENT, *args], text=True).strip()


@pytest.fixture
def clone(tmp_path):
    """A clone of a bare tmp origin whose main holds one landed commit."""
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    subprocess.check_call(["git", "init", "-q", "--bare", "-b", "main", str(origin)])
    subprocess.check_call(["git", "clone", "-q", str(origin), str(work)])
    _git(work, "checkout", "-q", "-b", "main")
    _git(work, "commit", "--allow-empty", "-m", "base")
    _git(work, "push", "-q", "origin", "main")
    _git(work, "fetch", "-q", "origin")
    return work


def test_dry_run_changes_nothing(clone, monkeypatch):
    _idle_sweep(monkeypatch)
    _git(clone, "branch", "merged")
    _git(clone, "update-ref", "refs/t3/merged", "HEAD")
    before = _git(clone, "for-each-ref", "--format=%(refname) %(objectname)")
    monkeypatch.setattr(ops.time, "time", lambda: FAR_FUTURE)
    plan = {}
    ops.maintain(clone, True, plan)
    assert plan["branches"] == ["merged"] and plan["refs"] == ["refs/t3/merged"]
    assert _git(clone, "for-each-ref", "--format=%(refname) %(objectname)") == before


def test_apply_keeps_dirty_and_unmerged_work(clone, monkeypatch):
    _idle_sweep(monkeypatch)
    dirty, wip = clone.parent / "dirty", clone.parent / "wip"
    _git(clone, "branch", "merged")
    _git(clone, "worktree", "add", "-q", "-b", "dirty-merged", str(dirty))
    (dirty / "scratch.txt").write_text("unsaved")
    _git(clone, "worktree", "add", "-q", "-b", "unmerged", str(wip))
    _git(wip, "commit", "-q", "--allow-empty", "-m", "wip")
    _git(clone, "checkout", "-q", "-b", "side")
    _git(clone, "commit", "-q", "--allow-empty", "-m", "unlanded")
    _git(clone, "checkout", "-q", "main")
    report = {}
    ops.maintain(clone, False, report)
    assert (dirty / "scratch.txt").read_text() == "unsaved"
    assert wip.is_dir()
    names = _git(clone, "branch", "--format=%(refname:short)").splitlines()
    assert {"dirty-merged", "unmerged", "side", "main"} <= set(names)
    assert "merged" not in names
    assert report["branches"] == ["merged"]


def test_apply_never_deletes_refs_not_on_origin_main(clone, monkeypatch):
    _idle_sweep(monkeypatch)
    _git(clone, "update-ref", "refs/t3/on-main", "HEAD")
    _git(clone, "commit", "--allow-empty", "-m", "private")
    _git(clone, "update-ref", "refs/t3/private", "HEAD")
    monkeypatch.setattr(ops.time, "time", lambda: FAR_FUTURE)
    ops.maintain(clone, False, {})
    assert _git(clone, "for-each-ref", "--format=%(refname)", "refs/t3/") == "refs/t3/private"


def test_thread_hygiene_default_is_unknown():
    assert ops.thread_hygiene() == {"status": "unknown", "findings": []}


def test_thread_hygiene_reports_provider_findings_only():
    assert ops.thread_hygiene(lambda: ["thread-a idle 9d"]) == {"status": "findings", "findings": ["thread-a idle 9d"]}
    assert ops.thread_hygiene(lambda: [])["status"] == "clean"


def test_thread_hygiene_provider_failure_is_unknown():
    def broken():
        raise OSError("no host")
    assert ops.thread_hygiene(broken) == {"status": "unknown", "findings": []}


def test_maintain_ledger_compacts_and_archives_respecting_dry_run(tmp_path, monkeypatch):
    import json
    store = tmp_path / "store"
    store.mkdir()
    row = {"task": "1", "stage": "build", "kind": "build", "provider": "codex", "model": "m", "outcome": "failed",
           "started": "2026-01-01T00:00:00Z", "closed": "2026-01-01T01:00:00Z", "git_metadata": {"common": "x"},
           "expected": {"scope": "app", "tree": "/gone"}}
    (store / "ledger.json").write_text(json.dumps({"items": [], "conductors": {}, "attempts": {"old-1": row}}), encoding="utf-8")
    monkeypatch.setenv("FLOWSTATE_DIR", str(store))
    dry = ops.maintain_ledger(dry_run=True)
    assert (dry["dry_run"], dry["pruned_baselines"], dry["archived_attempts"]) == (True, 1, 1)
    assert "old-1" in json.loads((store / "ledger.json").read_text(encoding="utf-8"))["attempts"]
    live = ops.maintain_ledger(dry_run=False)
    assert (live["dry_run"], "old-1" in json.loads((store / "ledger.json").read_text(encoding="utf-8"))["attempts"]) == (False, False)
