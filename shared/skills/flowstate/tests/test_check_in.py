"""A refused check-in names what differs or what to add."""
import json
import subprocess
import sys

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env, write_brief
from test_live_lead_delivery import make_repo

sys.path.insert(0, str(FLOWSTATE / "scripts"))

from flowstate_core.git_metadata import canonical  # noqa: E402

SCRIPT = FLOWSTATE / "scripts" / "flowstate.py"
ATTEMPT = "a1"


@pytest.fixture
def repo(tmp_path):
    folder = tmp_path / "main repo"
    folder.mkdir()
    return make_repo(folder)


@pytest.fixture
def call(tmp_path, repo):
    return lambda *args, cwd=repo: run([SCRIPT, *args], sandbox_env(tmp_path), cwd)


@pytest.fixture
def start(call, tmp_path):
    def compact_start(*flags):
        done = call("attempt-start", ATTEMPT, "--task", ATTEMPT, "--stage", "build", "--provider", "claude",
                    "--model", "m", "--checkout", ".", "--scope", "app", "--brief", write_brief(tmp_path, ATTEMPT),
                    "--compact", *flags)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)
    return compact_start


@pytest.fixture
def worktree(tmp_path, repo):
    folder = tmp_path / "worker $HOME tree"
    subprocess.run(["git", "worktree", "add", "-q", "--detach", str(folder)], cwd=repo, env=sandbox_env(tmp_path),
                   check=True)
    return folder


def test_wrong_scope_refusal_names_both_scopes(start, call):
    start()

    done = call("attempt-check", ATTEMPT, "--checkout", ".", "--scope", "other")

    assert (done.returncode, done.stderr.strip().splitlines()[1:]) == (2, ["scope: assigned app, got other"])


def test_wrong_checkout_and_scope_are_named_in_one_refusal(start, call, repo, worktree):
    start()

    done = call("attempt-check", ATTEMPT, "--checkout", ".", "--scope", "other", cwd=worktree)

    assert (done.returncode, done.stderr.strip().splitlines()[1:]) == (2, [
        f"tree: assigned {canonical(repo)}, got {canonical(worktree)}", "scope: assigned app, got other"])


def test_moved_head_refusal_names_the_revision(start, call, repo, tmp_path):
    assigned = start()["revision"]
    env = sandbox_env(tmp_path)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "next"],
                   cwd=repo, env=env, check=True)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, env=env, check=True, capture_output=True,
                          text=True).stdout.strip()

    done = call("attempt-check", ATTEMPT, "--checkout", ".", "--scope", "app")

    assert (done.returncode, done.stderr.strip().splitlines()[1:]) == (2, [f"revision: assigned {assigned}, got {head}"])


def test_isolated_check_without_a_worktree_path_says_which_flag_to_add(start, call):
    start("--isolated")

    done = call("attempt-check", ATTEMPT, "--checkout", ".", "--scope", "app")

    assert done.returncode == 2
    assert "add --assigned-checkout with the worktree path the host assigned" in done.stderr


def test_isolated_attempt_run_in_its_own_base_says_to_restart_without_isolated(start, call, repo):
    start("--isolated")

    done = call("attempt-check", ATTEMPT, "--checkout", ".", "--assigned-checkout", repo, "--scope", "app")

    assert done.returncode == 2
    assert "restart without --isolated to work in this checkout" in done.stderr
