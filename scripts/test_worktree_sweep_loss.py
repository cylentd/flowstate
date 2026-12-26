"""Ways the sweep could delete the only copy of something. In doubt it keeps the worktree and says why."""
import hashlib
import os
import shutil
import subprocess
import sys

import pytest

from test_worktree_sweep import env, env_template, g, git, stage, write  # noqa: F401

SHOT = "docs/testing/ui/x/a.png"


def only_row(result):
    assert len(result.rows) == 1
    return result.rows[0]


# ---------- what the index holds ----------

@pytest.mark.parametrize("flags", [("-f",), ("-f", "-N")], ids=["staged", "intent-to-add"])
def test_a_force_added_ignored_file_keeps_the_worktree(env, flags):
    wt = env.worktree("fa")
    write(wt, "docs/testing/ui/notes.md", "notes\n")
    git(wt, "add", *flags, "docs/testing/ui/notes.md")
    result = env.run()
    assert (wt / "docs/testing/ui/notes.md").read_text(encoding="utf-8") == "notes\n"
    assert only_row(result)["reason"] == "kept: staged changes: docs/testing/ui/notes.md"


def test_an_ignored_file_already_committed_is_still_saved_to_wip(env):
    wt = env.worktree("fc")
    write(wt, "docs/testing/ui/notes.md", "one\n")
    git(wt, "add", "-f", "docs/testing/ui/notes.md")
    git(wt, "commit", "-m", "notes")
    write(wt, "docs/testing/ui/notes.md", "two\n")
    env.run()
    assert not wt.exists()
    assert git(env.repo, "show", "wip/fc:docs/testing/ui/notes.md") == "two"


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_an_edit_hidden_from_git_status_keeps_the_worktree(env, flag):
    wt = env.worktree("hi")
    git(wt, "update-index", flag, "tracked.txt")
    write(wt, "tracked.txt", "hidden edit\n")
    result = env.run()
    assert (wt / "tracked.txt").read_text(encoding="utf-8") == "hidden edit\n"
    assert only_row(result)["reason"] == "kept: files git status is told to skip: tracked.txt"


# ---------- any index that is not HEAD keeps the worktree ----------

@pytest.mark.parametrize("change, name", [
    (("add", "--chmod=+x", "tracked.txt"), "tracked.txt"), (("rm", "tracked.txt"), "tracked.txt"),
    (("mv", "tracked.txt", "moved.txt"), "moved.txt, tracked.txt"),
], ids=["mode", "delete", "rename"])
def test_a_staged_change_that_matches_the_disk_keeps_the_worktree(env, change, name):
    wt = env.worktree("ix")
    git(wt, *change)
    staged = git(wt, "ls-files", "-s")
    result = env.run()
    assert git(wt, "ls-files", "-s") == staged
    assert only_row(result)["reason"] == "kept: staged changes: " + name


@pytest.mark.parametrize("flags", [(), ("-N",)], ids=["added", "intent-to-add"])
def test_a_staged_new_file_keeps_the_worktree(env, flags):
    wt = env.worktree("ix")
    write(wt, "new.txt", "new\n")
    git(wt, "add", *flags, "new.txt")
    result = env.run()
    assert (wt / "new.txt").exists()
    assert only_row(result)["reason"] == "kept: staged changes: new.txt"


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_staged_content_of_a_flagged_file_removed_from_disk_keeps_the_worktree(env, flag):
    wt = env.worktree("fl")
    stage(wt, "tracked.txt")
    git(wt, "update-index", flag, "tracked.txt")
    (wt / "tracked.txt").unlink()
    result = env.run()
    assert git(wt, "show", ":tracked.txt") == "staged"
    assert only_row(result)["reason"] == "kept: staged changes: tracked.txt"


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_a_flagged_file_removed_from_disk_keeps_the_worktree(env, flag):
    wt = env.worktree("fl")
    git(wt, "update-index", flag, "tracked.txt")
    (wt / "tracked.txt").unlink()
    result = env.run()
    assert wt.exists()
    assert only_row(result)["reason"] == "kept: files git status is told to skip: tracked.txt"


