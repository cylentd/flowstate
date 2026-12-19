"""Hook entry points honor the ledger CLI's store selection."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PORTABLE = Path(__file__).resolve().parent
ADAPTERS = PORTABLE.parents[3] / "claude" / "hooks"


@pytest.fixture
def hook_env(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home),
               T3CODE_THREAD_ID="store-test", CONDUCTOR_GITHUB_DIR=str(tmp_path / "github"),
               CONDUCTOR_LEDGER_CMD=str(tmp_path / "missing-ledger.py"))
    for key in ("FLOWSTATE_DIR", "AGENT_CONDUCTOR_DIR", "CLAUDE_CONDUCTOR",
                "CLAUDE_CONDUCTOR_PATH"):
        env.pop(key, None)
    return home, env


def write_ledger(root, project):
    root.mkdir(parents=True)
    (root / "ledger.json").write_text(json.dumps({
        "conductors": {"sample": {"session": "sample t3:store-test", "path": str(project)}},
        "items": [],
    }), encoding="utf-8")


def configure(home, store):
    config = home / ".flowstate"
    config.mkdir()
    (config / "config.json").write_text(json.dumps({"store": store}), encoding="utf-8")


def invoke(directory, hook, payload, env, cwd):
    return subprocess.run([sys.executable, str(directory / hook)], input=json.dumps(payload),
                          capture_output=True, text=True, encoding="utf-8", env=env, cwd=cwd, timeout=30)


def test_session_start_uses_configured_store_for_detection_and_path(tmp_path, hook_env):
    home, env = hook_env
    configure(home, "~/selected")
    project = tmp_path / "registered-project"
    write_ledger(home / "selected", project)

    result = invoke(ADAPTERS, "conductor-context.py", {}, env, tmp_path)

    assert result.returncode == 0
    assert "You are the sample conductor" in result.stdout
    assert f"Repo path: {project}" in result.stdout


@pytest.mark.parametrize("directory,hook", [
    (ADAPTERS, "conductor-read-cap.py"), (PORTABLE, "conductor_read_cap.py"),
])
def test_read_cap_prefers_flowstate_override(tmp_path, hook_env, directory, hook):
    _, env = hook_env
    selected = tmp_path / "selected"
    write_ledger(selected, tmp_path)
    env.update(FLOWSTATE_DIR=str(selected), AGENT_CONDUCTOR_DIR=str(tmp_path / "missing"))
    payload = {"tool_input": {"file_path": "example.txt", "limit": 401}}

    result = invoke(directory, hook, payload, env, tmp_path)

    assert result.returncode == 0, result.stderr
    assert '"permissionDecision": "deny"' in result.stdout


def test_clear_guard_uses_repo_store(tmp_path, hook_env):
    home, env = hook_env
    configure(home, "repo")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, capture_output=True)
    write_ledger(tmp_path / ".flowstate", tmp_path)
    payload = {"last_assistant_message": "After /clear, reply `not saved`."}

    result = invoke(ADAPTERS, "clear-guard.py", payload, env, tmp_path)

    assert result.returncode == 0
    assert '"decision": "block"' in result.stdout


@pytest.mark.parametrize("config,expected", [
    ({"scopes": {"sample": {"paths": ["src/current/**"]}}}, "src/current/**"),
    ({"adapters": {}}, "src/legacy/**"),
])
def test_session_start_reads_flowstate_scopes(tmp_path, hook_env, config, expected):
    _, env = hook_env
    selected = tmp_path / "selected"
    write_ledger(selected, tmp_path)
    env["FLOWSTATE_DIR"] = str(selected)
    (tmp_path / "flowstate.json").write_text(json.dumps(config), encoding="utf-8")
    (tmp_path / "conductor-scopes.json").write_text(json.dumps({
        "scopes": {"sample": {"paths": ["src/legacy/**"]}},
    }), encoding="utf-8")

    result = invoke(PORTABLE, "conductor_context.py", {}, env, tmp_path)

    assert result.returncode == 0, result.stderr
    assert f"Scope: {expected}" in result.stdout


def test_session_start_defaults_to_bundled_cli(tmp_path, hook_env):
    _, env = hook_env
    selected = tmp_path / "selected"
    write_ledger(selected, tmp_path)
    env["FLOWSTATE_DIR"] = str(selected)
    del env["CONDUCTOR_LEDGER_CMD"]
    legacy = Path(env["CONDUCTOR_GITHUB_DIR"]) / "agent-config" / "scripts" / "conductor-ledger.py"
    legacy.parent.mkdir(parents=True)
    legacy.write_text("raise SystemExit(1)\n", encoding="utf-8")

    result = invoke(PORTABLE, "conductor_context.py", {}, env, tmp_path)

    assert result.returncode == 0, result.stderr
    ledger = json.loads((selected / "ledger.json").read_text(encoding="utf-8"))
    assert "seen" in ledger["conductors"]["sample"]


def test_portable_clear_guard_names_a_bundled_command(tmp_path, hook_env):
    _, env = hook_env
    selected = tmp_path / "selected"
    write_ledger(selected, tmp_path)
    env["FLOWSTATE_DIR"] = str(selected)
    payload = {"last_assistant_message": "After /clear, reply `not saved`."}

    result = invoke(PORTABLE, "clear_guard.py", payload, env, tmp_path)

    assert result.returncode == 0, result.stderr
    assert f'"{PORTABLE.parent / "scripts" / "flowstate.py"}" add' in json.loads(result.stdout)["reason"]


def test_portable_session_start_finds_vision_in_current_repo(tmp_path, hook_env):
    _, env = hook_env
    repo = tmp_path / "sample"
    repo.mkdir()
    (repo / "VISION.md").write_text("Current repo vision\n", encoding="utf-8")
    env["CLAUDE_CONDUCTOR"] = repo.name
    del env["CONDUCTOR_GITHUB_DIR"]

    result = invoke(PORTABLE, "conductor_context.py", {}, env, repo)

    assert result.returncode == 0, result.stderr
    assert "Current repo vision" in result.stdout
