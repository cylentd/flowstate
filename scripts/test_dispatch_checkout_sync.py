"""Pre-dispatch checkout refresh through the sync CLI and a local bare Git remote."""
import os
import subprocess
from unittest.mock import Mock

import pytest

from test_live_checkout_sync import advance_origin, commit, git, pair, sync  # noqa: F401
from testsched.gitproc import using_process_runner


def prepare(live, capsys):
    code = sync.main(["--repo", str(live), "--before-dispatch"])
    out = capsys.readouterr()
    return code, out.out + out.err


def test_setup_fast_forwards_the_clean_default(pair, capsys):
    _, live, other = pair
    advance_origin(other)

    code, output = prepare(live, capsys)

    assert code == 0 and "fast-forwarded" in output
    assert git(live, "rev-parse", "HEAD") == git(other, "rev-parse", "HEAD")


def test_setup_discovers_a_default_branch_other_than_main(pair, capsys):
    origin, live, other = pair
    git(other, "branch", "-m", "trunk")
    git(other, "push", "-q", "origin", "trunk")
    git(origin, "symbolic-ref", "HEAD", "refs/heads/trunk")
    git(live, "branch", "-m", "trunk")
    commit(other, "remote")
    git(other, "push", "-q", "origin", "trunk")

    code, output = prepare(live, capsys)

    assert code == 0 and "fast-forwarded" in output
    assert git(live, "rev-parse", "HEAD") == git(other, "rev-parse", "HEAD")


def test_setup_accepts_an_already_current_checkout(pair, capsys):
    _, live, _ = pair

    code, output = prepare(live, capsys)

    assert code == 0 and "already level" in output


def test_setup_fast_forwards_past_an_untracked_nested_checkout(pair, capsys):
    _, live, other = pair
    advance_origin(other)
    nested = live / ".claude" / "wake-home"
    git(live, "init", "-q", str(nested))
    (nested / "note").write_text("keep", encoding="utf-8")

    code, output = prepare(live, capsys)

    assert code == 0 and "fast-forwarded" in output
    assert git(live, "rev-parse", "HEAD") == git(other, "rev-parse", "HEAD")
    assert (nested / "note").read_text(encoding="utf-8") == "keep"


def test_setup_refuses_to_overwrite_a_colliding_untracked_file(pair, capsys):
    _, live, other = pair
    advance_origin(other)
    (live / "remote").write_text("mine", encoding="utf-8")
    before = checkout_state(live)

    code, output = prepare(live, capsys)

    assert code == 1 and "untracked working tree files would be overwritten" in output
    assert checkout_state(live) == before
    assert (live / "remote").read_text(encoding="utf-8") == "mine"


def checkout_state(live):
    return (git(live, "rev-parse", "HEAD"), git(live, "branch", "--show-current"),
            git(live, "status", "--porcelain", "--untracked-files=all"), (live / "base").read_bytes())


@pytest.mark.parametrize(("state", "reason"), [
    ("dirty", "local changes"), ("staged", "local changes"), ("in progress", "in-progress Git operation"),
    ("feature", "expected local default branch main"), ("detached", "expected local default branch main"),
    ("ahead", "ahead"), ("diverged", "diverged"), ("unreachable origin", "ls-remote"),
])
def test_setup_refuses_and_preserves_an_unsuitable_checkout(pair, unsuitable_checkout, capsys, state, reason):
    _, _, other = pair
    if state not in {"ahead", "unreachable origin"}:
        advance_origin(other)
    live = unsuitable_checkout
    before = checkout_state(live)

    code, output = prepare(live, capsys)

    assert code == 1 and reason in output
    assert checkout_state(live) == before


UNSUITABLE = {
    "dirty": lambda _, live: (live / "base").write_text("edited", encoding="utf-8"),
    "staged": lambda _, live: git(live, "update-index", "--chmod=+x", "base"),  # index only
    "in progress": lambda _, live: (live / ".git" / "CHERRY_PICK_HEAD").write_text(
        git(live, "rev-parse", "HEAD"), encoding="utf-8"),
    "feature": lambda _, live: git(live, "switch", "-c", "side"),
    "detached": lambda _, live: git(live, "switch", "--detach"),
    "ahead": lambda _, live: commit(live, "local"),
    "diverged": lambda _, live: commit(live, "local"),
    "unreachable origin": lambda origin, live: git(live, "remote", "set-url", "origin", str(origin) + "-gone"),
}


@pytest.fixture
def unsuitable_checkout(pair, state):
    origin, live, _ = pair
    UNSUITABLE[state](origin, live)
    return live


def test_setup_preserves_checkout_if_fetch_fails_after_discovery(pair, capsys):
    origin, live, other = pair
    advance_origin(other)
    before = checkout_state(live)

    def disconnect_before_fetch(argv, **kwargs):
        if argv[3] == "fetch":
            git(live, "remote", "set-url", "origin", str(origin) + "-gone")
        return subprocess.run(argv, **kwargs)

    with using_process_runner(disconnect_before_fetch):
        code, output = prepare(live, capsys)

    assert code == 1 and "git fetch" in output
    assert checkout_state(live) == before


@pytest.mark.parametrize("command", ["ls-remote", "fetch"])
def test_ac4_remote_commands_time_out(pair, capsys, command):
    _, live, _ = pair

    def hang(argv, **kwargs):
        if argv[3] == command:
            assert kwargs.get("timeout", 0) > 0
            assert kwargs.get("stdout") and kwargs.get("stderr")
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        return subprocess.run(argv, **kwargs)

    with using_process_runner(hang):
        code, output = prepare(live, capsys)
    assert code == 1 and f"git {command}" in output and "timed out" in output


@pytest.mark.parametrize("command", ["ls-remote", "fetch"])
def test_ac4_remote_commands_disable_prompts(pair, capsys, command, monkeypatch):
    _, live, _ = pair
    monkeypatch.setenv("GIT_SSH_COMMAND", "configured-ssh")
    runner = Mock(side_effect=subprocess.run)
    with using_process_runner(runner):
        assert prepare(live, capsys)[0] == 0
    kwargs = next(call.kwargs for call in runner.call_args_list if call.args[0][3] == command)
    env = kwargs["env"]
    assert (env["GIT_TERMINAL_PROMPT"], env["SSH_ASKPASS_REQUIRE"]) == ("0", "never")
    assert env["GIT_SSH_COMMAND"] == "configured-ssh"
    assert kwargs["stdin"] == subprocess.DEVNULL
    assert kwargs["start_new_session"] is (os.name != "nt")
    assert kwargs["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)


def test_ac4_ssh_stderr_warning_allows_clean_checkout(pair, capsys):
    _, live, other = pair
    advance_origin(other)

    def warn(argv, **kwargs):
        result = subprocess.run(argv, **kwargs)
        if argv[3] == "ls-remote":
            kwargs["stderr"].write("Warning: Permanently added the host to the list of known hosts.\n")
        return result

    with using_process_runner(warn):
        code, output = prepare(live, capsys)
    assert code == 0 and "fast-forwarded" in output
    assert git(live, "rev-parse", "HEAD") == git(other, "rev-parse", "HEAD")