def test_a_staged_submodule_move_that_git_is_told_to_ignore_keeps_the_worktree(env):
    wt = env.worktree("sm")
    stage(wt, ".gitmodules", '[submodule "sub"]\n\tpath = sub\n\turl = ./sub\n\tignore = all\n')
    git(wt, "update-index", "--add", "--cacheinfo", f"160000,{git(wt, 'rev-parse', 'HEAD')},sub")
    git(wt, "commit", "-m", "sub")
    git(wt, "update-index", "--cacheinfo", f"160000,{git(wt, 'rev-parse', 'HEAD')},sub")
    result = env.run()
    assert wt.exists()
    assert only_row(result)["reason"] == "kept: staged changes: sub"


def test_a_missing_folder_with_a_staged_change_keeps_its_index(env):
    wt = env.worktree("mf")
    stage(wt, "tracked.txt")
    shutil.rmtree(wt)
    result = env.run()
    assert len(g.list_worktrees(env.repo)) == 2
    assert only_row(result)["reason"] == "kept: staged changes: tracked.txt"


@pytest.mark.parametrize("probe", ["diff-index", "-v"], ids=["staged", "flagged"])
def test_an_index_git_cannot_read_keeps_the_worktree(env, monkeypatch, probe):
    wt = env.worktree("nx")
    real = g.git

    def slow(path, *args, **kw):
        return (g.TIMEOUT_RC, "", "timed out") if probe in args else real(path, *args, **kw)
    monkeypatch.setattr(g, "git", slow)
    env.run()
    assert wt.exists()


# ---------- folders that are not the worktree's own ----------

@pytest.mark.parametrize("folder", ["docs/testing/ui/dist-preview/inner", "node_modules/pkg", "node_modules/a/b/c"])
@pytest.mark.parametrize("bare", [(), ("--bare",)], ids=["normal", "bare"])
def test_a_repo_inside_a_cache_folder_keeps_the_worktree(env, folder, bare):
    wt = env.worktree("nc")
    subprocess.run(["git", "init", *bare, str(wt / folder)], check=True, capture_output=True)
    result = env.run()
    assert (wt / folder).exists()
    assert only_row(result)["reason"] == "kept: nested repo: " + folder


@pytest.mark.parametrize("marker", [(".GIT/head",), ("Head", "Objects/keep")], ids=["dot-git", "bare"])
def test_repo_markers_in_another_case_keep_the_worktree(env, marker):
    wt = env.worktree("mc")
    for rel in marker:
        write(wt, "node_modules/pkg/" + rel, "ref: refs/heads/main\n")
    result = env.run()
    assert (wt / "node_modules/pkg" / marker[0]).exists()
    assert only_row(result)["reason"] == "kept: nested repo: node_modules/pkg"


# Git deletes through a Windows junction, so it keeps the worktree. Elsewhere git removes a symlink as a link.
if sys.platform == "win32":
    import _winapi
    LINK, LINK_REASON = _winapi.CreateJunction, "kept: junction: node_modules"
else:
    LINK, LINK_REASON = os.symlink, "dirty and idle"


def test_a_linked_folder_never_costs_the_files_it_points_at(env):
    wt = env.worktree("jn")
    write(env.root, "outside/precious.txt", "p")
    LINK(str(env.root / "outside"), str(wt / "node_modules"))
    result = env.run()
    assert (env.root / "outside/precious.txt").read_text(encoding="utf-8") == "p"
    assert only_row(result)["reason"] == LINK_REASON


def test_an_ignored_file_in_a_tracked_folder_named_like_a_cache_keeps_the_worktree(env):
    wt = env.worktree("tb")
    stage(wt, "build/tool.py", "code\n")
    git(wt, "commit", "-m", "tool")
    write(wt, "build/.env", "KEY=1\n")
    result = env.run()
    assert (wt / "build/.env").read_text(encoding="utf-8") == "KEY=1\n"
    assert only_row(result)["reason"] == "kept: ignored files: build/.env"


@pytest.mark.parametrize("staging", [("rm", "build/tool.py"), ("mv", "build/tool.py", "tool.py")],
                         ids=["deleted", "moved"])
