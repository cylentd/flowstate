"""Tests for worktree_sweep.py. Run: python -m pytest scripts/test_worktree_sweep.py -q

The sweep removes finished git worktrees on a schedule (a demo-app disk filled with 124 of them on
2026-11-20). `classify` is table-tested; the rest runs real git in tmp_path with every root pointed there.
"""
import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import worktree_sweep as ws  # noqa: E402
import worktree_sweep_git as g  # noqa: E402

H = 3600
NOW = 1_000_000.0


IDLE_CLEAN = dict(in_home=True, locked=False, live=False, mid_op=False, ledger_open=False, dirty=False,
                  last_active=NOW - 7 * H, detached=False, contained=True, secrets=[], blockers=[])

CASES = [
    ("clean idle 7h removes", {}, "remove", False),
    ("clean idle 5h keeps", dict(last_active=NOW - 5 * H), "keep", False),
    ("dirty idle 25h saves", dict(dirty=True, last_active=NOW - 25 * H), "save", False),
    ("dirty idle 23h keeps", dict(dirty=True, last_active=NOW - 23 * H), "keep", False),
    ("open ledger item keeps", dict(ledger_open=True, last_active=NOW - 99 * H), "keep", False),
    ("outside known homes skips", dict(in_home=False, last_active=NOW - 99 * H), "skip", False),
    ("locked skips", dict(locked=True, last_active=NOW - 99 * H), "skip", False),
    ("live process skips", dict(live=True, last_active=NOW - 99 * H), "skip", False),
    ("mid operation skips", dict(mid_op=True, last_active=NOW - 99 * H), "skip", False),
    ("detached not in main removes with keep branch", dict(detached=True, contained=False), "remove", True),
    ("detached in main needs no keep branch", dict(detached=True, contained=True), "remove", False),
    ("ignored unknown files keep", dict(blockers=[".env"]), "keep", False),
    ("nested repo keeps", dict(nested=["inner"]), "keep", False),
    ("secret in dirty keeps", dict(dirty=True, last_active=NOW - 99 * H, secrets=[".env.local"]), "keep", False),
]


@pytest.mark.parametrize("name,kw,kind,keep_branch", CASES, ids=[c[0] for c in CASES])
def test_classify(name, kw, kind, keep_branch):
    action = ws.classify(ws.Facts(**{**IDLE_CLEAN, **kw}), NOW)
    assert (action.kind, action.keep_branch) == (kind, keep_branch)


# ---------- integration with real git ----------

def git(path, *args):
    r = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


# The global pre-commit hook refuses commits on main, so the seed commit goes through a branch.
SEED_GIT = (("config", "user.email", "t@example.com"), ("config", "user.name", "t"), ("checkout", "-b", "seed"),
            ("add", "-A"), ("commit", "-m", "init"), ("push", "origin", "seed:main"), ("fetch", "origin"))


class Env:
    def __init__(self, root):
        self.root, self.repo = root, root / "Github" / "demo"
        self.cfg = ws.Config(*(str(root / d) for d in ("Projects", "Github", "t3", "conductor", "captures", "jobs")),
                             disk=str(root))

    def ledger(self, items):
        os.makedirs(self.cfg.conductor, exist_ok=True)
        (self.root / "conductor" / "ledger.json").write_text(json.dumps({"items": items}), encoding="utf-8")

    def worktree(self, name, branch=None):
        path = self.repo / ".claude" / "worktrees" / name
        git(self.repo, "worktree", "add", str(path), "-b", branch or name, "origin/main")
        return path

    def log(self):
        return (self.root / "jobs" / "worktree-sweep.log").read_text(encoding="utf-8")

    def run(self, **kw):
        kw.setdefault("clean_idle_s", 0)
        kw.setdefault("dirty_idle_s", 0)
        kw.setdefault("cmdlines", lambda: [])
        return ws.sweep(self.cfg, **kw)

    def branches(self):
        return git(self.repo, "branch", "--format=%(refname:short)").split()


@pytest.fixture(scope="module")
def env_template(tmp_path_factory):
    seed = Env(tmp_path_factory.mktemp("sweep-template"))
    origin = seed.root / "origin.git"
    subprocess.run(["git", "init", "--bare", "--template=", "-b", "main", str(origin)],
                   check=True, capture_output=True)
    seed.repo.parent.mkdir(parents=True)
    subprocess.run(["git", "clone", "--template=", str(origin), str(seed.repo)],
                   check=True, capture_output=True)
    (seed.repo / ".gitignore").write_text(".env\nnode_modules/\ndocs/testing/ui/\n", encoding="utf-8")
    (seed.repo / "tracked.txt").write_text("one\n", encoding="utf-8")
    # Each copy fetches from its own bare repository.
    git(seed.repo, "remote", "set-url", "origin", "../../origin.git")
    for args in SEED_GIT:
        git(seed.repo, *args)
    seed.ledger([])
    return seed.root


