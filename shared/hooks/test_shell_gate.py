"""Tests for consolidated PreToolUse shell-gate dispatcher (compound, suite, shell_rules, allow-git-c)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOK = ROOT / "claude" / "hooks" / "shell-gate.py"
SETTINGS = ROOT / "claude" / "settings.json"


def run_gate(payload, env=None):
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run([sys.executable, str(HOOK)], input=raw, capture_output=True, text=True,
                          encoding="utf-8", env=env)


def shell_payload(command: str, tool: str = "Bash") -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": command}}


@pytest.mark.parametrize("tool,command,needle", [
    ("Bash", "git status && git diff", "compound"),
    ("Bash", "python scripts/run_suites.py", "land.ps1"),
    ("PowerShell", "python -m pytest", "land.ps1"),
    ("Bash", "python -m http.server 8000", "devserver"),
    ("PowerShell", "python flowstate.py taste-record x", "taste-reviewer"),
])
def test_shell_gate_denies_compound_full_suite_devserver_and_unauthorized_taste(tool, command, needle):
    done = run_gate(shell_payload(command, tool))
    assert done.returncode == 0
    out = json.loads(done.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert needle in out["permissionDecisionReason"].lower()


@pytest.mark.parametrize("tool,command", [
    ("Bash", "git -C ~/Projects/demo-app status"),
    ("PowerShell", "git -C C:/repo land"),
])
def test_shell_gate_auto_allows_safe_git_c_commands(tool, command):
    done = run_gate(shell_payload(command, tool))
    assert done.returncode == 0
    out = json.loads(done.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "allow"


@pytest.mark.parametrize("payload", [
    shell_payload("echo hello", "Bash"),
    {"tool_name": "Read", "tool_input": {"file_path": "a.py"}},
    "not json",
])
def test_shell_gate_passes_ordinary_and_non_shell_calls_silently(payload):
    done = run_gate(payload)
    assert (done.returncode, done.stdout) == (0, "")


def test_settings_json_consolidates_four_shell_hooks_into_one_entry():
    pre = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    dumped = json.dumps(pre)
    gate_entries = [e for e in pre if "shell-gate.py" in json.dumps(e)]
    assert len(gate_entries) == 1
    assert gate_entries[0]["matcher"] == "Bash|PowerShell"
    retired = ("block-compound-bash.py", "block-full-suite.py", "shell-rules.py", "allow-git-c.py")
    assert not any(name in dumped for name in retired)

@pytest.fixture
def isolated_gate(tmp_path):
    import shutil

    adapter = tmp_path / "claude" / "hooks" / HOOK.name
    adapter.parent.mkdir(parents=True)
    shutil.copyfile(HOOK, adapter)
    modules = tmp_path / "shared" / "hooks"
    modules.mkdir(parents=True)
    shutil.copyfile(Path(__file__).with_name("shell_gate.py"), modules / "shell_gate.py")
    return adapter, modules


def run_isolated(adapter, payload):
    return subprocess.run([sys.executable, str(adapter)], input=json.dumps(payload),
                          capture_output=True, encoding="utf-8", timeout=10)


@pytest.mark.parametrize("command,decision", [("echo hello", None), ("python flowstate.py taste-record x", "deny")])
def test_adapter_import_crash_preserves_failure_policy(isolated_gate, command, decision):
    adapter, modules = isolated_gate
    (modules / "shell_gate.py").write_text("raise RuntimeError('broken install')\n", encoding="utf-8")
    done = run_isolated(adapter, shell_payload(command, "PowerShell"))
    assert (done.returncode, done.stderr) == (0, "")
    output = json.loads(done.stdout or "{}").get("hookSpecificOutput", {})
    assert output.get("permissionDecision") == decision
    assert bool(done.stdout) == bool(decision)
    assert ("taste-record cannot be checked" in output.get("permissionDecisionReason", "")) == bool(decision)


def test_suite_denial_survives_an_unavailable_auto_allow_check(isolated_gate):
    adapter, modules = isolated_gate
    (modules / "git_c_check.py").write_text("raise RuntimeError('broken install')\n", encoding="utf-8")
    (modules / "suite_check.py").write_text("def reason_for_payload(payload): return 'Use the scoped lane'\n",
                                            encoding="utf-8")
    done = run_isolated(adapter, shell_payload("python -m pytest", "PowerShell"))
    assert (done.returncode, done.stderr) == (0, "")
    assert json.loads(done.stdout)["hookSpecificOutput"] == {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "Use the scoped lane",
    }
