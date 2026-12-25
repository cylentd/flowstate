"""Without the house rules, ordinary sessions are left alone and Flowstate's own sessions keep their limits.

Run: python -m pytest shared/hooks/test_house_rules.py -q
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

import house_rules
from test_unregistered_sessions import ASTRA, BUILDER, delegate, home, native  # noqa: F401 (home is a fixture)

HOOKS = Path(__file__).resolve().parents[2] / "claude" / "hooks"
FABLE = {"providerInstanceId": "claudeAgent", "model": "claude-fable-5-2"}
NAMELESS = {"subagent_type": "", "description": "Find the parser", "prompt": "Where is it?"}


@pytest.fixture(autouse=True)
def left_out(home):  # noqa: F811
    """A user who installed Flowstate without the house rules, in the strictest routing mode."""
    config = {"install": {"extras": []}, "worker_routing_mode": "budget"}
    (home / ".flowstate" / "config.json").write_text(json.dumps(config), encoding="utf-8")


def refusal(hook, tool, call, **caller):
    """Why the hook refuses this tool call, as Claude Code runs it, or None."""
    payload = dict(caller, tool_name=tool, tool_input=call)
    done = subprocess.run([sys.executable, str(HOOKS / hook)], input=json.dumps(payload), capture_output=True,
                          text=True, encoding="utf-8", check=True)
    return json.loads(done.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if done.stdout else None


@pytest.mark.parametrize("config, on", [
    ('{"install": {"extras": []}}', False),
    ('{"install": {"extras": ["jobs"]}}', False),
    ('{"install": {"extras": ["jobs", "rules"]}}', True),
    ('{"install": {"extras": "none"}}', True),
    ('{"install": {"allJobs": true}}', True),
    ("[]", True),
    ("{broken", True),
    (None, True),
])
def test_only_a_saved_choice_turns_the_house_rules_off(home, config, on):  # noqa: F811
    path = home / ".flowstate" / "config.json"
    path.unlink() if config is None else path.write_text(config, encoding="utf-8")
    assert house_rules.on() is on


@pytest.mark.parametrize("tool, command", [
    ("Bash", "npm ci && npm start"),
    ("Bash", "npm test"),
    ("PowerShell", "python -m http.server 8000"),
])
def test_ordinary_shell_commands_run(tool, command):
    assert refusal("shell-gate.py", tool, {"command": command}) is None


@pytest.mark.parametrize("command, caller, reason", [
    ("python flowstate.py taste-record x", {}, "taste-reviewer"),
    ("npm test && git push", {"agent_id": "a1"}, "Workers commit and report"),
])
def test_flowstate_workers_keep_their_shell_limits(command, caller, reason):
    assert reason in refusal("shell-gate.py", "Bash", {"command": command}, **caller)


def test_a_memory_note_may_hold_a_table():
    note = {"file_path": "~/.claude/projects/app/memory/note.md", "content": "| a | b |\n|---|---|\n"}
    assert refusal("memory-gate.py", "Write", note) is None


@pytest.mark.parametrize("thread", ["", "mine"])
@pytest.mark.parametrize("call", [BUILDER, NAMELESS, dict(BUILDER, model="fable")])
def test_a_session_outside_flowstate_starts_any_agent(home, thread, call):  # noqa: F811
    assert native(home, thread, {"tool_input": call}) is None


@pytest.mark.parametrize("thread", ["", "mine"])
def test_a_machine_that_never_ran_flowstate_starts_any_agent(home, thread):  # noqa: F811
    (home / "ledger.json").unlink()
    assert native(home, thread, {"tool_input": NAMELESS}) is None


@pytest.mark.parametrize("thread, env", [("lead", {}), ("", {"CLAUDE_CONDUCTOR": "app"})])
def test_a_lead_keeps_the_routing_policy(home, thread, env):  # noqa: F811
    assert "native Claude is reserved" in native(home, thread, **env)


@pytest.mark.parametrize("target", [ASTRA, FABLE, {}])
def test_a_session_outside_flowstate_delegates_to_any_model(target):
    assert delegate(target=target) == ("allow", "")


def test_a_registered_thread_still_delegates_under_the_policy():
    assert delegate("lead")[0] == "deny"
