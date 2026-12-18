"""Offline regression tests for ticket #1357: shared post-land OS lock, durable receipts,
dirty-checkout handling, failed/interrupted install recovery, monotonic ordering, and legacy config."""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time

import pytest

HERE = pathlib.Path(__file__).resolve().parent
PKG = HERE.parent
REPO_ROOT = PKG.parent
for _path in (str(PKG), str(REPO_ROOT / "scripts")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import land_worktree  # noqa: E402
from testsched import batch, postland, postland_state, repoconf, stack  # noqa: E402

LOCK_WAIT_S = 15.0
POLL_S = 0.05
CONTENTION_WAIT_S = 0.15

INSTALLER_SCRIPT = r"""
import json, pathlib, sys, time

out_file, events_file = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
mode = sys.argv[3] if len(sys.argv) > 3 else "ok"
cwd = pathlib.Path.cwd()
version = (cwd / "version.txt").read_text(encoding="utf-8").strip()

def log(event):
    with open(events_file, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"event": event, "version": version, "cwd": cwd.name, "t": time.monotonic()}) + "\n")

log("start")
if mode == "slow":
    out_file.with_suffix(".ready").write_text(version, encoding="utf-8")
    time.sleep(0.25)
elif mode == "partial_fail":
    out_file.write_text(f"{version}-partial\n", encoding="utf-8")
    log("fail")
    sys.exit(1)
elif mode == "hang":
    out_file.write_text(f"{version}-interrupted\n", encoding="utf-8")
    out_file.with_suffix(".ready").write_text("ready", encoding="utf-8")
    time.sleep(30)
out_file.write_text(f"{version}\n", encoding="utf-8")
log("end")
"""


def _git(cwd, *args):
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, encoding="utf-8", check=True)
    return result.stdout.strip()


def _base_conf(after_land):
    return {
        "test": [sys.executable, "-c", "pass"], "test_full": [sys.executable, "-c", "pass"],
        "branch_checks": [], "quiet": [], "dirty_ok": [], "pre_build": None, "build": None,
        "after_land": after_land, "record": None, "env": [], "never_cache": [], "declared": {},
    }


def _wait_until(predicate, timeout=LOCK_WAIT_S):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(POLL_S)
    return False


LOCK_HOLDER_SCRIPT = (
    "import pathlib, sys, time\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from testsched import postland_state\n"
    "with postland_state.postland_lock(sys.argv[2]):\n"
    "    pathlib.Path(sys.argv[3]).write_text('1', encoding='utf-8')\n"
    "    deadline = time.monotonic() + 15\n"
    "    while time.monotonic() < deadline and not pathlib.Path(sys.argv[4]).exists():\n"
    "        time.sleep(0.02)\n"
)


def _init_repo(tmp_path, name, files, message):
    origin, main = tmp_path / f"{name}_origin.git", tmp_path / name
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "clone", "-q", str(origin), str(main))
    for rel, content in files.items():
        path = main / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    _git(main, "add", ".")
    _git(main, "commit", "-qm", message)
    _git(main, "push", "-q", "origin", "HEAD:main")
    _git(main, "fetch", "-q", "origin", "main")
    return origin, main, _git(main, "rev-parse", "HEAD")


def _add_worktree_commit(main, dst, branch_name, base_sha, updates=None, message=None):
    _git(main, "worktree", "add", "-qb", branch_name, str(dst), base_sha)
    if updates:
        for rel, content in updates.items():
            (dst / rel).write_text(content, encoding="utf-8")
            _git(dst, "add", rel)
        _git(dst, "commit", "-qm", message or branch_name)
        _git(dst, "push", "-q", "origin", "HEAD:refs/heads/main")
        _git(main, "fetch", "-q", "origin", "main")
    return _git(dst, "rev-parse", "HEAD")


