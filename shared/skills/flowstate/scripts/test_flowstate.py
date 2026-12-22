import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
LEGACY = HERE.parents[3] / "scripts" / "conductor-ledger.py"
PORTABLE = HERE / "flowstate.py"
ADD = ("add", "--repo", "alpha", "--title", "Plan")


@pytest.fixture
def env(tmp_path):
    result = dict(os.environ, HOME=str(tmp_path), USERPROFILE=str(tmp_path), GIT_CONFIG_NOSYSTEM="1")
    for key in ("FLOWSTATE_DIR", "AGENT_CONDUCTOR_DIR", "T3CODE_THREAD_ID", "PYTHONPATH",
                "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR"):
        result.pop(key, None)
    return result


def run_cli(cwd, env, *args, script=LEGACY):
    return subprocess.run([sys.executable, str(script), *args], cwd=cwd, env=env,
                          capture_output=True, text=True, encoding="utf-8")


def output(cwd, env, *args, script=LEGACY):
    result = run_cli(cwd, env, *args, script=script)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def set_store(home, store):
    config = home / ".flowstate" / "config.json"
    config.parent.mkdir(exist_ok=True)
    config.write_text(json.dumps({"store": store}), encoding="utf-8")


@pytest.mark.parametrize("contents, message", [
    ('{"store": "relative/store"}', "must be 'repo', an absolute path on this OS, or a ~/ path"),
    ("[]", "top-level JSON value must be an object"),
    ("{", "invalid JSON"),
])
def test_bad_user_config_explains_error(tmp_path, env, contents, message):
    config = tmp_path / ".flowstate" / "config.json"
    config.parent.mkdir()
    config.write_text(contents, encoding="utf-8")

    result = run_cli(tmp_path, env, "store-path")
    assert result.returncode != 0
    assert result.stdout == ""
    assert str(config) in result.stderr
    assert message in result.stderr


@pytest.fixture
def store_home(tmp_path, env, tier):
    profile = tmp_path / "profile"
    if tier != "default":
        set_store(tmp_path, "~/home-store")
    home_var, other_var = ("USERPROFILE", "HOME") if os.name == "nt" else ("HOME", "USERPROFILE")
    if tier in {"flowstate", "legacy", "native-home", "absolute"}:
        profile.mkdir()
        env[home_var] = str(profile)
        set_store(profile, str(tmp_path / "absolute-store") if tier == "absolute" else "~/profile-store")
    else:
        env[other_var] = str(profile)
        if os.name == "nt":
            del env[home_var]
            env["HOMEDRIVE"] = tmp_path.drive
            env["HOMEPATH"] = str(tmp_path)[len(tmp_path.drive):]


@pytest.fixture
def store_environment(tmp_path, env, tier, store_home):
    if tier in {"flowstate", "legacy"}:
        env["AGENT_CONDUCTOR_DIR"] = str(tmp_path / "legacy-store")
    if tier == "flowstate":
        env["FLOWSTATE_DIR"] = str(tmp_path / "flowstate-store")


@pytest.mark.usefixtures("store_environment")
@pytest.mark.parametrize("tier, relative", [
    ("flowstate", "flowstate-store"), ("legacy", "legacy-store"),
    ("native-home", "profile/profile-store"), ("home-fallback", "home-store"),
    ("absolute", "absolute-store"), ("default", ".agent-conductor"),
])
def test_store_precedence(tmp_path, env, relative):
    expected_store = tmp_path / relative
    assert output(tmp_path, env, "store-path") == str(expected_store)
    assert not expected_store.exists()
    output(tmp_path, env, *ADD)
    assert (expected_store / "ledger.json").is_file()


def git(cwd, env, *args):
    result = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.fixture
def repo_with_worktree(tmp_path, env):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, env, "init", "--quiet")
    git(root, env, "-c", "user.name=Flowstate Test", "-c", "user.email=test@example.invalid",
        "commit", "--quiet", "--no-gpg-sign", "--allow-empty", "-m", "fixture")
    worktree = tmp_path / "linked"
    git(root, env, "worktree", "add", "--quiet", "--detach", str(worktree))
    nested = worktree / "nested"
    nested.mkdir()
    return root, nested


