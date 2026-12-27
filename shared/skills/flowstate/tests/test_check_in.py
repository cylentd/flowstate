"""attempt-start prints the check-in command, and a refused check-in names what differs or what to add."""
import json
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env, write_brief
from test_live_lead_delivery import make_repo

sys.path.insert(0, str(FLOWSTATE / "scripts"))

from flowstate_core import check_in  # noqa: E402
from flowstate_core.git_metadata import canonical  # noqa: E402

SCRIPT = FLOWSTATE / "scripts" / "flowstate.py"
ATTEMPT = "a1"
PLAIN_SCRIPT = "C:/plain/flowstate.py"
# Runs the real CLI as if installed at PLAIN_SCRIPT, so no test depends on where this checkout lives.
PLAIN_INSTALL = f"""
import sys
from pathlib import Path
sys.path.insert(0, {str(SCRIPT.parent)!r})
from flowstate_core import check_in
check_in.SCRIPT = Path({PLAIN_SCRIPT!r})
import flowstate
sys.exit(flowstate.main())
"""


@pytest.fixture
def repo(tmp_path):
    folder = tmp_path / "main repo"
    folder.mkdir()
    return make_repo(folder)


@pytest.fixture
def call(tmp_path, repo):
    return lambda *args, cwd=repo: run([SCRIPT, *args], sandbox_env(tmp_path), cwd)


@pytest.fixture
def start(repo, tmp_path):
    def compact_start(*flags, scope="app"):
        done = run(["-c", PLAIN_INSTALL, "attempt-start", ATTEMPT, "--task", ATTEMPT, "--stage", "build",
                    "--provider", "claude", "--model", "m", "--checkout", ".", "--scope", scope,
                    "--brief", write_brief(tmp_path, ATTEMPT), "--compact", *flags], sandbox_env(tmp_path), repo)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)
    return compact_start


@pytest.fixture
def worktree(tmp_path, repo):
    folder = tmp_path / "worker $HOME tree"
    subprocess.run(["git", "worktree", "add", "-q", "--detach", str(folder)], cwd=repo, env=sandbox_env(tmp_path),
                   check=True)
    return folder


@pytest.fixture
def plain_install(monkeypatch):
    monkeypatch.setattr(check_in, "SCRIPT", Path(PLAIN_SCRIPT))


def test_printed_command_checks_in_a_shared_checkout(start, call):
    python, script, *arguments = shlex.split(start()["worker_check"])

    done = call(*arguments)

    assert (python, script, done.returncode) == ("python", PLAIN_SCRIPT, 0), done.stderr


def test_printed_command_checks_in_an_isolated_worker_once_its_path_is_filled_in(start, call, worktree):
    printed = start("--isolated")["worker_check"].replace("WORKTREE_PATH", worktree.as_posix())
    python, script, *arguments = shlex.split(printed)

    done = call(*arguments, cwd=worktree)

    assert (python, script, done.returncode) == ("python", PLAIN_SCRIPT, 0), done.stderr


@pytest.mark.parametrize("wrong", ["relative", "cwd", "main"])
def test_isolated_worker_proves_current_worktree(start, repo, worktree, tmp_path, wrong):
    if wrong == "main":
        subprocess.run(["git", "switch", "--ignore-other-worktrees", "-C", "main"], cwd=worktree,
                       env=sandbox_env(tmp_path), check=True)
    start("--isolated")
    env = dict(sandbox_env(tmp_path), T3CODE_THREAD_ID="thread:delegated-task:worker")
    done = run([SCRIPT, "attempt-check", ATTEMPT, "--checkout", worktree, "--assigned-checkout",
                "." if wrong == "relative" else worktree, "--scope", "app"], env,
               repo if wrong == "cwd" else worktree)
    assert done.returncode == 2 and "checkout" in done.stderr
    assert "Traceback" not in done.stderr