def test_staging_away_the_last_tracked_file_keeps_the_ignored_files_beside_it(env, staging):
    wt = env.worktree("sd")
    stage(wt, "build/tool.py", "code\n")
    git(wt, "commit", "-m", "tool")
    write(wt, "build/.env", "KEY=1\n")
    git(wt, *staging)
    result = env.run()
    assert (wt / "build/.env").read_text(encoding="utf-8") == "KEY=1\n"
    assert only_row(result)["reason"] == "kept: ignored files: build/.env"


@pytest.mark.parametrize("tracked, on_disk", [("build", "Build"), ("Build", "build"), ("pkg/build", "Pkg/build")],
                         ids=["upper", "lower", "parent"])
def test_a_tracked_folder_recased_on_disk_keeps_the_ignored_files_in_it(env, tracked, on_disk):
    wt = env.worktree("rc")
    stage(wt, f"{tracked}/tool.py", "code\n")
    git(wt, "commit", "-m", "tool")
    write(wt, f"{tracked}/.env", "KEY=1\n")
    os.rename(wt / tracked.split("/")[0], wt / on_disk.split("/")[0])
    result = env.run()
    assert (wt / on_disk / ".env").read_text(encoding="utf-8") == "KEY=1\n"
    assert only_row(result)["reason"] == f"kept: ignored files: {on_disk}/.env"


def test_recasing_a_tracked_folder_never_turns_a_kept_file_into_a_cache(env):
    wt = env.worktree("rs")
    stage(wt, "pkg/.gitignore", ".claude/\n")
    git(wt, "commit", "-m", "ignore")
    write(wt, "pkg/.claude/settings.local.json", "{}\n")
    os.rename(wt / "pkg", wt / "Pkg")
    env.run()
    assert (wt / "Pkg/.claude/settings.local.json").exists()


def test_a_staged_deletion_of_a_file_recased_on_disk_keeps_the_worktree(env):
    wt = env.worktree("sr")
    git(wt, "rm", "--cached", "tracked.txt")
    os.rename(wt / "tracked.txt", wt / "Tracked.txt")
    result = env.run()
    assert (wt / "Tracked.txt").exists()
    assert only_row(result)["reason"] == "kept: staged changes: tracked.txt"


def test_a_cache_inside_a_tracked_folder_named_like_a_cache_does_not_keep(env):
    wt = env.worktree("tc")
    stage(wt, "build/tool.py", "code\n")
    git(wt, "commit", "-m", "tool")
    write(wt, "build/node_modules/m.js", "x")
    env.run()
    assert not wt.exists()


# ---------- changes made while the sweep runs ----------

def write_after_copying(monkeypatch, wt, rel):
    real = g.copy_captures

    def copy_then_write(*args):
        out = real(*args)
        write(wt, rel, "late\n")
        return out
    monkeypatch.setattr(g, "copy_captures", copy_then_write)


@pytest.mark.parametrize("rel, detail", [
    ("tracked.txt", "changed during the sweep"), ("late.txt", "changed during the sweep"),
    (".env", "not saved: .env"), ("docs/testing/ui/late.png", "not saved: docs/testing/ui/late.png"),
], ids=["tracked", "untracked", "ignored", "capture"])
def test_a_change_made_while_captures_are_copied_keeps_a_dirty_worktree(env, monkeypatch, rel, detail):
    wt = env.worktree("la")
    write(wt, "new.txt", "fresh\n")
    write_after_copying(monkeypatch, wt, rel)
    row = only_row(env.run())
    assert (wt / rel).read_text(encoding="utf-8") == "late\n"
    assert (row["outcome"], row["detail"]) == ("failed", detail)


@pytest.mark.parametrize("rel, detail", [(".env", "not saved: .env"), ("late.txt", "dirty on re-check")])
def test_a_change_made_while_captures_are_copied_keeps_a_clean_worktree(env, monkeypatch, rel, detail):
    wt = env.worktree("lc")
    write_after_copying(monkeypatch, wt, rel)
    row = only_row(env.run())
    assert (wt / rel).read_text(encoding="utf-8") == "late\n"
    assert (row["outcome"], row["detail"]) == ("failed", detail)


