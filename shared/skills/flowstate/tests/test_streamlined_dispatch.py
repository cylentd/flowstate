"""Tests for one-step remote attempt dispatch (--remote-environment) and one-step review+close (--reviewed)."""
import json
import subprocess
from pathlib import Path

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env, write_brief

SCRIPT = FLOWSTATE / "scripts" / "flowstate.py"
ENV_ID = "env-worker-node-1"
WORKER_THREAD = "thread:delegated-task:remote-worker-1"
LEAD_THREAD = "mcp:launch:lead-thread-1"


def git(folder: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          env=sandbox_env(folder), capture_output=True, text=True, check=True)
    return done.stdout.strip()


@pytest.fixture
def dual_hosts(tmp_path: Path):
    origin, pc_home, remote_home = tmp_path / "origin", tmp_path / "pc-home", tmp_path / "remote-home"
    for folder in (origin, pc_home, remote_home):
        folder.mkdir()
    git(origin, "init", "-q")
    git(origin, "commit", "-q", "--allow-empty", "-m", "base")
    pc_clone, remote_clone, worktree = tmp_path / "pc-clone", tmp_path / "remote-clone", tmp_path / "remote-wt"
    git(origin, "clone", "-q", "--no-hardlinks", ".", str(pc_clone))
    git(origin, "clone", "-q", "--no-hardlinks", ".", str(remote_clone))
    git(remote_clone, "worktree", "add", "-q", "--detach", str(worktree))
    return tmp_path, pc_home, pc_clone, remote_home, worktree


def call_pc(dual_hosts, *args: str, thread: str = LEAD_THREAD):
    _, pc_home, pc_clone, _, _ = dual_hosts
    return run([SCRIPT, *args], dict(sandbox_env(pc_home), T3CODE_THREAD_ID=thread), pc_clone)


def call_remote(dual_hosts, *args: str, thread: str = WORKER_THREAD):
    _, _, _, remote_home, worktree = dual_hosts
    return run([SCRIPT, *args], dict(sandbox_env(remote_home), T3CODE_THREAD_ID=thread), worktree)


def test_attempt_start_with_remote_environment_assigns_in_one_step(dual_hosts):
    root, _, _, _, worktree = dual_hosts
    started = call_pc(dual_hosts, "attempt-start", "r1", "--task", "r1", "--stage", "build",
                      "--provider", "antigravity", "--model", "gemini-4-neon", "--checkout", ".",
                      "--scope", "app", "--brief", str(write_brief(root, "r1")),
                      "--remote-environment", ENV_ID, "--compact")
    assert started.returncode == 0, started.stderr
    payload = json.loads(started.stdout)
    assert payload["assignment"]["environment"] == ENV_ID
    assign_file = root / "assign.json"
    assign_file.write_text(json.dumps(payload["assignment"]), encoding="utf-8")
    checked = call_remote(dual_hosts, "attempt-remote-check", "--assignment", str(assign_file), "--store",
                          str(root / "rstore"), "--checkout", ".", "--assigned-checkout", str(worktree), "--scope", "app")
    assert checked.returncode == 0, checked.stderr


def test_attempt_start_remote_environment_skips_local_git_metadata(dual_hosts):
    root, _, _, _, _ = dual_hosts
    started = call_pc(dual_hosts, "attempt-start", "r2", "--task", "r2", "--stage", "build",
                      "--provider", "antigravity", "--model", "gemini-4-neon", "--checkout", ".",
                      "--scope", "app", "--brief", str(write_brief(root, "r2")), "--remote-environment", ENV_ID)
    assert started.returncode == 0, started.stderr
    store = Path(call_pc(dual_hosts, "store-path").stdout.strip())
    row = json.loads((store / "ledger.json").read_text(encoding="utf-8"))["attempts"]["r2"]
    assert ("git_metadata" in row, row["isolated"], row["remote"]["requester"]) == (False, True, LEAD_THREAD)


def test_attempt_close_with_reviewed_flag_stamps_and_closes_in_one_call(dual_hosts):
    root, _, _, _, _ = dual_hosts
    assert call_pc(dual_hosts, "attempt-start", "loc1", "--task", "loc1", "--stage", "build", "--provider", "claude",
                   "--model", "m", "--checkout", ".", "--scope", "app", "--brief", str(write_brief(root, "loc1"))).returncode == 0
    assert call_pc(dual_hosts, "attempt-check", "loc1", "--checkout", ".", "--scope", "app").returncode == 0
    rep = root / "rep.txt"
    rep.write_text("all green\n", encoding="utf-8")
    assert call_pc(dual_hosts, "attempt-deliver", "loc1", "--checkout", ".", "--report", str(rep)).returncode == 0
    closed = call_pc(dual_hosts, "attempt-close", "loc1", "accepted", "--reviewed")
    assert closed.returncode == 0, closed.stderr
    data = json.loads(closed.stdout)
    assert (data["outcome"], bool(data.get("reviewed"))) == ("accepted", True)


def test_attempt_close_with_reviewed_refuses_undelivered_attempt(dual_hosts):
    root, _, _, _, _ = dual_hosts
    assert call_pc(dual_hosts, "attempt-start", "loc2", "--task", "loc2", "--stage", "build", "--provider", "claude",
                   "--model", "m", "--checkout", ".", "--scope", "app", "--brief", str(write_brief(root, "loc2"))).returncode == 0
    assert call_pc(dual_hosts, "attempt-check", "loc2", "--checkout", ".", "--scope", "app").returncode == 0
    refused = call_pc(dual_hosts, "attempt-close", "loc2", "accepted", "--reviewed")
    assert refused.returncode == 2
    assert "no delivery to review" in refused.stderr


def test_remote_import_can_stamp_reviewed_and_close_in_one_call(dual_hosts):
    root, _, _, _, worktree = dual_hosts
    assign_file, rep, rcpt = root / "a3.json", root / "rep3.txt", root / "rcpt3.json"
    started = call_pc(dual_hosts, "attempt-start", "r3", "--task", "r3", "--stage", "lookup", "--kind", "lookup",
                      "--provider", "antigravity", "--model", "gemini-4-neon", "--checkout", ".", "--scope", "app",
                      "--brief", str(write_brief(root, "r3")), "--remote-environment", ENV_ID, "--compact")
    assign_file.write_text(json.dumps(json.loads(started.stdout)["assignment"]), encoding="utf-8")
    assert call_remote(dual_hosts, "attempt-remote-check", "--assignment", str(assign_file), "--store",
                       str(root / "s3"), "--checkout", ".", "--assigned-checkout", str(worktree), "--scope", "app").returncode == 0
    rep.write_text("lookup summary ok\n", encoding="utf-8")
    rcpt.write_text(call_remote(dual_hosts, "attempt-remote-deliver", "--assignment", str(assign_file), "--store",
                                str(root / "s3"), "--checkout", ".", "--report", str(rep)).stdout, encoding="utf-8")
    imported = call_pc(dual_hosts, "attempt-remote-import", "r3", "--receipt", str(rcpt), "--environment", ENV_ID,
                       "--thread", WORKER_THREAD, "--checkout-path", str(worktree), "--reviewed", "--close", "accepted")
    assert imported.returncode == 0, imported.stderr
    assert (json.loads(imported.stdout)["outcome"], bool(json.loads(imported.stdout)["reviewed"])) == ("accepted", True)