class RepoFixture:
    """Real bare origin, primary checkout at sha1, and linked worktrees wt1 (sha1) and wt2 (sha2)."""

    def __init__(self, tmp_path, home):
        self.root, self.home = tmp_path, home
        self.installer = tmp_path / "installer.py"
        self.out, self.events = tmp_path / "installed.txt", tmp_path / "events.jsonl"
        self.installer.write_text(INSTALLER_SCRIPT, encoding="utf-8")
        files = {"version.txt": "v1\n", ".testsched.json": json.dumps(_base_conf(self.argv()))}
        self.origin, self.main, self.sha1 = _init_repo(tmp_path, "main", files, "v1")
        self.wt1, self.wt2 = tmp_path / "wt1", tmp_path / "wt2"
        _add_worktree_commit(self.main, self.wt1, "b1", self.sha1)
        self.sha2 = _add_worktree_commit(self.main, self.wt2, "b2", self.sha1, {"version.txt": "v2\n"}, "v2")

    def argv(self, mode="ok"):
        return [sys.executable, str(self.installer), str(self.out), str(self.events), mode]

    def conf(self, mode="ok", *, detached=False):
        entry = {"argv": self.argv(mode), "detached": True} if detached else self.argv(mode)
        return repoconf.parse(_base_conf(entry))

    def batch_for(self, conf, branch_name, wt, main_sha):
        bt = batch.Batch(self.main, conf, [(branch_name, str(wt))], False, True, None, None, "main")
        bt.main = main_sha
        return bt

    def run_postland(self, conf, branch_name, wt, sha):
        bt = self.batch_for(conf, branch_name, wt, sha)
        postland.after(bt, [{"branch": branch_name, "worktree": str(wt), "sha": sha}])

    def read_events(self):
        return [json.loads(line) for line in self.events.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def env_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".codex").mkdir(parents=True)
    (home / ".codex" / "config.toml").write_text('model = "gpt-6"\n', encoding="utf-8")
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = Test\n\temail = test@example.test\n[commit]\n\tgpgsign = false\n",
                   encoding="utf-8")
    values = {"HOME": str(home), "USERPROFILE": str(home), "LOADGATE_HOME": str(tmp_path / "lg"),
              "GIT_CONFIG_GLOBAL": str(cfg), "GIT_CONFIG_NOSYSTEM": "1"}
    for key, val in values.items():
        monkeypatch.setenv(key, val)
    for key in postland_state.LOCK_ENV_VARS:
        monkeypatch.delenv(key, raising=False)
    return home


@pytest.fixture
def repo_fx(tmp_path, env_home):
    return RepoFixture(tmp_path, env_home)


@pytest.fixture
def codex_fx(tmp_path, env_home):
    rels = ("scripts/codex_rules.py", "scripts/codex_suite_rules.py", "shared/hooks/suite_check.py")
    files = {"shared/instructions.md": "# Shared v1\n", "codex/AGENTS.md": "## Codex v1\n",
             ".testsched.json": json.dumps(_base_conf(["python", "scripts/codex_rules.py"])),
             **{r: (REPO_ROOT / r).read_text(encoding="utf-8") for r in rels}}
    _, main, _ = _init_repo(tmp_path, "codex_main", files, "rules v1")
    shutil.copytree(REPO_ROOT / "testsched", main / "testsched",
                    ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "tests"))
    for args in (("add", "testsched"), ("commit", "--amend", "--no-edit", "-q"), ("push", "-q", "--force", "origin", "HEAD:main")):
        _git(main, *args)
    sha1, wt1, wt2 = _git(main, "rev-parse", "HEAD"), tmp_path / "codex_wt1", tmp_path / "codex_wt2"
    _add_worktree_commit(main, wt1, "r1", sha1)
    sha2 = _add_worktree_commit(main, wt2, "r2", sha1, {"shared/instructions.md": "# Shared v2\n"}, "rules v2")
    return main, wt1, wt2, sha1, sha2, env_home


def test_shared_lock_serializes_land_worktree_and_batch_entry_points(repo_fx):
    conf = repo_fx.conf("slow")
    bt_lw = repo_fx.batch_for(conf, "b1", repo_fx.wt1, repo_fx.sha1)
    t1 = threading.Thread(target=land_worktree.after_landing,
                          args=(bt_lw, stack.Branch("b1", str(repo_fx.wt1)), repo_fx.sha1))
    t2 = threading.Thread(target=repo_fx.run_postland, args=(conf, "b2", repo_fx.wt2, repo_fx.sha2))
    t1.start()
    assert _wait_until(lambda: repo_fx.out.with_suffix(".ready").exists())
    t2.start()
    t1.join(timeout=LOCK_WAIT_S)
    t2.join(timeout=LOCK_WAIT_S)
    records = repo_fx.read_events()
    assert [(r["event"], r["version"]) for r in records] == [("start", "v1"), ("end", "v1"), ("start", "v2"), ("end", "v2")]
    assert records[1]["t"] <= records[2]["t"]
    assert (postland_state.read_receipt(repo_fx.main)["status"],
            postland_state.read_receipt(repo_fx.main)["sha"]) == ("ok", repo_fx.sha2)


