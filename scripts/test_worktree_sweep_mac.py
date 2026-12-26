"""The sweep on a machine without Windows or a ledger: what counts as in use, and what holds a worktree."""
import json
import os
import sqlite3
import subprocess
import sys

import pytest

from test_worktree_sweep import env, env_template, ws  # noqa: F401

WAIT = "import sys; print('up', flush=True); sys.stdin.read()"
WINDOWS = sys.platform == "win32"
OLD, NOW = "2020-01-01T00:00:00.000Z", 1_800_000_000.0
RECENT = "2027-01-15T07:00:00.000Z"  # one hour before NOW


def reasons(result):
    return {r["folder"]: r["reason"] for r in result.rows}


# ---------- processes ----------

def start(folder, *args):
    child = subprocess.Popen([sys.executable, "-c", WAIT, *args], cwd=folder,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    child.stdout.readline()
    return child


# The Windows query lists command lines only; Windows itself refuses to delete a working directory.
@pytest.mark.parametrize("where, name", [("argument", "busy")] + ([] if WINDOWS else [("cwd", "busy"), ("cwd", "café")]))
def test_a_process_in_or_naming_a_worktree_keeps_it(env, monkeypatch, where, name):
    monkeypatch.setenv("LC_ALL", "C")  # launchd starts a job without a UTF-8 locale
    wt, idle = env.worktree(name), env.worktree("idle")
    child = start(wt) if where == "cwd" else start(env.root, str(wt))
    try:
        result = env.run(cmdlines=ws.process_cmdlines)
    finally:
        child.communicate()
    assert wt.exists() and not idle.exists()
    assert "in use by a running process" in reasons(result).values()


def test_a_process_that_arrives_during_the_run_keeps_its_worktree(env):
    first, second = env.worktree("a"), env.worktree("b")
    env.run(cmdlines=lambda: [] if first.exists() else [f"node {second}/server.js"])
    assert not first.exists() and second.exists()


def test_a_ledger_item_opened_during_the_run_keeps_its_worktree(env):
    first, second = env.worktree("a"), env.worktree("b")

    def processes():
        if not first.exists():
            env.ledger([{"id": 1, "state": "running", "branch": "b"}])
        return []
    env.run(cmdlines=processes)
    assert not first.exists() and second.exists()


def test_a_commit_made_during_the_run_is_what_the_keep_branch_holds(env):
    wt = env.worktree("d")
    git = ["git", "-C", str(wt)]
    subprocess.run([*git, "checkout", "--detach"], check=True, capture_output=True)
    calls = []

    def processes():
        calls.append(1)
        if len(calls) == 1:
            subprocess.run([*git, "commit", "--allow-empty", "-m", "late"], check=True, capture_output=True)
        return []
    env.run(cmdlines=processes)
    subject = subprocess.run(["git", "-C", str(env.repo), "log", "-1", "--format=%s", "keep/d"],
                             check=True, capture_output=True, text=True).stdout
    assert not wt.exists() and subject.strip() == "late"


@pytest.mark.parametrize("broken", ["ps", "lsof"])
@pytest.mark.parametrize("failure", ["missing", "timeout", "empty"])
def test_a_failed_process_query_is_unknown_not_idle(monkeypatch, broken, failure):
    def run(command, **kw):
        if command[0] != broken:
            return subprocess.CompletedProcess(command, 0, "node server.js\nn/somewhere\n", "")
        if failure == "missing":
            raise FileNotFoundError(command[0])
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, kw["timeout"])
        return subprocess.CompletedProcess(command, 1, "", "denied")
    monkeypatch.setattr(ws.sys, "platform", "darwin")
    monkeypatch.setattr(ws.os, "getuid", lambda: 501, raising=False)
    monkeypatch.setattr(ws.subprocess, "run", run)
    assert ws.process_cmdlines() is None


# ---------- the shared dev server ----------

@pytest.mark.parametrize("mount, held", [
    ("{wt}", True), ("{wt}/dist", True), ("{homes}", False), ("{repo}/.claude", False),
    ("{repo}", False), ("{repo}/..", False), ("{wt}-2", False), ("{repo}/dist", False),
], ids=["worktree", "build-inside", "worktrees-folder", "above-that", "whole-repo", "all-repos", "similar-name", "repo-build"])
def test_what_the_dev_server_serves_is_kept(env, mount, held):
    wt = env.worktree("w")
    env.cfg.mounts = str(env.root / "mounts.json")
    folder = mount.format(wt=wt, homes=wt.parent, repo=env.repo)
    (env.root / "mounts.json").write_text(json.dumps({"demo": folder}), encoding="utf-8-sig")  # as PowerShell writes it
    result = env.run()
    assert wt.exists() is held
    assert (reasons(result)["w"] == "served by the dev server") is held


@pytest.mark.parametrize("mount, held", [
    ("{t3}", False), ("{t3}/demo", False), ("{wt}", True), ("{wt}/dist", True),
], ids=["all-t3-worktrees", "repo-t3-worktrees", "t3-worktree", "t3-worktree-subdir"])
def test_a_mount_on_t3_worktrees_container_does_not_keep_them(env, mount, held):
    wt = env.root / "t3/demo/w"
    env.cfg.mounts = str(env.root / "mounts.json")
    subprocess.run(["git", "-C", str(env.repo), "worktree", "add", str(wt), "-b", "w", "origin/main"],
                   check=True, capture_output=True)
    folder = mount.format(t3=env.cfg.t3, wt=wt)
    (env.root / "mounts.json").write_text(json.dumps({"all": folder}), encoding="utf-8")
    result = env.run()
    assert wt.exists() is held
    assert (reasons(result)["w"] == "served by the dev server") is held


