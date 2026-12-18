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
