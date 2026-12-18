"""Tests for tool_budget. Run: python -m pytest test_tool_budget.py -q"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from tool_budget import (  # noqa: E402
    BUDGET_CAP, DEFAULT_BUDGET, bump, decide, first_user_text, is_worker, parse_budget,
)

T3_FIRST = "Act as the implementation sub-agent for this task.\nDo the thing."


# (case name, payload, first user text, expected worker?)
WORKER_CASES = [
    ("native subagent (maxTurns caps it)", {"agent_id": "a1"}, T3_FIRST, False),
    ("T3 implementation", {}, T3_FIRST, True),
    ("T3 review", {}, "Act as the review sub-agent for this task.", True),
    ("Owner's session", {}, "Fix the login bug please", False),
    ("conductor", {}, "Act as the conductor for demo-app", False),
    ("no transcript", {}, None, False),
    ("sub-agent only past the first line", {}, "Act as the lead.\nsub-agent notes", True),
]


@pytest.mark.parametrize("name,payload,text,expected", WORKER_CASES, ids=[c[0] for c in WORKER_CASES])
def test_is_worker(name, payload, text, expected):
    assert is_worker(payload, text) is expected


BUDGET_CASES = [
    ("default", T3_FIRST, DEFAULT_BUDGET),
    ("none", None, DEFAULT_BUDGET),
    ("explicit", T3_FIRST + "\nTool budget: 80\n", 80),
    ("over cap", T3_FIRST + "\nTool budget: 900", BUDGET_CAP),
    ("zero ignored", "Tool budget: 0", DEFAULT_BUDGET),
    ("garbage ignored", "Tool budget: lots", DEFAULT_BUDGET),
]


@pytest.mark.parametrize("name,text,expected", BUDGET_CASES, ids=[c[0] for c in BUDGET_CASES])
def test_parse_budget(name, text, expected):
    assert parse_budget(text) == expected


def bash(cmd):
    return "Bash", {"command": cmd}


# (call number, tool, input, expected kind)
DECISION_CASES = [
    (39, "Edit", {}, "allow"),
    (40, "Edit", {}, "warn"),
    (41, "Edit", {}, "allow"),
    (79, "Edit", {}, "allow"),
    (80, "Edit", {}, "deny"),
    (81, "Edit", {}, "deny"),
    (81, "Read", {}, "allow"),
    (81, *bash("git commit -m 'done; really'"), "allow"),
    (81, *bash("git -C C:/x/y add file.py"), "allow"),
    (81, *bash("git status"), "allow"),
    (81, "PowerShell", {"command": "git stash"}, "allow"),
    (81, *bash("git push"), "deny"),
    (81, *bash("git add . && git push"), "deny"),
    (81, *bash("git log | head"), "deny"),
    (81, *bash("npm test"), "deny"),
    (81, *bash('git status "$(npm test)"'), "deny"),   # substitution runs inside double quotes
    (81, *bash("git log `npm test`"), "deny"),
    (81, "Write", {}, "deny"),
    (81, "Agent", {}, "deny"),
]


@pytest.mark.parametrize("n,tool,inp,kind", DECISION_CASES)
def test_decide(n, tool, inp, kind):
    got, text = decide(n, 40, tool, inp)
    assert got == kind
    if kind == "warn":
        assert "Tool budget reached (40 calls)" in text
        assert "40 more calls" in text
    if kind == "deny":
        assert "Tool budget spent (80 calls)" in text


def test_decide_scales_with_budget():
    assert decide(100, 50, "Edit", {})[0] == "deny"
    assert decide(99, 50, "Edit", {})[0] == "allow"


def test_bump_counts_and_prunes(tmp_path):
    for i in (1, 2, 3):
        assert bump(str(tmp_path), "s1", {}, lambda: T3_FIRST + "\nTool budget: 60")[:2] == (i, 60)
    old = tmp_path / "old.json"
    old.write_text("{}")
    os.utime(old, (1, 1))
    bump(str(tmp_path), "s-new", {}, lambda: None)  # pruning runs when a new session is seen
    assert not old.exists()


def test_bump_without_a_session_id_never_counts(tmp_path):
    assert bump(str(tmp_path), "", {}, lambda: T3_FIRST) is None
    assert not list(tmp_path.iterdir())


def test_bump_non_worker_never_counts(tmp_path):
    calls = []

    def reader():
        calls.append(1)
        return "Fix the bug"

    assert bump(str(tmp_path), "s2", {}, reader) is None
    assert bump(str(tmp_path), "s2", {}, reader) is None
    assert len(calls) == 1  # verdict cached, transcript read once


def test_bump_skips_native_subagents(tmp_path):
    assert bump(str(tmp_path), "s3", {"agent_id": "ag"}, lambda: T3_FIRST) is None
    assert not list(tmp_path.iterdir())


def test_bump_corrupt_counter_restarts(tmp_path):
    (tmp_path / "s4.json").write_text("{not json")
    assert bump(str(tmp_path), "s4", {}, lambda: T3_FIRST)[0] == 1


def test_first_user_text(tmp_path):
    lines = [
        {"type": "system", "content": "x"},
        {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": T3_FIRST}]}},
        {"type": "user", "message": {"role": "user", "content": "second"}},
    ]
    p = tmp_path / "t.jsonl"
    p.write_text("\n".join(json.dumps(x) for x in lines))
    assert first_user_text(str(p)) == T3_FIRST
    assert first_user_text(str(tmp_path / "missing.jsonl")) is None
