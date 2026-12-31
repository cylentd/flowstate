"""A pinned push needs positive proof that it updated origin/main (SPEC 12, "Approved pair"): `git land
--require-update`. Scratch bare origins only, real git and the real git-land script."""
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from testsched import approval, batch, gitproc  # noqa: E402
from test_batch import Scratch, git, git_env, isolated, no_live_land  # noqa: E402,F401


@pytest.fixture
def pushable(tmp_path, monkeypatch):
    """(repo, branch, pin); the repo's own pre-push hook appends the lines it is given to `seen`."""
    repo = Scratch(tmp_path)
    monkeypatch.setenv("FAKE_CTRL", str(repo.ctrl))
    branch = repo.branch("b1", {"a.txt": "a\n"})
    pin = approval.Approved(git(branch[1], "rev-parse", "HEAD"), git(repo.main, "rev-parse", "origin/main"))
    repo.seen = tmp_path / "seen"
    write_hook(repo, exit_code=0)
    return repo, branch, pin


def write_hook(repo, exit_code):
    hook = repo.seen.parent / "nohooks" / "pre-push"    # git_env's core.hooksPath
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f"#!/bin/sh\ncat >> '{repo.seen.as_posix()}'\nexit {exit_code}\n", newline="\n")
    hook.chmod(0o755)


def main_reaches_the_head_before_advertisement(repo, branch, pin):
    """Another writer moves origin/main to the approved head after the fetch, before receive-pack lists refs."""
    git(branch[1], "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", f"{pin.head}:refs/heads/staging")
    pack = repo.seen.parent / "receive.sh"
    pack.write_text(f"#!/bin/sh\ngit --git-dir='{repo.origin.as_posix()}' update-ref refs/heads/main "
                    f"{pin.head} {pin.base} || exit 1\nexec git-receive-pack \"$1\"\n", newline="\n")
    git(branch[1], "config", "remote.origin.receivepack", f"sh '{pack.as_posix()}'")


def push(branch, pin, **extra):
    return gitproc.git_land(branch[1], checked_head=pin.head, checked_base=pin.base, verified_branch=branch[0],
                            **extra)


def assert_branch_and_checkout_kept(repo, branch, pin):
    assert git(branch[1], "rev-parse", "--abbrev-ref", "HEAD") == "b1"
    assert git(repo.main, "rev-parse", "b1") == pin.head


def test_a_push_that_updates_nothing_is_not_a_pinned_land(pushable):
    repo, branch, pin = pushable
    main_reaches_the_head_before_advertisement(repo, branch, pin)
    result = batch.land(str(repo.main), [branch], yes=True, approved=pin)
    assert (result["landed"], result["requeue"], result["exit"]) == ([], [], 1)
    assert [e["branch"] for e in result["ejected"]] == ["b1"]
    assert git(repo.origin, "rev-parse", "main") == pin.head    # the other writer's move, not ours
    assert not repo.seen.exists()                               # the repo's hook never saw a mismatch
    assert_branch_and_checkout_kept(repo, branch, pin)


def test_the_repo_hook_gets_the_proven_update_unchanged(pushable):
    repo, branch, pin = pushable
    assert push(branch, pin, require_update=True) == 0
    assert repo.seen.read_bytes() == f"{pin.head} {pin.head} refs/heads/main {pin.base}\n".encode()
    assert git(repo.origin, "rev-parse", "main") == pin.head


def test_the_repo_hook_can_still_reject_a_proven_update(pushable):
    repo, branch, pin = pushable
    write_hook(repo, exit_code=1)
    assert push(branch, pin, require_update=True) == 4
    assert git(repo.origin, "rev-parse", "main") == pin.base
    assert_branch_and_checkout_kept(repo, branch, pin)


def test_a_verified_push_without_the_flag_still_accepts_an_up_to_date_remote(pushable):
    repo, branch, pin = pushable
    main_reaches_the_head_before_advertisement(repo, branch, pin)
    assert push(branch, pin) == 0


def test_the_flag_without_a_verified_branch_is_refused_before_any_push(pushable, capsys):
    repo, branch, pin = pushable
    code = gitproc.git_land(branch[1], checked_head=pin.head, checked_base=pin.base, require_update=True)
    assert code == 1
    assert "--require-update requires --verified-branch" in capsys.readouterr().out
    assert git(repo.origin, "rev-parse", "main") == pin.base and not repo.seen.exists()


def test_a_fetch_failure_after_the_push_still_reports_the_land(pushable, capsys):
    repo, branch, pin = pushable

    def push_then_lose_the_remote(worktree, **checked):
        code = gitproc.git_land(worktree, **checked)
        git(repo.main, "remote", "set-url", "origin", str(repo.seen.parent / "gone.git"))
        return code

    result = batch.land(str(repo.main), [branch], yes=True, approved=pin, git_land=push_then_lose_the_remote)
    assert result["landed"] == [{"branch": "b1", "sha": pin.head}]
    assert result["main"] == pin.head
    assert "warning: landed, but the fetch after the push failed" in capsys.readouterr().out
