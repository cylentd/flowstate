"""Tests for approval_log (rules) and claude/hooks/approval-log.py (the UserPromptSubmit adapter)."""
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ADAPTER = os.path.join(os.path.dirname(os.path.dirname(HERE)), "claude", "hooks", "approval-log.py")

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "shared", "skills", "testing", "scripts"))

import approval_log  # noqa: E402
import freeze_approvals  # noqa: E402

TOKEN = "0123456789ab"
OTHER = "fedcba987654"
LOG = "approvals.jsonl"


def logged(home):
    path = home / LOG
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_LAND_HOME", str(tmp_path))
    return tmp_path


def run_adapter(home, stdin):
    env = dict(os.environ, AGENT_LAND_HOME=str(home))
    return subprocess.run([sys.executable, ADAPTER], input=stdin, capture_output=True, text=True, encoding="utf-8", env=env)


def test_a_prompt_with_the_phrase_logs_its_token(home):
    approval_log.log_approvals(f"yes, reapprove {TOKEN} please")
    rows = logged(home)
    assert [r["token"] for r in rows] == [TOKEN]
    assert rows[0]["time"]


def test_every_token_in_one_prompt_is_logged(home):
    approval_log.log_approvals(f"reapprove {TOKEN}\nreapprove {OTHER}")
    assert [r["token"] for r in logged(home)] == [TOKEN, OTHER]


@pytest.mark.parametrize("prompt", ["land it", f"reapprove {TOKEN[:-1]}", "reapprove xyz", f"{TOKEN}", ""])
def test_a_prompt_without_the_phrase_logs_nothing(home, prompt):
    approval_log.log_approvals(prompt)
    assert logged(home) == []


def test_the_log_appends_and_never_rewrites(home):
    approval_log.log_approvals(f"reapprove {TOKEN}")
    approval_log.log_approvals(f"reapprove {OTHER}")
    assert [r["token"] for r in logged(home)] == [TOKEN, OTHER]


def test_the_adapter_logs_a_submitted_prompt_and_prints_nothing(home):
    out = run_adapter(home, json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": f"reapprove {TOKEN}"}))
    assert out.returncode == 0 and out.stdout == ""
    assert [r["token"] for r in logged(home)] == [TOKEN]


@pytest.mark.parametrize("stdin", ["", "not json", "[]", json.dumps({"prompt": None}), json.dumps({})])
def test_the_adapter_exits_zero_on_bad_input(home, stdin):
    out = run_adapter(home, stdin)
    assert out.returncode == 0 and logged(home) == []


def test_the_adapter_exits_zero_when_the_log_cannot_be_written(tmp_path):
    blocked = tmp_path / "file-not-dir"
    blocked.write_text("x", encoding="utf-8")
    out = run_adapter(blocked, json.dumps({"prompt": f"reapprove {TOKEN}"}))
    assert out.returncode == 0


@pytest.mark.parametrize("name", ["HOME_ENV", "DEFAULT_HOME", "APPROVALS_FILE", "TOKEN_LEN"])
def test_the_hook_and_freeze_agree_on_where_and_how_long_a_token_is(name):
    assert getattr(approval_log, name) == getattr(freeze_approvals, name)