@pytest.fixture
def lock_holder(repo_fx, tmp_path):
    ready, release = tmp_path / "lock_ready", tmp_path / "lock_release"
    proc = subprocess.Popen(
        [sys.executable, "-c", LOCK_HOLDER_SCRIPT, str(PKG), str(repo_fx.main), str(ready), str(release)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    assert _wait_until(ready.exists), proc.stderr.read() if proc.poll() is not None else "holder not ready"
    yield proc, release
    release.write_text("go", encoding="utf-8")
    proc.wait(timeout=LOCK_WAIT_S)


def test_cross_process_os_lock_blocks_refresh_until_holder_releases(repo_fx, lock_holder):
    _, release = lock_holder
    with pytest.raises(TimeoutError):
        with postland_state.postland_lock(repo_fx.main, timeout=CONTENTION_WAIT_S):
            pass
    worker = threading.Thread(target=land_worktree.refresh_installed_main, args=(repo_fx.main, repo_fx.sha2))
    worker.start()
    worker.join(timeout=CONTENTION_WAIT_S)
    assert worker.is_alive()
    release.write_text("go", encoding="utf-8")
    worker.join(timeout=LOCK_WAIT_S)
    assert not worker.is_alive()
    assert _git(repo_fx.main, "rev-parse", "HEAD") == repo_fx.sha2


def test_dirty_primary_checkout_installs_from_landed_worktree_and_tracks_receipt(repo_fx):
    (repo_fx.main / "dirty.txt").write_text("uncommitted\n", encoding="utf-8")
    conf = repo_fx.conf("ok")
    repo_fx.run_postland(conf, "b2", repo_fx.wt2, repo_fx.sha2)
    bt_older = repo_fx.batch_for(conf, "b1", repo_fx.wt1, repo_fx.sha1)
    land_worktree.complete_landing(repo_fx.main, bt_older, stack.Branch("b1", str(repo_fx.wt1)),
                                   land_worktree.LandedSource("b1", repo_fx.sha1, repo_fx.sha1))
    assert _git(repo_fx.main, "rev-parse", "HEAD") == repo_fx.sha1
    assert repo_fx.out.read_text(encoding="utf-8").strip() == "v2"
    receipt = postland_state.read_receipt(repo_fx.main)
    assert (receipt["status"], receipt["sha"]) == ("ok", repo_fx.sha2)
    assert [r["version"] for r in repo_fx.read_events() if r["event"] == "start"] == ["v2"]


def test_failed_install_supersedes_prior_ok_receipt_and_allows_recovery(repo_fx):
    ok_conf, fail_conf = repo_fx.conf("ok"), repo_fx.conf("partial_fail")
    repo_fx.run_postland(ok_conf, "b1", repo_fx.wt1, repo_fx.sha1)
    repo_fx.run_postland(fail_conf, "b2", repo_fx.wt2, repo_fx.sha2)
    failed = postland_state.read_receipt(repo_fx.main)
    assert repo_fx.out.read_text(encoding="utf-8").strip() == "v2-partial"
    assert (failed["status"], failed["sha"], failed["last_ok_sha"], failed["exit_code"]) == (
        "failed", repo_fx.sha2, repo_fx.sha1, 1)
    repo_fx.run_postland(ok_conf, "b2", repo_fx.wt2, repo_fx.sha2)
    recovered = postland_state.read_receipt(repo_fx.main)
    assert repo_fx.out.read_text(encoding="utf-8").strip() == "v2"
    assert (recovered["status"], recovered["sha"], recovered["last_ok_sha"]) == ("ok", repo_fx.sha2, repo_fx.sha2)


def test_interrupted_in_progress_receipt_recovers_on_next_run(repo_fx):
    ok_conf = repo_fx.conf("ok")
    repo_fx.run_postland(ok_conf, "b1", repo_fx.wt1, repo_fx.sha1)
    cmd = [sys.executable, "-m", "testsched.postland_state", "--repo", str(repo_fx.main),
           "--cwd", str(repo_fx.wt2), "--sha", repo_fx.sha2, "--", *repo_fx.argv("hang")]
    proc = subprocess.Popen(cmd, env=dict(os.environ, PYTHONPATH=str(PKG)))
    assert _wait_until(lambda: repo_fx.out.with_suffix(".ready").exists())
    proc.kill()
    proc.wait(timeout=LOCK_WAIT_S)
    interrupted = postland_state.read_receipt(repo_fx.main)
    assert (interrupted["status"], interrupted["sha"], interrupted["last_ok_sha"]) == ("in_progress", repo_fx.sha2, repo_fx.sha1)
    repo_fx.run_postland(ok_conf, "b2", repo_fx.wt2, repo_fx.sha2)
    assert (repo_fx.out.read_text(encoding="utf-8").strip(), postland_state.read_receipt(repo_fx.main)["status"]) == ("v2", "ok")


def test_monotonic_ordering_prevents_older_revision_downgrading_newer_install(repo_fx):
    conf = repo_fx.conf("ok")
    repo_fx.run_postland(conf, "b2", repo_fx.wt2, repo_fx.sha2)
    repo_fx.run_postland(conf, "b1", repo_fx.wt1, repo_fx.sha1)
    land_worktree.after_landing(repo_fx.batch_for(conf, "b1", repo_fx.wt1, repo_fx.sha1),
                                stack.Branch("b1", str(repo_fx.wt1)), repo_fx.sha1)
    repo_fx.run_postland(conf, "b2", repo_fx.wt2, repo_fx.sha2)
    assert repo_fx.out.read_text(encoding="utf-8").strip() == "v2"
    assert [r["version"] for r in repo_fx.read_events() if r["event"] == "start"] == ["v2"]
    assert (postland_state.read_receipt(repo_fx.main)["status"],
            postland_state.read_receipt(repo_fx.main)["sha"]) == ("ok", repo_fx.sha2)


def test_legacy_after_land_argv_list_cannot_bypass_receipt_ordering(codex_fx):
    main, wt1, wt2, sha1, sha2, home = codex_fx
    agents_md = home / ".codex" / "AGENTS.md"
    bt2 = batch.Batch(main, None, [("r2", str(wt2))], False, True, None, None, "main")
    bt2.main = sha2
    postland.after(bt2, [{"branch": "r2", "worktree": str(wt2), "sha": sha2}])
    bt1 = batch.Batch(main, None, [("r1", str(wt1))], False, True, None, None, "main")
    bt1.main = sha1
    postland.after(bt1, [{"branch": "r1", "worktree": str(wt1), "sha": sha1}])
    assert "# Shared v2" in agents_md.read_text(encoding="utf-8")
    assert (postland_state.read_receipt(main)["status"], postland_state.read_receipt(main)["sha"]) == ("ok", sha2)


def test_direct_codex_rules_invocation_cannot_bypass_shared_receipt(codex_fx):
    main, wt1, wt2, _, sha2, home = codex_fx
    agents_md = home / ".codex" / "AGENTS.md"
    bt2 = batch.Batch(main, None, [("r2", str(wt2))], False, True, None, None, "main")
    bt2.main = sha2
    postland.after(bt2, [{"branch": "r2", "worktree": str(wt2), "sha": sha2}])
    direct = subprocess.run([sys.executable, str(wt1 / "scripts" / "codex_rules.py")],
                            cwd=str(wt1), capture_output=True, text=True, check=True)
    assert direct.returncode == 0
    assert "# Shared v2" in agents_md.read_text(encoding="utf-8")
    assert postland_state.read_receipt(main)["sha"] == sha2


@pytest.fixture
def detached_spawns(monkeypatch):
    spawned, real_popen = [], subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: (
        (lambda p: (spawned.append(p) if a and "testsched.postland_state" in a[0] else None) or p)(real_popen(*a, **kw))
    ))
    return spawned


@pytest.fixture
def codex_installed_v2(codex_fx):
    main, wt1, wt2, _, sha2, home = codex_fx
    bt2 = batch.Batch(main, None, [("r2", str(wt2))], False, True, None, None, "main")
    bt2.main = sha2
    postland.after(bt2, [{"branch": "r2", "worktree": str(wt2), "sha": sha2}])
    return main, wt1, sha2, home / ".codex" / "AGENTS.md"


@pytest.fixture
def codex_lock_holder(codex_installed_v2, tmp_path):
    main = codex_installed_v2[0]
    ready, release = tmp_path / "codex_lock_ready", tmp_path / "codex_lock_release"
    holder = subprocess.Popen(
        [sys.executable, "-c", LOCK_HOLDER_SCRIPT, str(PKG), str(main), str(ready), str(release)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    assert _wait_until(ready.exists), holder.stderr.read() if holder.poll() is not None else "holder not ready"
    yield release
    release.write_text("go", encoding="utf-8")
    holder.wait(timeout=LOCK_WAIT_S)


def test_detached_after_land_cannot_bypass_shared_lock_or_monotonic_receipt(repo_fx, detached_spawns, monkeypatch):
    monkeypatch.setenv(postland_state.LOCK_HELD_ENV, str(postland_state.lock_path_for(repo_fx.main)))
    monkeypatch.setenv(postland_state.LOCK_TOKEN_ENV, "parent-token")
    conf = repo_fx.conf("ok", detached=True)
    _git(repo_fx.main, "merge", "--ff-only", "-q", repo_fx.sha2)
    repo_fx.run_postland(conf, "b2", repo_fx.wt2, repo_fx.sha2)
    assert len(detached_spawns) == 1 and detached_spawns[-1].wait(timeout=LOCK_WAIT_S) == 0
    _git(repo_fx.main, "reset", "--hard", "-q", repo_fx.sha1)
    repo_fx.run_postland(conf, "b1", repo_fx.wt1, repo_fx.sha1)
    assert len(detached_spawns) == 2 and detached_spawns[-1].wait(timeout=LOCK_WAIT_S) == 0
    assert repo_fx.out.read_text(encoding="utf-8").strip() == "v2"
    assert (postland_state.read_receipt(repo_fx.main)["status"],
            postland_state.read_receipt(repo_fx.main)["sha"]) == ("ok", repo_fx.sha2)


@pytest.mark.parametrize(("token", "stale_file"), [
    (None, False),
    ("forged-token", False),
    ("stale-crash-token", True),
], ids=["missing_token", "forged_token", "stale_crash_token"])
def test_untrusted_lock_env_cannot_bypass_codex_rules_receipt(codex_installed_v2, token, stale_file):
    main, wt1, sha2, agents_md = codex_installed_v2
    lock_path = postland_state.lock_path_for(main)
    if stale_file:
        lock_path.with_name(postland_state.LOCK_TOKEN_NAME).write_text(f"{token}\n", encoding="utf-8")
    env = dict(os.environ, **{postland_state.LOCK_HELD_ENV: str(lock_path)})
    if token is not None:
        env[postland_state.LOCK_TOKEN_ENV] = token
    assert not postland_state.is_lock_held_by_parent(wt1, env=env)
    proc = subprocess.run([sys.executable, str(wt1 / "scripts" / "codex_rules.py")],
                          cwd=str(wt1), env=env, capture_output=True, text=True, check=True)
    assert proc.returncode == 0
    assert "# Shared v2" in agents_md.read_text(encoding="utf-8")
    assert postland_state.read_receipt(main)["sha"] == sha2


def test_forged_lock_token_still_serializes_codex_rules_behind_active_lock(codex_installed_v2, codex_lock_holder):
    main, wt1, sha2, agents_md = codex_installed_v2
    forged_env = dict(os.environ, **{
        postland_state.LOCK_HELD_ENV: str(postland_state.lock_path_for(main)),
        postland_state.LOCK_TOKEN_ENV: "forged-while-locked",
    })
    child = subprocess.Popen([sys.executable, str(wt1 / "scripts" / "codex_rules.py")],
                             cwd=str(wt1), env=forged_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    with pytest.raises(subprocess.TimeoutExpired):
        child.wait(timeout=CONTENTION_WAIT_S)
    codex_lock_holder.write_text("go", encoding="utf-8")
    assert child.wait(timeout=LOCK_WAIT_S) == 0
    assert "# Shared v2" in agents_md.read_text(encoding="utf-8")
    assert postland_state.read_receipt(main)["sha"] == sha2


def test_detached_after_land_runs_sync_when_primary_dirty_and_worktree_removed(repo_fx, detached_spawns):
    (repo_fx.main / "dirty.txt").write_text("uncommitted\n", encoding="utf-8")
    repo_fx.run_postland(repo_fx.conf("slow", detached=True), "b2", repo_fx.wt2, repo_fx.sha2)
    _git(repo_fx.main, "worktree", "remove", "--force", str(repo_fx.wt2))
    assert not repo_fx.wt2.exists()
    assert detached_spawns == []
    assert repo_fx.out.read_text(encoding="utf-8").strip() == "v2"
    assert (postland_state.read_receipt(repo_fx.main)["status"],
            postland_state.read_receipt(repo_fx.main)["sha"]) == ("ok", repo_fx.sha2)


def test_land_worktree_after_landing_keeps_primary_repo_when_clean_at_merged(repo_fx, detached_spawns):
    _git(repo_fx.main, "merge", "--ff-only", "-q", repo_fx.sha2)
    bt = repo_fx.batch_for(repo_fx.conf("ok", detached=True), "b2", repo_fx.wt2, repo_fx.sha2)
    land_worktree.after_landing(bt, stack.Branch("b2", str(repo_fx.wt2)), repo_fx.sha2)
    assert pathlib.Path(bt.repo).resolve() == repo_fx.main.resolve()
    assert len(detached_spawns) == 1 and detached_spawns[-1].wait(timeout=LOCK_WAIT_S) == 0
    assert repo_fx.out.read_text(encoding="utf-8").strip() == "v2"
