"""Cleanup after a pinned push (SPEC 12, "Approved pair"): it never overwrites or removes work that is not
the landed commit. Scratch bare origins only, real git and the real git-land script."""
import pathlib
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from testsched import approval, batch, gitproc  # noqa: E402
from test_batch import Scratch, git, git_env, isolated, no_live_land  # noqa: E402,F401


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    repo = Scratch(tmp_path)
    monkeypatch.setenv("FAKE_CTRL", str(repo.ctrl))
    return repo


def pinned(repo, branch):
    return approval.Approved(git(branch[1], "rev-parse", "HEAD"), git(repo.main, "rev-parse", "origin/main"))


def primary_task_branch(repo):
    git(repo.main, "switch", "-q", "-c", "b1")
    (repo.main / "a.txt").write_text("a\n")
    git(repo.main, "add", "a.txt")
    git(repo.main, "commit", "-q", "-m", "b1")
    return ("b1", str(repo.main))


def linked_with_main_unchecked(repo):
    branch = repo.branch("b1", {"a.txt": "a\n"})
    git(repo.main, "switch", "-q", "-c", "elsewhere")
    return branch


@pytest.mark.parametrize("make", [primary_task_branch, linked_with_main_unchecked,
                                  lambda repo: repo.branch("b1", {"a.txt": "a\n"})],
                         ids=["primary-on-task", "main-unchecked", "main-checked-out"])
def test_divergent_local_main_is_left_alone_after_a_successful_land(scratch, capsys, make):
    branch = make(scratch)
    pin = pinned(scratch, branch)
    other = git(scratch.main, "commit-tree", "main^{tree}", "-p", "main", "-m", "local only")
    git(scratch.main, "update-ref", "refs/heads/main", other)    # only local main holds it
    result = batch.land(str(scratch.main), [branch], yes=True, approved=pin)
    assert result["landed"] == [{"branch": "b1", "sha": pin.head}]
    assert git(scratch.origin, "rev-parse", "main") == pin.head
    assert git(scratch.main, "rev-parse", "main") == other
    assert "warning" in capsys.readouterr().out


@pytest.mark.parametrize("make", [primary_task_branch, linked_with_main_unchecked],
                         ids=["primary-on-task", "main-unchecked"])
def test_a_behind_local_main_is_fast_forwarded(scratch, make):
    branch = make(scratch)
    pin = pinned(scratch, branch)
    batch.land(str(scratch.main), [branch], yes=True, approved=pin)
    assert git(scratch.main, "rev-parse", "main") == pin.head


def land_then(scratch, branch, meanwhile):
    """Land with `meanwhile()` run right after the push, as another process would."""
    def push(worktree, **checked):
        code = gitproc.git_land(worktree, **checked)
        meanwhile()
        return code

    return batch.land(str(scratch.main), [branch], yes=True, approved=pinned(scratch, branch), git_land=push)


@pytest.mark.parametrize("meanwhile, current", [
    (lambda wt: git(wt, "commit", "-q", "--allow-empty", "-m", "late"), "b1"),
    (lambda wt: git(wt, "switch", "-q", "-c", "other-work"), "other-work"),
    (lambda wt: pathlib.Path(wt, "a.txt").write_text("unsaved\n"), "b1")],
    ids=["new-commit", "switched", "dirty"])
def test_a_task_checkout_changed_during_the_push_is_not_detached_or_deleted(scratch, meanwhile, current):
    branch = scratch.branch("b1", {"a.txt": "a\n"})
    result = land_then(scratch, branch, lambda: meanwhile(branch[1]))
    assert [x["branch"] for x in result["landed"]] == ["b1"]
    assert git(branch[1], "rev-parse", "--abbrev-ref", "HEAD") == current
    assert git(scratch.main, "branch", "--list", "b1") != ""


def test_a_dirty_main_checkout_is_not_fast_forwarded(scratch):
    branch = scratch.branch("b1", {"a.txt": "a\n"})
    before = git(scratch.main, "rev-parse", "main")
    result = land_then(scratch, branch, lambda: (scratch.main / "base.txt").write_text("unsaved\n"))
    assert [x["branch"] for x in result["landed"]] == ["b1"]
    assert git(scratch.main, "rev-parse", "main") == before


def test_an_untracked_file_in_the_task_checkout_stops_its_detach_and_delete(scratch, capsys):
    branch = scratch.branch("b1", {"a.txt": "a\n"})
    result = land_then(scratch, branch, lambda: pathlib.Path(branch[1], "unsaved").write_text("mine\n"))
    assert [x["branch"] for x in result["landed"]] == ["b1"]
    assert git(branch[1], "rev-parse", "--abbrev-ref", "HEAD") == "b1"
    assert git(scratch.main, "branch", "--list", "b1") != ""
    assert "warning" in capsys.readouterr().out


def test_an_untracked_file_in_the_main_checkout_stops_its_fast_forward(scratch, capsys):
    branch = scratch.branch("b1", {"a.txt": "a\n"})
    before = git(scratch.main, "rev-parse", "main")
    result = land_then(scratch, branch, lambda: (scratch.main / "unsaved").write_text("mine\n"))
    assert [x["branch"] for x in result["landed"]] == ["b1"]
    assert git(scratch.main, "rev-parse", "main") == before
    assert "warning" in capsys.readouterr().out


def test_an_unreadable_worktree_list_leaves_local_main_alone(scratch):
    branch = linked_with_main_unchecked(scratch)
    before = git(scratch.main, "rev-parse", "main")

    def run_process(argv, **kwargs):
        if argv[3:5] == ["worktree", "list"]:
            return subprocess.CompletedProcess(argv, 128, "", "cannot read")
        return subprocess.run(argv, **kwargs)

    result = batch.land(str(scratch.main), [branch], yes=True, approved=pinned(scratch, branch),
                        run_process=run_process)
    assert [x["branch"] for x in result["landed"]] == ["b1"]
    assert git(scratch.main, "rev-parse", "main") == before