@pytest.fixture()
def env(tmp_path, env_template):
    shutil.copytree(env_template, tmp_path, dirs_exist_ok=True)
    return Env(tmp_path)


def test_clean_worktree_removed_branch_survives(env):
    wt = env.worktree("a")
    env.run()
    assert not wt.exists()
    assert "a" in env.branches()


def test_dirty_worktree_saved_to_wip_branch(env):
    wt = env.worktree("b")
    (wt / "tracked.txt").write_text("changed\n", encoding="utf-8")
    (wt / "new.txt").write_text("fresh\n", encoding="utf-8")
    (wt / "node_modules").mkdir()
    (wt / "node_modules" / "m.js").write_text("x", encoding="utf-8")
    env.run()
    assert not wt.exists()
    files = git(env.repo, "ls-tree", "-r", "--name-only", "wip/b").split()
    assert "new.txt" in files and "node_modules/m.js" not in files
    assert git(env.repo, "show", "wip/b:tracked.txt") == "changed"
    assert git(env.repo, "rev-parse", "wip/b^") == git(env.repo, "rev-parse", "b")


def test_dry_run_changes_nothing(env):
    wt = env.worktree("c")
    dirty = env.worktree("d")
    (dirty / "x.txt").write_text("x", encoding="utf-8")
    env.run(dry_run=True)
    assert wt.exists() and dirty.exists()
    assert "wip/d" not in env.branches()
    assert not os.path.exists(os.path.join(env.cfg.jobs, "worktree-sweep.log"))


def test_open_ledger_item_keeps_worktree(env):
    wt = env.worktree("e")
    env.ledger([{"id": 1, "state": "running", "branch": "other", "note": "building in e", "title": "t"}])
    env.run()
    assert wt.exists()


def test_landed_ledger_item_does_not_keep(env):
    wt = env.worktree("f")
    env.ledger([{"id": 1, "state": "landed", "branch": "f", "note": "f", "title": "f"}])
    env.run()
    assert not wt.exists()


def test_ignored_env_keeps_clean_worktree(env):
    wt = env.worktree("g")
    (wt / ".env").write_text("SECRET=1\n", encoding="utf-8")
    result = env.run()
    assert wt.exists()
    row = [r for r in result.rows if r["folder"] == "g"][0]
    assert row["reason"].startswith("kept: ignored files") and ".env" in row["reason"]


def test_ignored_node_modules_does_not_keep(env):
    wt = env.worktree("h")
    (wt / "node_modules" / "pkg").mkdir(parents=True)
    (wt / "node_modules" / "pkg" / "i.js").write_text("x", encoding="utf-8")
    env.run()
    assert not wt.exists()


def test_ignored_png_copied_to_capture_store(env):
    wt = env.worktree("i")
    shot = wt / "docs" / "testing" / "ui" / "x" / "a.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"PNGDATA")
    env.run()
    assert not wt.exists()
    stored = env.root / "captures" / "demo" / "docs" / "testing" / "ui" / "x" / "a.png"
    assert stored.read_bytes() == b"PNGDATA"


def test_merge_head_keeps_worktree(env):
    wt = env.worktree("j")
    gitdir = git(wt, "rev-parse", "--absolute-git-dir")
    with open(os.path.join(gitdir, "MERGE_HEAD"), "w", encoding="utf-8") as f:
        f.write(git(wt, "rev-parse", "HEAD") + "\n")
    env.run()
    assert wt.exists()


def test_dirty_with_untracked_secret_kept_no_wip(env):
    wt = env.worktree("k")
    (wt / ".env.local").write_text("S=1\n", encoding="utf-8")
    env.run()
    assert wt.exists()
    assert "wip/k" not in env.branches()


def test_live_process_keeps_worktree(env):
    wt = env.worktree("l")
    env.run(cmdlines=lambda: ["node " + str(wt).replace("\\", "/") + "/server.js"])
    assert wt.exists()


