"""The land gate reads `.testing.json` as committed at the base, so a branch cannot loosen its own gate.
Run: python -m pytest shared/skills/testing/scripts/test_land_gate_base_config.py -q"""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_land_gate import commit, gate, git, repo, run_gate  # noqa: E402,F401

STRICT = {"tests": ["spec/**"]}
LOOSE = {"ignore": ["lib/**"]}
NOTICE = "gate config: using base's .testing.json; this branch's applies after it lands"
HIDDEN_SOURCE = {"lib/x.py": "x = 1\n"}
AGENT_CONFIG = Path(__file__).resolve().parents[4] / ".testing.json"
SKILL_FILE = "shared/skills/example/SKILL.md"


def put_on_base(repo, files):
    """Commit `files` to the base branch, then return the feature branch to sit on top of it."""
    git(repo, "checkout", "-q", "base")
    commit(repo, files, "base config")
    git(repo, "checkout", "-q", "feature")
    git(repo, "rebase", "-q", "base")


def test_a_branch_cannot_hide_source_by_loosening_the_config(repo):
    put_on_base(repo, {".testing.json": json.dumps(STRICT)})
    commit(repo, {".testing.json": json.dumps(LOOSE), **HIDDEN_SOURCE})
    r = run_gate(repo)
    assert r.returncode == 1 and "lib/x.py" in r.stdout


def test_a_differing_branch_config_prints_one_notice(repo):
    put_on_base(repo, {".testing.json": json.dumps(STRICT)})
    commit(repo, {".testing.json": json.dumps(LOOSE), **HIDDEN_SOURCE})
    assert run_gate(repo).stdout.count(NOTICE) == 1


def test_an_identical_config_prints_no_notice(repo):
    put_on_base(repo, {".testing.json": json.dumps(STRICT)})
    commit(repo, {"app.py": "print('v2')\n", "spec/a.py": "x = 1\n"})
    r = run_gate(repo)
    assert r.returncode == 0 and "gate config:" not in r.stdout


def test_a_base_without_a_config_falls_back_to_the_branch_config(repo):
    commit(repo, {".testing.json": json.dumps(LOOSE), **HIDDEN_SOURCE})
    r = run_gate(repo)
    assert r.returncode == 0 and "no source changes" in r.stdout
    assert "gate config:" not in r.stdout


def test_a_malformed_config_at_the_base_is_a_config_error(repo):
    put_on_base(repo, {".testing.json": "{not json"})
    commit(repo, {"app.py": "print('v2')\n"})
    r = run_gate(repo)
    assert r.returncode == 2 and ".testing.json" in r.stderr


@pytest.fixture
def agent_config_base(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_LAND_HOME", str(tmp_path / "evidence"))
    put_on_base(repo, {".testing.json": AGENT_CONFIG.read_text(encoding="utf-8")})
    return repo


@pytest.mark.parametrize("path", [SKILL_FILE, "shared/skills/example/reference/topic.md",
                                  "shared/skills/example/tests/reference.md"])
def test_agent_config_requires_a_verdict_for_skill_markdown(agent_config_base, path):
    commit(agent_config_base, {path: "# Changed skill guidance\n"})

    result = run_gate(agent_config_base, only="globs,verdict")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "no review verdict exists for this exact diff" in result.stdout
    assert "[globs] PASS" in result.stdout


@pytest.mark.parametrize("path", ["TODO.md", "claude/docs/guide.md", "shared/instructions.md",
                                  "shared/skills-old/x.md", "project/tests/notes.md"])
def test_agent_config_still_ignores_non_skill_markdown(path):
    assert gate.classify(path, gate.load_config(AGENT_CONFIG.parent)) == "ignore"


@pytest.mark.parametrize("message, expected_exit, test_first, tdd", [
    ("skill edit", 1, "[test-first] FAIL", "red-to-green: 0 of 0 changed test files"),
    ("skill edit\n\nTest-Exempt: wording only", 0, "[test-first] PASS", "exempt: wording only"),
])
def test_agent_config_skill_wording_needs_a_test_first_exemption(agent_config_base, message, expected_exit,
                                                               test_first, tdd):
    commit(agent_config_base, {SKILL_FILE: "# Clarified wording\n"}, message)

    result = run_gate(agent_config_base, only="test-first,tdd")

    assert result.returncode == expected_exit, result.stdout + result.stderr
    assert test_first in result.stdout
    assert f"[tdd] PASS\n  {tdd}" in result.stdout
