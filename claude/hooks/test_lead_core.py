"""Tests for lead-core.py: inject claude/lead-core.md only on a `ticket-wake ` prompt, plus the Lead profile keys."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).with_name("lead-core.py")
ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "claude/lead-core.md"
FRAGMENT = ROOT / "claude/lead-settings.local.json"
CORE_BUDGET = 7000  # plan #798 Part 4, lean profile: the injected file stays at or under 7,000 chars
KEPT_AGENTS = {"builder", "designer", "reviewer", "researcher", "planner", "scrum-master", "test-validator"}


def run(*args, prompt=None):
    stdin = json.dumps({"prompt": prompt}) if prompt is not None else ""
    return subprocess.run([sys.executable, str(HOOK), *args], input=stdin,
                          capture_output=True, text=True, encoding="utf-8", errors="strict", timeout=20)


def test_ticket_wake_prompt_injects_the_core_file():
    result = run(prompt="ticket-wake 843")
    assert result.returncode == 0
    assert result.stdout.strip() == CORE.read_text(encoding="utf-8").strip()


@pytest.mark.parametrize("prompt", ["fix the bug", "ticket-wake", " ticket-wake 843", "/lead ticket-wake 843", ""])
def test_any_other_prompt_prints_nothing(prompt):
    result = run(prompt=prompt)
    assert result.returncode == 0
    assert result.stdout == ""


@pytest.mark.parametrize("stdin", ["", "not json", "[]", '{"prompt": 7}'])
def test_unusable_input_never_fails_the_prompt(stdin):
    result = subprocess.run([sys.executable, str(HOOK)], input=stdin, capture_output=True, text=True,
                            encoding="utf-8", errors="strict", timeout=20)
    assert result.returncode == 0
    assert result.stdout == ""


def test_core_file_fits_its_budget():
    assert 0 < len(CORE.read_text(encoding="utf-8")) <= CORE_BUDGET


def test_check_flag_reports_the_file_for_install():
    result = run("--check")
    assert result.returncode == 0
    assert result.stdout.startswith("present ")


@pytest.mark.parametrize("text, expected", [
    (None, "missing"),
    ("", "empty"),
    ("x" * (CORE_BUDGET + 1), f"over budget {CORE_BUDGET + 1} chars (max {CORE_BUDGET})"),
    ("x" * CORE_BUDGET, f"present {CORE_BUDGET} chars"),
])
def test_check_names_each_file_state(tmp_path, monkeypatch, text, expected):
    spec = importlib.util.spec_from_file_location("lead_core", HOOK)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    core = tmp_path / "lead-core.md"
    if text is not None:
        core.write_text(text, encoding="utf-8")
    monkeypatch.setattr(hook, "CORE", core)
    assert hook.check() == expected


def test_settings_fragment_carries_both_trim_keys():
    fragment = json.loads(FRAGMENT.read_bytes())
    assert fragment["env"]["CLAUDE_CODE_DISABLE_EXPLORE_PLAN_AGENTS"] == "1"
    denied = {entry[len("Agent("):-1] for entry in fragment["permissions"]["deny"] if entry.startswith("Agent(")}
    assert denied
    assert not denied & KEPT_AGENTS
    assert {"general-purpose", "claude", "web-fetch", "statusline-setup"} <= denied