def test_detached_head_not_in_main_gets_keep_branch(env):
    wt = env.worktree("m")
    (wt / "n.txt").write_text("n", encoding="utf-8")
    git(wt, "add", "n.txt")
    git(wt, "commit", "-m", "work")
    git(wt, "checkout", "--detach")
    env.run()
    assert not wt.exists()
    assert "keep/m" in env.branches()


def test_summary_log_and_json_written(env):
    env.worktree("n")
    env.run()
    line = open(os.path.join(env.cfg.jobs, "worktree-sweep.log"), encoding="utf-8").read().strip()
    assert " removed 1 saved 0 kept 0 skipped " in line and line.endswith("GB")
    data = json.load(open(os.path.join(env.cfg.jobs, "worktree-sweep.json"), encoding="utf-8"))
    assert [r["folder"] for r in data["rows"]] == ["n"]


def test_default_thresholds_keep_a_fresh_worktree(env):
    wt = env.worktree("o")
    ws.sweep(env.cfg, cmdlines=lambda: [])
    assert wt.exists()


# ---------- review fixes (2026-11-20) ----------

def test_untracked_nested_repo_kept_not_snapshotted(env):
    wt = env.worktree("n1")
    subprocess.run(["git", "init", str(wt / "inner")], check=True, capture_output=True)
    (wt / "inner" / "f.txt").write_text("x", encoding="utf-8")
    result = env.run()
    assert (wt / "inner" / ".git").exists()
    assert "wip/n1" not in env.branches()
    assert "kept: nested repo" in result.rows[0]["reason"]


def test_ignored_nested_repo_keeps_clean_worktree(env):
    wt = env.worktree("n2")
    (wt / "docs" / "testing" / "ui" / "x" / ".git").mkdir(parents=True)
    (wt / "docs" / "testing" / "ui" / "x" / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    result = env.run()
    assert wt.exists()
    assert "kept: nested repo" in result.rows[0]["reason"]


def test_snapshot_refuses_when_worktree_changes_during_snapshot(env, monkeypatch):
    wt = env.worktree("s1")
    (wt / "a.txt").write_text("a", encoding="utf-8")
    real = g.git

    def racing(path, *args, **kw):
        out = real(path, *args, **kw)
        if args[0] == "write-tree":
            (wt / "late.txt").write_text("late", encoding="utf-8")
        return out
    monkeypatch.setattr(g, "git", racing)
    sha, err = g.snapshot(str(wt), "s1")
    assert sha is None and "match" in err


@pytest.mark.parametrize("probe, keeper", [
    ("--ignored=matching", lambda wt: (wt / ".env").write_text("SECRET=1\n", encoding="utf-8")),
    ("--absolute-git-dir", lambda wt: open(os.path.join(
        g.git(str(wt), "rev-parse", "--absolute-git-dir")[1], "MERGE_HEAD"), "w").close()),
])
def test_a_timed_out_safety_probe_never_reads_as_all_clear(env, monkeypatch, probe, keeper):
    # Each worktree holds the one thing that probe exists to see; a timeout must not hide it.
    wt = env.worktree("t1")
    keeper(wt)
    real = g.git

    def slow(path, *args, **kw):
        if probe in args and os.path.normcase(str(path)) == os.path.normcase(str(wt)):
            return g.TIMEOUT_RC, "", "timed out"
        return real(path, *args, **kw)
    monkeypatch.setattr(g, "git", slow)
    result = env.run()
    assert wt.exists()
    row = [r for r in result.rows if r["folder"] == "t1"][0]
    assert not row["reason"].startswith("removed")


def test_same_capture_path_different_bytes_keeps_both(env):
    for name, data in (("p", b"AAA"), ("q", b"BBB"), ("r", b"AAA")):
        shot = env.worktree(name) / "docs" / "testing" / "ui" / "x" / "a.png"
        shot.parent.mkdir(parents=True)
        shot.write_bytes(data)
    env.run()
    folder = env.root / "captures" / "demo" / "docs" / "testing" / "ui" / "x"
    assert sorted(p.read_bytes() for p in folder.iterdir()) == [b"AAA", b"BBB"]


def test_missing_folder_detached_head_gets_keep_branch(env):
    wt = env.worktree("gone")
    (wt / "n.txt").write_text("n", encoding="utf-8")
    git(wt, "add", "n.txt")
    git(wt, "commit", "-m", "work")
    git(wt, "checkout", "--detach")
    shutil.rmtree(wt)
    env.run()
    assert "keep/gone" in env.branches()


@pytest.mark.parametrize("content", [None, "{half", "{}", '{"items": "x"}'])
def test_bad_ledger_aborts_without_changes(env, content):
    wt = env.worktree("lg")
    path = env.root / "conductor" / "ledger.json"
    path.unlink() if content is None else path.write_text(content, encoding="utf-8")
    result = env.run()
    assert wt.exists() and result.aborted
    assert "aborted" in env.log()


def test_absent_ledger_dir_aborts_without_changes(env):
    wt = env.worktree("lg2")
    shutil.rmtree(env.cfg.conductor)
    assert env.run().aborted
    assert wt.exists()


def test_process_query_failure_treats_every_worktree_as_live(env):
    wt = env.worktree("pq")
    result = env.run(cmdlines=lambda: None)
    assert wt.exists()
    assert result.rows[0]["reason"] == "in use by a running process"


def test_ledger_branch_equality_keeps_worktree(env):
    wt = env.worktree("wtq1", branch="feature-x")
    env.ledger([{"id": 1, "state": "running", "branch": "feature-x", "note": "n", "title": "t"}])
    env.run()
    assert wt.exists()


def test_existing_wip_branch_gets_numbered_suffix_and_is_untouched(env):
    wt = env.worktree("w2")
    git(env.repo, "branch", "wip/w2", "origin/main")
    (wt / "new.txt").write_text("fresh\n", encoding="utf-8")
    env.run()
    assert git(env.repo, "show", "wip/w2-2:new.txt") == "fresh"
    assert git(env.repo, "rev-parse", "wip/w2") == git(env.repo, "rev-parse", "origin/main")


def test_execute_refuses_remove_when_worktree_turned_dirty(env):
    wt = env.worktree("rc")
    (wt / "late.txt").write_text("late", encoding="utf-8")
    row = g.list_worktrees(env.repo)[1]
    outcome = ws.execute(str(env.repo), row, ws.Action("remove", "x"), env.cfg)
    assert outcome == ("failed", "dirty on re-check")
    assert wt.exists()


def test_fetch_failure_skips_removals_for_that_repo(env):
    wt = env.worktree("ff")
    git(env.repo, "remote", "set-url", "origin", str(env.root / "nope.git"))
    result = env.run()
    assert wt.exists()
    assert "fetch failed" in result.rows[0]["reason"]


def test_git_calls_have_timeouts_and_never_prompt(monkeypatch):
    seen = []

    def fake(cmd, **kw):
        seen.append(kw)
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])
    monkeypatch.setattr(g.subprocess, "run", fake)
    assert g.fetch("x") is False
    assert g.git("x", "status")[0] == g.TIMEOUT_RC
    assert [kw["timeout"] for kw in seen] == [60, 120]
    assert all(kw["env"]["GIT_TERMINAL_PROMPT"] == "0" for kw in seen)


