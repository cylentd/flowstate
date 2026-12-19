"""Tests for browser_gate: the PreToolUse gate on commands that open a new agent-browser session.

Run: python -m pytest shared/hooks/test_browser_gate.py
Every test uses a temp LOADGATE_HOME and a fake status reader; nothing touches ~/.loadgate.
The gate holds no claim: it only reads `lg.py status --fits browser --ram 1.5`.
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import browser_gate as bg  # noqa: E402

ADAPTER = os.path.join(HERE, "..", "..", "claude", "hooks", "browser-gate.py")
CODE = os.path.join(HERE, "..", "..", "testsched")
INSTALL = datetime(2026, 10, 7, 12, 0, 0)
AFTER_WARN = INSTALL + timedelta(days=8)
IN_WARN = INSTALL + timedelta(days=3)
OPEN_FRESH = "agent-browser --session fresh open https://x.test"

FULL_STATUS = {"unmanaged": {"browsers": [{"session": "a", "pids": [1], "ram_gb": 1.5},
                                          {"session": "b", "pids": [2], "ram_gb": 2.0}]},
               "fits": {"ok": False, "waiting_on": ["ram"]}}
ROOMY_STATUS = {"unmanaged": {"browsers": [{"session": "a", "pids": [1], "ram_gb": 1.5}]},
                "fits": {"ok": True, "waiting_on": []}}


class Fakes:
    """status_fn returns (rc, status): rc is what `lg.py status --fits browser --ram 1.5` exits with."""

    def __init__(self, status, rc):
        self.status, self.rc = status, rc

    def status_fn(self):
        return self.rc, self.status


@pytest.fixture
def home(tmp_path):
    (tmp_path / "browser_gate_installed").write_text(INSTALL.isoformat())
    return tmp_path


def decide(cmd, fakes, home, now, env=None):
    return bg.decide(cmd, status_fn=fakes.status_fn, home=str(home), now=now, env=env or {})


def test_new_session_when_full_denies_after_warn(home):
    d = decide(OPEN_FRESH, Fakes(FULL_STATUS, 75), home, AFTER_WARN)
    assert d == "waiting on ram: 2 browsers hold 3.5 GB"


def test_new_session_when_full_allows_and_logs_within_warn(home):
    assert decide(OPEN_FRESH, Fakes(FULL_STATUS, 75), home, IN_WARN) is None
    row = json.loads((home / "browser_gate.log").read_text().splitlines()[-1])
    assert row["session"] == "fresh" and row["would_deny"] == "waiting on ram: 2 browsers hold 3.5 GB"


def test_room_for_a_browser_passes_and_logs_nothing(home):
    assert decide("agent-browser open https://x.test", Fakes(ROOMY_STATUS, 0), home, AFTER_WARN) is None
    assert not (home / "browser_gate.log").exists()


def test_gate_reads_status_only_and_never_claims(monkeypatch, home):
    calls = []

    def fake_lg(args, env=None):
        calls.append(list(args))
        return subprocess.CompletedProcess(args, 75, stdout=json.dumps(FULL_STATUS), stderr="")

    monkeypatch.setattr(bg, "_lg", fake_lg)
    d = bg.decide(OPEN_FRESH, home=str(home), now=AFTER_WARN, env={})
    assert d == "waiting on ram: 2 browsers hold 3.5 GB"
    assert calls == [["status", "--json", "--fits", "browser", "--ram", "1.5"]]


@pytest.mark.parametrize("cmd", [
    "agent-browser --session a open https://x.test",    # session a is already open
    "agent-browser --session=a goto https://x.test",
    "agent-browser --session a snapshot",
    "agent-browser click @e1",
    "agent-browser close",
    "agent-browser --session fresh close",
    "git status",
    "python -m pytest",
    "echo agent-browser open x",
    "",
])
def test_reuse_close_and_other_commands_pass_untouched(cmd, home):
    assert decide(cmd, Fakes(FULL_STATUS, 75), home, AFTER_WARN) is None


@pytest.mark.parametrize("value", ["off", "0", "false", "no"])
@pytest.mark.parametrize("name", ["LOADGATE", "TESTSCHED", "TW_SLOTS"])
def test_off_switch_passes_everything(name, value, home):
    env = {name: value, "LOADGATE_CODE": CODE}
    assert decide(OPEN_FRESH, Fakes(FULL_STATUS, 75), home, AFTER_WARN, env=env) is None


def test_off_switch_without_loadgate_code_honours_only_off(home):
    f = Fakes(FULL_STATUS, 75)
    nowhere = {"LOADGATE_CODE": str(home / "missing")}
    assert decide(OPEN_FRESH, f, home, AFTER_WARN, env={**nowhere, "LOADGATE": "off"}) is None
    assert decide(OPEN_FRESH, f, home, AFTER_WARN, env={**nowhere, "LOADGATE": "0"}) is not None


def test_fails_open_when_loadgate_errors(home):
    assert decide(OPEN_FRESH, Fakes(FULL_STATUS, 2), home, AFTER_WARN) is None
    assert decide(OPEN_FRESH, Fakes(None, 0), home, AFTER_WARN) is None


def test_warn_clock_starts_on_first_use(tmp_path):
    f = Fakes(FULL_STATUS, 75)
    assert decide("agent-browser --session fresh open u", f, tmp_path, INSTALL) is None
    assert (tmp_path / "browser_gate_installed").read_text().strip() == INSTALL.isoformat()
    assert decide("agent-browser --session fresh open u", f, tmp_path, AFTER_WARN) is not None


def test_adapter_passes_when_off(home):
    env = dict(os.environ, LOADGATE_HOME=str(home), LOADGATE="off")
    payload = json.dumps({"tool_input": {"command": "agent-browser --session z open u"}})
    out = subprocess.run([sys.executable, ADAPTER], input=payload, capture_output=True, text=True, encoding="utf-8", env=env)
    assert out.returncode == 0 and out.stdout == ""


def test_adapter_emits_deny_json(home, tmp_path):
    fake = tmp_path / "fake_lg.py"
    fake.write_text("import sys\n"
                    "if sys.argv[1] == 'status':\n"
                    f"    print({json.dumps(json.dumps(FULL_STATUS))})\n"
                    "    sys.exit(75)\n"
                    "sys.exit(2)\n")
    (home / "browser_gate_installed").write_text((datetime.now() - timedelta(days=30)).isoformat())
    env = dict(os.environ, LOADGATE_HOME=str(home), BROWSER_GATE_LG=str(fake))
    env.pop("LOADGATE", None)
    payload = json.dumps({"tool_input": {"command": "agent-browser --session z open u"}})
    out = subprocess.run([sys.executable, ADAPTER], input=payload, capture_output=True, text=True, encoding="utf-8", env=env)
    hook = json.loads(out.stdout)["hookSpecificOutput"]
    assert hook["permissionDecision"] == "deny"
    assert hook["permissionDecisionReason"] == "waiting on ram: 2 browsers hold 3.5 GB"