@pytest.mark.parametrize("content, kept", [(None, False), ("{half", True), ("[1]", True), ('{"a": 1}', True)],
                         ids=["no-server", "corrupt", "wrong-shape", "wrong-value"])
def test_an_unreadable_mount_list_keeps_everything(env, content, kept):
    wt = env.worktree("w")
    env.cfg.mounts = str(env.root / "mounts.json")
    if content is not None:
        (env.root / "mounts.json").write_text(content, encoding="utf-8")
    env.run()
    assert wt.exists() is kept


def test_the_scheduled_run_reads_the_dev_servers_own_mount_list():
    import devserver

    assert os.path.normpath(ws.Config.default().mounts) == os.path.normpath(devserver.MOUNTS)


# ---------- holds from T3 threads ----------

class T3:
    """The T3 state database, and the user config that names it as the source of holds."""
    def __init__(self, env):
        self.path, self.config = env.root / "state.sqlite", env.root / "home/.flowstate/config.json"
        self.config.parent.mkdir(parents=True)
        self.configure(store="repo", worktree_holds="t3-threads")
        self.sql("CREATE TABLE orchestration_v2_projection_threads "
                 "(thread_id TEXT, archived_at TEXT, deleted_at TEXT, payload_json TEXT NOT NULL)")

    def configure(self, **config):
        self.config.write_text(json.dumps(config), encoding="utf-8")

    def sql(self, statement, values=()):
        db = sqlite3.connect(self.path)
        db.execute(statement, values)
        db.commit()
        db.close()

    def thread(self, path, *, archived=None, deleted=None, settled=OLD, updated=OLD, pinned=None):
        payload = {"worktreePath": path and str(path), "settledAt": settled, "updatedAt": updated, "pinnedAt": pinned}
        self.sql("INSERT INTO orchestration_v2_projection_threads VALUES ('t', ?, ?, ?)",
                 (archived, deleted, json.dumps(payload)))


@pytest.fixture()
def t3(env, monkeypatch):
    """A machine with no ledger."""
    state = T3(env)
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(env.root / "home"))
    for name in ("FLOWSTATE_DIR", "AGENT_CONDUCTOR_DIR"):
        monkeypatch.delenv(name, raising=False)
    env.cfg.conductor, env.cfg.t3_state = None, str(state.path)
    return state


@pytest.mark.parametrize("state, held", [
    (dict(settled=None), True),
    (dict(pinned=OLD), True),
    (dict(updated=RECENT), True),
    (dict(), False),
    (dict(settled=None, archived=OLD), False),
    (dict(settled=None, deleted=OLD), False),
], ids=["open", "pinned", "recent", "settled", "archived", "deleted"])
def test_t3_thread_state_decides_whether_its_worktree_is_held(env, t3, state, held):
    wt = env.worktree("w")
    t3.thread(wt, **state)
    result = env.run(now=NOW)
    assert wt.exists() is held
    assert (reasons(result)["w"] == "open T3 thread") is held


def test_an_open_thread_holds_only_its_own_worktree(env, t3):
    held, neighbour = env.worktree("task"), env.worktree("task-2")
    t3.thread(held, settled=None)
    env.run(now=NOW)
    assert held.exists() and not neighbour.exists()


def test_a_thread_reopened_during_the_run_keeps_its_worktree(env, t3):
    first, second = env.worktree("a"), env.worktree("b")
    t3.thread(None)
    env.run(now=NOW, cmdlines=lambda: [] if first.exists() else t3.thread(second, settled=None) or [])
    assert not first.exists() and second.exists()


def test_dirty_work_is_still_snapshotted_without_a_ledger(env, t3):
    wt = env.worktree("d")
    (wt / "new.txt").write_text("fresh", encoding="utf-8")
    t3.thread(None)
    env.run(now=NOW)
    assert not wt.exists() and "wip/d" in env.branches()


BREAKERS = {
    "missing": lambda t3: t3.path.unlink(),
    "no-threads": lambda t3: None,
    "bad-payload": lambda t3: t3.sql("INSERT INTO orchestration_v2_projection_threads VALUES ('t', NULL, NULL, '{')"),
    "schema-changed": lambda t3: t3.sql("DROP TABLE orchestration_v2_projection_threads"),
    "bad-date": lambda t3: t3.thread("/x", updated="soon"),
}


@pytest.mark.parametrize("name", BREAKERS)
def test_unreadable_thread_state_aborts_without_changes(env, t3, name):
    wt = env.worktree("w")
    BREAKERS[name](t3)
    assert env.run(now=NOW).aborted
    assert wt.exists()


@pytest.mark.parametrize("config, aborted", [
    (dict(store="repo"), False),
    (dict(store="repo", worktree_holds="ledger"), False),
    (dict(store="repo", worktree_holds="none"), True),
], ids=["unset", "ledger", "unknown"])
def test_without_the_opt_in_a_missing_ledger_still_blocks(env, t3, config, aborted):
    wt = env.worktree("w")
    t3.thread(wt)
    t3.configure(**config)
    assert env.run(now=NOW).aborted is aborted
    assert wt.exists()