def test_repo_store_is_shared_and_ignored(tmp_path, env, repo_with_worktree):
    root, nested = repo_with_worktree
    set_store(tmp_path, "repo")

    output(nested, env, *ADD)
    store = root / ".flowstate"
    assert (store / "ledger.json").is_file()
    assert (store / ".gitignore").read_text(encoding="utf-8").splitlines() == ["*"]
    assert output(nested, env, "store-path") == output(root, env, "store-path") == str(store)
    git(root, env, "check-ignore", "--quiet", ".flowstate/ledger.json")
    assert "Plan" in output(root, env, "list")
    assert not (nested.parent / ".flowstate").exists()


def test_repo_store_outside_git_explains_error(tmp_path, env):
    set_store(tmp_path, "repo")
    result = run_cli(tmp_path, env, "store-path")
    assert result.returncode != 0
    assert result.stdout == ""
    assert "outside a Git repository" in result.stderr


@pytest.mark.parametrize("closed", ["landed", "dropped"])
def test_add_once_matches_open_repo_goal_and_title(tmp_path, env, closed):
    env["FLOWSTATE_DIR"] = env["AGENT_CONDUCTOR_DIR"] = str(tmp_path)
    output(tmp_path, env, *ADD, "--goal", "g1", "--state", closed)
    output(tmp_path, env, *ADD, "--goal", "g2")
    output(tmp_path, env, "add", "--repo", "beta", "--title", "Plan", "--goal", "g1")
    output(tmp_path, env, "add", "--repo", "alpha", "--title", "Other", "--goal", "g1")
    assert output(tmp_path, env, *ADD, "--goal", "g1", "--once") == "5"
    ledger = tmp_path / "ledger.json"
    before = ledger.read_bytes()
    assert output(tmp_path, env, *ADD, "--goal", "g1", "--owner", "new", "--once") == "5"
    assert ledger.read_bytes() == before
    assert output(tmp_path, env, *ADD, "--goal", "g1") == "6"


def test_add_once_matches_missing_goal(tmp_path, env):
    assert output(tmp_path, env, *ADD) == "1"
    assert output(tmp_path, env, *ADD, "--once") == "1"


def test_answer_via_coordinator_is_persisted(tmp_path, env):
    env.pop("T3CODE_THREAD_ID", None)  # The user's own terminal, not the thread running the tests.
    output(tmp_path, env, *ADD)
    output(tmp_path, env, "ask", "1", "--question", "Proceed?")
    output(tmp_path, env, "answer", "1", "--text", "Yes", "--via", "coordinator")
    ledger = tmp_path / ".agent-conductor" / "ledger.json"
    item = json.loads(ledger.read_bytes())["items"][0]
    assert (item["answer"], item["answered_via"]) == ("Yes", "coordinator")


def test_portable_cli_runs_attempt_commands_without_repo_scripts(tmp_path, env):
    assert PORTABLE.is_file(), "Flowstate needs a skill-local CLI entry point"
    standalone = tmp_path / "standalone"
    shutil.copytree(HERE, standalone, ignore=shutil.ignore_patterns("__pycache__", "test_*.py"))
    script = standalone / PORTABLE.name
    output(tmp_path, env, *ADD, script=script)
    assert json.loads(output(tmp_path, env, "attempt-report", "missing", script=script))["attempts"] == []
    result = run_cli(tmp_path, env, "attempt-fallback", "missing", "--error", "quota", script=script)
    assert result.returncode == 2
    assert json.loads(result.stdout) == {"action": "unknown"}


@pytest.mark.parametrize("key", ["~/Projects/plush-adventure", "~\\plush", "~/Projects/plush", "/home/u/plush", "a/b"])
def test_add_rejects_a_path_as_the_repo_key(tmp_path, env, key):
    result = run_cli(tmp_path, env, "add", "--repo", key, "--title", "Plan", script=PORTABLE)

    assert result.returncode == 2
    assert "repo key" in result.stderr
    assert not (tmp_path / ".agent-conductor" / "ledger.json").exists()


def test_a_ledger_call_from_the_registered_coordinator_renews_its_last_seen(tmp_path, env):
    env = dict(env, T3CODE_THREAD_ID="coord-x")
    output(tmp_path, env, "coordinator", "--session", "t3:coord-x", script=PORTABLE)
    ledger = tmp_path / ".agent-conductor" / "ledger.json"
    data = json.loads(ledger.read_bytes())
    hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    data["coordinators"]["t3:coord-x"]["seen"] = hour_ago.isoformat(timespec="seconds").replace("+00:00", "Z")
    ledger.write_text(json.dumps(data), encoding="utf-8")

    output(tmp_path, env, "list", script=PORTABLE)

    assert json.loads(ledger.read_bytes())["coordinators"]["t3:coord-x"]["seen"] > "2026-12-11"