def test_unreadable_ignored_folder_keeps_worktree(env, monkeypatch):
    wt = env.worktree("ur")
    (wt / "docs" / "testing" / "ui").mkdir(parents=True)
    (wt / "docs" / "testing" / "ui" / "a.png").write_bytes(b"x")

    def denied(top, onerror=None, **kw):
        onerror(OSError("denied"))
        return iter(())
    monkeypatch.setattr(g.os, "walk", denied)
    result = env.run()
    assert wt.exists()
    assert "unreadable" in result.rows[0]["reason"]


def test_crash_mid_run_still_records_earlier_repos(env, monkeypatch):
    env.worktree("cr")
    real, calls = ws.sweep_repo, []

    def flaky(*a, **kw):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("boom")
        return real(*a, **kw)
    monkeypatch.setattr(ws, "sweep_repo", flaky)
    monkeypatch.setattr(ws, "find_repos", lambda cfg, only=None: [str(env.repo)] * 2)
    with pytest.raises(RuntimeError):
        env.run()
    data = json.load(open(env.root / "jobs" / "worktree-sweep.json", encoding="utf-8"))
    assert [r["folder"] for r in data["rows"]] == ["cr"]
    assert "crashed" in env.log()


def test_wake_home_is_outside_every_worktree_home_so_it_is_never_swept(tmp_path):
    cfg = ws.Config(*(str(tmp_path / d) for d in ("Projects", "Github", "t3", "conductor", "captures", "jobs")),
                    str(tmp_path))
    repo = str(tmp_path / "Github" / "agent-config")
    wake = {"path": repo + "/.claude/wake-home", "branch": None, "locked": False, "head": "0" * 40}
    facts = ws.gather(repo, wake, ws.homes_for(cfg, repo), [], [])
    assert facts.in_home is False
    assert ws.classify(facts, now=0).kind == "skip"


