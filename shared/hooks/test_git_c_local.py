"""Tests for the local-only `git -C` verbs: safe ones pass, and the forms of them that run a command do not."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from git_c_check import bash_ok  # noqa: E402


@pytest.mark.parametrize("command", [
    "git -C x show HEAD --stat",
    "git -C x rev-parse --abbrev-ref HEAD",
    "git -C x merge-base --is-ancestor HEAD origin/main",
    "git -C x ls-files scripts",
    "git -C x ls-tree origin/main tests/.frozen.json",
    "git -C x add scripts/land.ps1",
    "git -C x add -A",
    "git -C x fetch",
    "git -C x fetch origin",
    "git -C x fetch origin main",
    "git -C x fetch origin --quiet",
    "git -C x fetch --prune origin",
])
def test_a_local_verb_is_approved(command):
    assert bash_ok(command) is True


@pytest.mark.parametrize("command", [
    'git -C x fetch "ext::sh -c evil"',
    "git -C x fetch --upload-pack=evil origin",
    "git -C x fetch --upload-pack evil origin",
    "git -C x fetch https://example.com/evil.git",
    "git -C x fetch origin --upload-pack=evil",
    "git -C x fetch origin -o evil",
    "git -C x show --output=/tmp/f HEAD",
    "git -C x -c core.pager=evil show",
    "git -C x show HEAD && evil",
])
def test_a_form_that_runs_a_command_or_writes_a_file_gets_no_approval(command):
    assert bash_ok(command) is False


@pytest.mark.parametrize("command", [
    "git -C x push origin main",
    "git -C x reset --hard",
    "git -C x clean -fdx",
    "git -C x commit -m hi",
])
def test_a_verb_that_changes_shared_or_lost_state_stays_a_prompt(command):
    assert bash_ok(command) is False
