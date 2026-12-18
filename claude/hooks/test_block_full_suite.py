"""Tests for the Claude PreToolUse adapter block-full-suite.py."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent / "block-full-suite.py"
SETTINGS = Path(__file__).resolve().parents[1] / "settings.json"


def _run(payload):
    stdin = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run([sys.executable, str(HOOK)], input=stdin, capture_output=True, text=True,
                          encoding="utf-8")


def _bash(command, tool="Bash"):
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": command}}


@pytest.mark.parametrize("tool, command", [
    ("Bash", "python scripts/run_suites.py"),
    ("Bash", "pytest shared/hooks/"),
    ("PowerShell", "npm --prefix C:/x/demo-app test"),
    ("PowerShell", "python -m pytest"),
])
def test_a_full_suite_command_is_denied_with_the_pretooluse_shape(tool, command):
    done = _run(_bash(command, tool))

    assert done.returncode == 0
    output = json.loads(done.stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == "PreToolUse"
    assert output["permissionDecision"] == "deny"
    assert "land.ps1" in output["permissionDecisionReason"]


@pytest.mark.parametrize("payload", [
    _bash("pytest shared/hooks/test_suite_check.py"),
    _bash("git status"),
    {"tool_name": "Read", "tool_input": {"file_path": "x"}},
    {"tool_name": "Bash", "tool_input": {}},
    "not json",
    "",
], ids=["one-file", "unrelated", "no-command", "empty-input", "malformed", "blank"])
def test_anything_else_prints_nothing_and_exits_zero(payload):
    done = _run(payload)

    assert done.returncode == 0
    assert done.stdout == ""


def test_the_settings_snapshot_registers_the_adapter_for_bash_and_powershell():
    pre_tool_use = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    entries = [e for e in pre_tool_use if "block-full-suite.py" in json.dumps(e)]

    assert len(entries) == 1
    assert entries[0]["matcher"] == "Bash|PowerShell"