# ---------- review fixes (2026-12-26): two data-loss paths ----------

def write(wt, rel, text):
    (wt / rel).parent.mkdir(parents=True, exist_ok=True)
    (wt / rel).write_text(text, encoding="utf-8")


def ignore_dist(env):
    write(env.repo, ".git/info/exclude", "dist-*\n")


@pytest.mark.parametrize("rel", ["docs/testing/ui/dist-feedback.md", "dist-notes.md"])
def test_ignored_file_named_like_a_cache_folder_keeps_the_worktree(env, rel):
    ignore_dist(env)
    wt = env.worktree("df")
    write(wt, rel, "feedback\n")
    result = env.run()
    assert (wt / rel).read_text(encoding="utf-8") == "feedback\n"
    assert result.rows[0]["reason"] == "kept: ignored files: " + rel


def test_ignored_folders_matching_a_cache_pattern_do_not_keep(env):
    ignore_dist(env)
    wt = env.worktree("dc")
    write(wt, "docs/testing/ui/dist-preview/bundle.js", "js")
    write(wt, "dist-out/app.js", "js")
    env.run()
    assert not wt.exists()


@pytest.mark.parametrize("rel, cache", [
    ("docs/testing/ui/dist-feedback.md", False), ("build", False), ("app.log/", False),
    (".claude/settings.local.json/", False), ("dist-preview/", True), ("docs/testing/ui/dist-preview/bundle.js", True),
    ("node_modules/", True), ("docs/testing/ui/debug.log", True),
])
def test_cache_patterns_tell_folders_from_files(rel, cache):
    assert g.is_cache(rel) is cache


def stage(wt, rel, text="staged\n"):
    write(wt, rel, text)
    git(wt, "add", rel)


@pytest.mark.parametrize("rel, on_disk", [
    ("tracked.txt", "working\n"), ("tracked.txt", "one\n"), ("added.txt", "working\n"),
], ids=["modified-twice", "modified-then-reverted", "added-then-modified"])
def test_staged_version_replaced_on_disk_keeps_the_worktree(env, rel, on_disk):
    wt = env.worktree("st")
    stage(wt, rel)
    write(wt, rel, on_disk)
    result = env.run()
    assert git(wt, "show", f":{rel}") == "staged"
    assert result.rows[0]["reason"] == "kept: staged changes: " + rel


@pytest.mark.parametrize("rel", ["added.txt", "tracked.txt"])
def test_staged_version_deleted_on_disk_keeps_the_worktree(env, rel):
    wt = env.worktree("st")
    stage(wt, rel)
    (wt / rel).unlink()
    result = env.run()
    assert git(wt, "show", f":{rel}") == "staged"
    assert result.rows[0]["reason"] == "kept: staged changes: " + rel


def test_staged_deletion_of_a_file_still_on_disk_keeps_the_worktree(env):
    wt = env.worktree("st")
    git(wt, "rm", "--cached", "tracked.txt")
    result = env.run()
    assert (wt / "tracked.txt").exists()
    assert result.rows[0]["reason"] == "kept: staged changes: tracked.txt"


def test_staged_file_git_would_pair_into_a_rename_keeps_the_worktree(env):
    wt = env.worktree("st")
    stage(wt, "added.txt")
    (wt / "added.txt").unlink()
    write(wt, "other.txt", "staged\n")
    git(wt, "add", "--intent-to-add", "other.txt")
    env.run()
    assert git(wt, "show", ":added.txt") == "staged"


def test_snapshot_refuses_when_staged_differs_from_the_working_file(env):
    wt = env.worktree("st")
    stage(wt, "tracked.txt")
    write(wt, "tracked.txt", "working\n")
    assert g.snapshot(str(wt), "st") == (None, "staged changes: tracked.txt")


def test_staged_matching_the_working_file_keeps_the_worktree(env):
    wt = env.worktree("st")
    stage(wt, "tracked.txt")
    result = env.run()
    assert git(wt, "show", ":tracked.txt") == "staged"
    assert result.rows[0]["reason"] == "kept: staged changes: tracked.txt"
    assert "wip/st" not in env.branches()


def test_changed_files_reports_the_whole_path_of_an_unstaged_edit(env):
    wt = env.worktree("cf")
    write(wt, "tracked.txt", "edited\n")
    assert g.changed_files(str(wt)) == (["tracked.txt"], [])