def test_isolated_check_refuses_linked_main_outside_t3(start, call, worktree, tmp_path):
    subprocess.run(["git", "switch", "--ignore-other-worktrees", "-C", "main"], cwd=worktree,
                   env=sandbox_env(tmp_path), check=True)
    start("--isolated")
    done = call("attempt-check", ATTEMPT, "--checkout", ".", "--assigned-checkout", worktree,
                "--scope", "app", cwd=worktree)
    assert done.returncode == 2 and "main" in done.stderr


def test_remote_start_prints_no_local_check_in_command(start):
    assert "worker_check" not in start("--remote-environment", "env-1")


@pytest.mark.parametrize("value", ["flowstate", "138-u1.b_2", "team/app"])
def test_plain_scope_and_attempt_are_printed_as_they_are(plain_install, value):
    printed = check_in.command(value, {"expected": {"scope": value}, "isolated": False})

    assert printed == f"python {PLAIN_SCRIPT} attempt-check {value} --checkout . --scope {value}"


@pytest.mark.parametrize("value", ["", "two words", "$HOME", "it's", "a;b", "a\\b", "-app", "/app", "app\n", "caf\u00e9"])
@pytest.mark.parametrize("attempt, scope", [("a1", None), (None, "app")], ids=["scope", "attempt"])
def test_no_command_is_printed_for_a_value_a_shell_could_change(plain_install, attempt, scope, value):
    row = {"expected": {"scope": value if scope is None else scope}, "isolated": False}

    assert check_in.command(value if attempt is None else attempt, row) is None


def test_no_command_is_printed_when_the_script_path_has_a_space(monkeypatch):
    monkeypatch.setattr(check_in, "SCRIPT", Path("C:/two words/flowstate.py"))

    assert check_in.command("a1", {"expected": {"scope": "app"}, "isolated": False}) is None


def test_compact_start_still_succeeds_without_a_command(start):
    assert "worker_check" not in start(scope="two words")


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


@pytest.mark.parametrize("script, tree, valid", [
    (r"C:\Two Words\FLOWSTATE.PY", r"D:\Other Tree", True),
    (r"C:\Wrong\flowstate.py", r"D:\Other Tree", False),
    (r"C:\Two Words\flowstate.py", r"D:\Wrong", False),
])
def test_windows_shared_command(monkeypatch, script, tree, valid):
    monkeypatch.setattr(check_in, "SCRIPT", Path("c:/two words/flowstate.py"))
    row = dict(expected=dict(scope="app", tree="d:/other tree"), isolated=False)
    line = f'python "{script}" attempt-check a1 --checkout "{tree}" --scope app'
    assert check_in.matches_command(line, "a1", row) is valid


def test_missing_ledger_refuses_item_binding():
    from flowstate_core import attempt_receipts
    with pytest.raises(check_in.Fail, match="item"):
        attempt_receipts.verified_item(None, dict(task="1", expected=dict(scope="app")), 1)


def test_legacy_isolated_check_requires_worker_cwd(repo, worktree, monkeypatch):
    from argparse import Namespace
    from flowstate_core import attempt_receipts
    monkeypatch.chdir(repo)
    monkeypatch.setenv("T3CODE_THREAD_ID", "thread:delegated-task:legacy")
    row = dict(isolated=True, expected=attempt_receipts.snapshot(repo, "app"), observed=None)
    args = Namespace(checkout=worktree, assigned_checkout=worktree, scope="app")
    with pytest.raises(check_in.Fail, match="checkout"):
        attempt_receipts.check_checkout(row, args)


def test_installed_alias_and_checkout_script_are_equivalent(tmp_path, monkeypatch):
    installed = tmp_path / "installed/flowstate.py"
    checkout = tmp_path / "repo/shared/skills/flowstate/scripts/flowstate.py"
    for script in (installed, checkout):
        script.parent.mkdir(parents=True)
        script.touch()
    monkeypatch.setattr(check_in, "SCRIPT", installed)
    expected = dict(tree=str(tmp_path / "repo"), scope="app")
    assert check_in.local_script(str(checkout), expected)
    alias = tmp_path / "alias/flowstate.py"
    alias.parent.mkdir()
    alias.hardlink_to(installed)
    assert check_in.local_script(str(alias), expected)