def test_a_commit_made_while_captures_are_copied_keeps_a_detached_worktree(env, monkeypatch):
    wt = env.worktree("ld")
    git(wt, "checkout", "--detach")
    real = g.copy_captures

    def copy_then_commit(*args):
        git(wt, "commit", "--allow-empty", "-m", "late")
        return real(*args)
    monkeypatch.setattr(g, "copy_captures", copy_then_commit)
    row = only_row(env.run())
    assert git(wt, "log", "-1", "--format=%s") == "late"
    assert (row["outcome"], row["detail"]) == ("failed", "HEAD moved during the sweep")


def test_a_failed_file_listing_never_reads_as_a_complete_snapshot(env, monkeypatch):
    wt = env.worktree("ls")
    write(wt, "new.txt", "fresh\n")
    real = g.git

    def slow(path, *args, **kw):
        return (g.TIMEOUT_RC, "", "timed out") if args[:2] == ("ls-files", "-o") else real(path, *args, **kw)
    monkeypatch.setattr(g, "git", slow)
    env.run()
    assert (wt / "new.txt").read_text(encoding="utf-8") == "fresh\n"


# ---------- the capture store ----------

def capture(env, name, data):
    shot = env.worktree(name) / SHOT
    shot.parent.mkdir(parents=True)
    shot.write_bytes(data)
    return shot


def test_a_partial_earlier_copy_keeps_the_original_capture(env):
    shot = capture(env, "pc", b"FULL IMAGE")
    store = env.root / "captures/demo/docs/testing/ui/x"
    store.mkdir(parents=True)
    (store / "a.png").write_bytes(b"OTHER")
    partial = store / f"a.{hashlib.sha256(b'FULL IMAGE').hexdigest()[:8]}.png"
    partial.write_bytes(b"FULL")
    row = only_row(env.run())
    assert (shot.read_bytes(), partial.read_bytes()) == (b"FULL IMAGE", b"FULL")
    assert (row["outcome"], row["detail"]) == ("failed", "captures not stored: " + SHOT)


def test_a_copy_that_stops_early_keeps_the_original_capture(env, monkeypatch):
    shot = capture(env, "tr", b"FULL IMAGE")

    def truncated(src, dst):
        with open(dst, "wb") as fh:
            fh.write(b"FULL")
    monkeypatch.setattr(g.shutil, "copy2", truncated)
    row = only_row(env.run())
    assert shot.read_bytes() == b"FULL IMAGE"
    assert (row["outcome"], row["detail"]) == ("failed", "captures not stored: " + SHOT)


def test_a_failed_capture_copy_leaves_no_wip_branch_behind(env, monkeypatch):
    shot = capture(env, "nb", b"FULL IMAGE")
    write(env.repo, ".claude/worktrees/nb/new.txt", "fresh\n")
    monkeypatch.setattr(g.shutil, "copy2", lambda src, dst: None)
    env.run()
    assert shot.exists()
    assert "wip/nb" not in env.branches()


# ---------- removal itself ----------

def test_a_folder_git_does_not_remove_is_left_alone(env, monkeypatch):
    wt = env.worktree("nr")
    real = g.git

    def refuses(path, *args, **kw):
        if args[:2] == ("worktree", "remove"):
            return 128, "", f"fatal: '{wt}' is not a working tree"
        return real(path, *args, **kw)
    monkeypatch.setattr(g, "git", refuses)
    assert only_row(env.run())["outcome"] == "failed"
    assert (wt / "tracked.txt").exists()


def test_a_held_worktree_whose_folder_is_missing_keeps_its_detached_commit(env):
    wt = env.worktree("hm")
    git(wt, "checkout", "--detach")
    git(wt, "commit", "--allow-empty", "-m", "work")
    head = git(wt, "rev-parse", "HEAD")
    env.ledger([{"id": 1, "state": "running", "note": "hm"}])
    shutil.rmtree(wt)
    env.run()
    assert head in [w["head"] for w in g.list_worktrees(env.repo)]


def test_a_missing_worktree_nobody_holds_is_unregistered(env):
    shutil.rmtree(env.worktree("um"))
    env.run()
    assert len(g.list_worktrees(env.repo)) == 1
