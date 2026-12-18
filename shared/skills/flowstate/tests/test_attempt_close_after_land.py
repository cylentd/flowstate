"""#1528: attempt-close accepts a land attempt whose checkout was removed after its commit reached origin/main."""
import subprocess

import pytest
from _fresh_helpers import run, sandbox_env, write_brief
from test_live_lead_delivery import SCRIPT, make_repo

REMOTE_REF = "refs/remotes/origin/main"


def git(env, folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   env=env, check=True, capture_output=True)


def cli(env, main, *args):
    return run([SCRIPT, *args], env, main)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "main").mkdir()
    return sandbox_env(tmp_path), make_repo(tmp_path / "main")


@pytest.fixture
def stage():
    return "land"


@pytest.fixture
def started(project, tmp_path, stage):
    """An unchecked land attempt whose checkout is a linked worktree holding one new commit."""
    env, main = project
    git(env, main, "worktree", "add", "-q", str(tmp_path / "wt"), "-b", "feature")
    git(env, tmp_path / "wt", "commit", "-q", "--allow-empty", "-m", "work")
    brief = write_brief(tmp_path, "a1")
    done = cli(env, main, "attempt-start", "a1", "--task", "a1", "--stage", stage, "--provider", "claude",
               "--model", "m", "--checkout", str(tmp_path / "wt"), "--scope", "app", "--brief", brief)
    assert done.returncode == 0, done.stderr
    return env, main, tmp_path / "wt"


def finish(started, landed, remove):
    env, main, worktree = started
    git(env, main, "update-ref", REMOTE_REF, "feature" if landed else "HEAD")
    if remove:
        git(env, main, "worktree", "remove", "--force", str(worktree))
    return cli(env, main, "attempt-close", "a1", "accepted")


def test_close_accepts_a_removed_checkout_whose_commit_reached_origin_main(started):
    done = finish(started, landed=True, remove=True)

    assert done.returncode == 0, done.stderr


def test_close_still_refuses_a_removed_checkout_whose_commit_never_landed(started):
    done = finish(started, landed=False, remove=True)

    assert done.returncode == 2
    assert "starting checkout not verified" in done.stderr


@pytest.mark.parametrize("stage", ["build", "design"])
def test_close_still_refuses_a_removed_build_checkout_even_when_its_start_commit_is_on_origin_main(started, stage):
    done = finish(started, landed=True, remove=True)

    assert done.returncode == 2
    assert "starting checkout not verified" in done.stderr


def test_close_still_refuses_an_unchecked_attempt_while_the_checkout_exists(started):
    done = finish(started, landed=True, remove=False)

    assert done.returncode == 2
    assert "starting checkout not verified" in done.stderr
