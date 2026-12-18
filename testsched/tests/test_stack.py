"""Tests for testsched.stack (SPEC 12 steps 3, 5, 6). Run: python -m pytest testsched/tests/test_stack.py

Every git test builds a scratch bare origin, a main clone and one linked worktree per branch, with git's
global and system config replaced by a temp file, so nothing reads or writes a real repo's state.
"""
import math
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from testsched import stack  # noqa: E402

BASE_TEXT = "line one\nline two\nline three\n"


@pytest.fixture(autouse=True)
def isolated_git(tmp_path, monkeypatch):
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[user]\n\tname = t\n\temail = t@t\n[commit]\n\tgpgsign = false\n"
                   "[init]\n\tdefaultBranch = main\n[core]\n\tautocrlf = false\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("LOADGATE_HOME", str(tmp_path / "lg"))


def git(cwd, *args):
    out = subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)
    return out.stdout.strip()


def commit_file(cwd, name, text, msg):
    (cwd / name).write_text(text)
    git(cwd, "add", name)
    git(cwd, "commit", "-q", "-m", msg)
    return git(cwd, "rev-parse", "HEAD")


class Scratch:
    """A bare origin, a clone of it at `main`, and helpers to add branch worktrees."""

    def __init__(self, root):
        self.root = root
        self.origin = root / "origin.git"
        git(root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.main = root / "main"
        git(root, "clone", "-q", str(self.origin), str(self.main))
        commit_file(self.main, "base.txt", BASE_TEXT, "base")
        commit_file(self.main, ".gitattributes", "gen.txt merge=ours\n", "attrs")
        commit_file(self.main, "gen.txt", "generated v0\n", "generated file")
        git(self.main, "push", "-q", "origin", "HEAD:main")
        git(self.main, "fetch", "-q", "origin")

    def branch(self, name, file, text):
        wt = self.root / f"wt_{name}"
        git(self.main, "worktree", "add", "-q", "-b", name, str(wt), "origin/main")
        commit_file(wt, file, text, f"{name}: {file}")
        return stack.Branch(name, str(wt))

    def push_to_main(self, file, text):
        other = self.root / "other"
        if not other.exists():
            git(self.root, "clone", "-q", str(self.origin), str(other))
        git(other, "pull", "-q", "--ff-only")
        sha = commit_file(other, file, text, f"main: {file}")
        git(other, "push", "-q", "origin", "HEAD:main")
        return sha


@pytest.fixture
def repo(tmp_path):
    return Scratch(tmp_path)


def sha_of(repo, ref):
    return git(repo.main, "rev-parse", ref)


def files_in(repo, ref):
    return git(repo.main, "diff-tree", "--no-commit-id", "--name-only", "-r", ref).splitlines()


# ---- step 3: stack ----

def test_three_branches_stack_into_one_chain_whose_top_holds_each_lower_commit(repo):
    branches = [repo.branch("b1", "a.txt", "a\n"), repo.branch("b2", "b.txt", "b\n"),
                repo.branch("b3", "c.txt", "c\n")]

    result = stack.stack(branches, base="origin/main")

    assert result.ejected == []
    assert [s.branch for s in result.stacked] == ["b1", "b2", "b3"]
    assert [s.sha for s in result.stacked] == [sha_of(repo, b) for b in ("b1", "b2", "b3")]
    in_top = git(repo.main, "rev-list", "--reverse", "origin/main..b3").splitlines()
    assert in_top == [sha_of(repo, "b1"), sha_of(repo, "b2"), sha_of(repo, "b3")]
    assert stack.chain(branches[2].worktree, "origin/main") == in_top


def test_each_stacked_commit_keeps_its_own_change_and_message(repo):
    branches = [repo.branch("b1", "a.txt", "a\n"), repo.branch("b2", "b.txt", "b\n"),
                repo.branch("b3", "c.txt", "c\n")]

    stack.stack(branches, base="origin/main")

    assert [files_in(repo, b) for b in ("b1", "b2", "b3")] == [["a.txt"], ["b.txt"], ["c.txt"]]
    assert git(repo.main, "log", "-1", "--format=%s", "b2") == "b2: b.txt"
    assert git(repo.main, "rev-parse", "b2~1") == sha_of(repo, "b1")
    assert git(repo.main, "rev-parse", "b1~1") == sha_of(repo, "origin/main")


def test_branch_i_tree_is_main_plus_branches_one_to_i(repo):
    branches = [repo.branch("b1", "a.txt", "a\n"), repo.branch("b2", "b.txt", "b\n"),
                repo.branch("b3", "c.txt", "c\n")]

    stack.stack(branches, base="origin/main")

    wt2 = repo.root / "wt_b2"
    assert sorted(p.name for p in wt2.iterdir() if p.name != ".git") == [
        ".gitattributes", "a.txt", "b.txt", "base.txt", "gen.txt"]


def test_a_conflicting_middle_branch_is_ejected_and_the_third_stacks_on_the_first(repo):
    b1 = repo.branch("b1", "base.txt", "line ONE\nline two\nline three\n")
    b2 = repo.branch("b2", "base.txt", "line 1\nline two\nline three\n")
    b3 = repo.branch("b3", "c.txt", "c\n")
    b2_before = sha_of(repo, "b2")

    result = stack.stack([b1, b2, b3], base="origin/main")

    assert [s.branch for s in result.stacked] == ["b1", "b3"]
    assert [(e.branch, e.reason) for e in result.ejected] == [("b2", "conflict")]
    assert result.ejected[0].paths == ["base.txt"]
    assert git(repo.main, "rev-parse", "b3~1") == sha_of(repo, "b1")
    assert sha_of(repo, "b2") == b2_before


def test_an_ejected_branch_is_left_clean_with_no_rebase_in_progress(repo):
    b1 = repo.branch("b1", "base.txt", "line ONE\nline two\nline three\n")
    b2 = repo.branch("b2", "base.txt", "line 1\nline two\nline three\n")

    stack.stack([b1, b2], base="origin/main")

    assert git(b2.worktree, "status", "--porcelain") == ""
    assert git(b2.worktree, "rev-parse", "--abbrev-ref", "HEAD") == "b2"
    rebase_dir = git(b2.worktree, "rev-parse", "--git-path", "rebase-merge")
    assert not os.path.exists(os.path.join(b2.worktree, rebase_dir))


def test_a_generated_file_marked_merge_ours_never_ejects(repo):
    b1 = repo.branch("b1", "gen.txt", "generated by b1\n")
    b2 = repo.branch("b2", "gen.txt", "generated by b2\n")

    result = stack.stack([b1, b2], base="origin/main")

    assert result.ejected == []
    assert git(repo.main, "config", "--local", "merge.ours.driver") == "true"
    assert (repo.root / "wt_b2" / "gen.txt").read_text() == "generated by b1\n"


def test_a_branch_checked_out_nowhere_it_can_rebase_is_ejected_as_a_failed_rebase(repo):
    b1 = repo.branch("b1", "a.txt", "a\n")
    missing = stack.Branch("ghost", str(repo.root / "wt_ghost"))

    result = stack.stack([missing, b1], base="origin/main")

    assert [(e.branch, e.reason) for e in result.ejected] == [("ghost", "rebase")]
    assert [s.branch for s in result.stacked] == ["b1"]
    assert git(repo.main, "rev-parse", "b1~1") == sha_of(repo, "origin/main")


def test_rebasing_a_branch_leaves_other_branches_in_its_old_range_unmoved(repo):
    b1 = repo.branch("b1", "a.txt", "a\n")
    git(repo.main, "config", "rebase.updateRefs", "true")
    git(repo.main, "branch", "bystander", "b1")
    before = sha_of(repo, "bystander")
    moved = repo.push_to_main("m.txt", "m\n")
    stack.fetch(b1.worktree)

    result = stack.stack([b1], base="origin/main")

    assert git(repo.main, "rev-parse", "b1~1") == moved
    assert result.ejected == []
    assert sha_of(repo, "bystander") == before


# ---- step 6: main moved, restack ----

def test_restack_onto_a_moved_origin_keeps_one_commit_per_branch(repo):
    branches = [repo.branch("b1", "a.txt", "a\n"), repo.branch("b2", "b.txt", "b\n"),
                repo.branch("b3", "c.txt", "c\n")]
    first = stack.stack(branches, base="origin/main")
    moved = repo.push_to_main("m.txt", "m\n")

    seen = stack.fetch(branches[0].worktree)
    again = stack.stack(branches, base="origin/main")

    assert seen == moved
    assert first.base != again.base
    assert again.base == moved
    assert again.ejected == []
    assert git(repo.main, "rev-list", "--count", "origin/main..b3") == "3"
    assert git(repo.main, "rev-parse", "b1~1") == moved
    assert [files_in(repo, b) for b in ("b1", "b2", "b3")] == [["a.txt"], ["b.txt"], ["c.txt"]]
    assert stack.chain(branches[2].worktree, "origin/main") == [s.sha for s in again.stacked]


def test_main_moved_compares_the_fetched_tip_with_the_one_stacked_on(repo):
    branches = [repo.branch("b1", "a.txt", "a\n")]
    first = stack.stack(branches, base="origin/main")

    unchanged = stack.main_moved(branches[0].worktree, first.base)
    repo.push_to_main("m.txt", "m\n")
    changed = stack.main_moved(branches[0].worktree, first.base)

    assert (unchanged, changed) == (False, True)


# ---- step 5: bisect ----

def budget(k):
    return math.ceil(math.log2(k)) + 1


CASES = [(k, m) for k in range(1, 5) for m in range(1, k + 1)]


@pytest.mark.parametrize("known_top_fails", [True, False])
@pytest.mark.parametrize("k,m", CASES)
def test_first_failing_finds_m_within_the_call_budget(k, m, known_top_fails):
    calls = []

    def test(prefix):
        calls.append(prefix)
        return prefix < m

    found = stack.first_failing(k, test, known_top_fails=known_top_fails)

    assert found == m
    assert len(calls) <= budget(k)


@pytest.mark.parametrize("k", [1, 2, 3, 4])
def test_first_failing_is_none_when_the_top_passes(k):
    assert stack.first_failing(k, lambda prefix: True, known_top_fails=False) is None


def test_first_failing_only_tests_prefixes_inside_the_stack():
    calls = []

    def test(prefix):
        calls.append(prefix)
        return prefix < 3

    stack.first_failing(4, test, known_top_fails=False)

    assert set(calls) <= {1, 2, 3, 4}


def test_first_failing_refuses_an_empty_stack():
    with pytest.raises(ValueError, match="k must be at least 1"):
        stack.first_failing(0, lambda prefix: True)


def test_split_lands_the_prefix_ejects_m_and_requeues_the_rest():
    assert stack.split(["b1", "b2", "b3", "b4"], 2) == (["b1"], "b2", ["b3", "b4"])


# ---- git(): output bytes that are not UTF-8 must not crash the reader ----

def test_git_returns_text_for_a_blob_with_invalid_utf8_bytes(tmp_path):
    git(tmp_path, "init", "-q")
    blob = subprocess.run(["git", "-C", str(tmp_path), "hash-object", "-w", "--stdin"],
                          input=b"caf\xc3\xa9 \x81\x8d\x8f\x90\x9d\n", capture_output=True, check=True)
    sha = blob.stdout.decode().strip()

    code, out, _ = stack.git(tmp_path, "cat-file", "blob", sha)

    assert code == 0
    assert out.startswith("café")


def test_git_treats_a_missing_stdout_as_empty(tmp_path, monkeypatch):
    def no_stdout(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 1, None, "fatal: boom")

    monkeypatch.setattr(stack.subprocess, "run", no_stdout)

    assert stack.git(tmp_path, "status") == (1, "", "fatal: boom")
