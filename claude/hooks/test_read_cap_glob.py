"""A Lead asks the ledger CLI, never Globs the ledger store: the listing and the reads it
invites are re-read every turn."""
import json
import re
from pathlib import Path

import pytest
from test_conductor_read_cap import CONDUCTOR, denied, run_hook

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = [ROOT / "claude" / "settings.json",
            ROOT / "shared" / "skills" / "flowstate" / "hooks" / "settings.snippet.json"]
GLOB = {"tool_name": "Glob"}
HOOK_COMMAND = re.compile(r"conductor[-_]read[-_]cap")  # adapter name, snippet script name


def glob(tmp_path, tool_input, env=CONDUCTOR, **payload):
    return run_hook(tmp_path, tool_input, env, {**GLOB, **payload})


def store(tmp_path):
    return tmp_path / "conductor"  # where run_hook points the ledger store


@pytest.mark.parametrize("inside", ["", "reports", "reports/job-1"])
def test_lead_glob_with_a_path_in_the_store_is_denied(tmp_path, inside):
    assert denied(glob(tmp_path, {"pattern": "**/*.json", "path": str(store(tmp_path) / inside)}))


def test_lead_glob_with_an_absolute_pattern_into_the_store_is_denied(tmp_path):
    assert denied(glob(tmp_path, {"pattern": str(store(tmp_path) / "**" / "*.json")}))


def test_lead_glob_with_a_relative_pattern_into_the_store_is_denied(tmp_path):
    assert denied(glob(tmp_path, {"pattern": "conductor/**", "path": str(tmp_path)}))


def test_lead_glob_from_a_working_folder_inside_the_store_is_denied(tmp_path):
    assert denied(glob(tmp_path, {"pattern": "*.json"}, cwd=str(store(tmp_path))))


def test_lead_glob_with_a_home_relative_pattern_into_the_store_is_denied(tmp_path):
    home = {**CONDUCTOR, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    assert denied(glob(tmp_path, {"pattern": "~/conductor/*.json"}, home))


def test_glob_denial_names_the_ledger_commands_for_the_leads_key(tmp_path):
    r = glob(tmp_path, {"pattern": "*", "path": str(store(tmp_path))})
    reason = json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
    assert "flowstate.py list --repo demo-app --running" in reason
    assert "flowstate.py brief --repo demo-app" in reason


def test_glob_with_no_pattern_passes_as_a_bad_call(tmp_path):
    assert not denied(glob(tmp_path, {"path": str(store(tmp_path))}))


def test_lead_glob_outside_the_store_passes(tmp_path):
    assert not denied(glob(tmp_path, {"pattern": "**/*.py", "path": str(tmp_path / "repo")}))


def test_subagent_glob_into_the_store_passes(tmp_path):
    r = glob(tmp_path, {"pattern": "*", "path": str(store(tmp_path))}, agent_id="a1")
    assert not denied(r)


def test_worker_glob_into_the_store_passes(tmp_path):
    assert not denied(glob(tmp_path, {"pattern": "*", "path": str(store(tmp_path))}, env=None))


@pytest.mark.parametrize("settings", SETTINGS, ids=lambda p: p.name)
def test_read_cap_hook_is_registered_for_glob(settings):
    groups = json.loads(settings.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    matchers = [g["matcher"] for g in groups
                if any(HOOK_COMMAND.search(h["command"]) for h in g["hooks"])]
    assert "Glob" in "|".join(matchers).split("|")
