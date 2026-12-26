"""The hook tests and the remote tests both claim the name `flowstate`; either may be collected first."""
import subprocess
import sys
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parent.parent
HOOK_TESTS = SHARED / "hooks" / "test_t3_tool_gate.py"
REMOTE_TESTS = SHARED / "skills" / "flowstate" / "tests" / "test_remote_attempt.py"
# A collection-time import, a lazy import inside a running hook, and a use of the CLI module.
SELECTED = ("test_worker_delegate_only_warns_before_cutoff", "test_claude_routine_denial_is_logged",
            "test_a_successful_worker_command_skips_lease_renewal")


@pytest.mark.parametrize("files", [(HOOK_TESTS, REMOTE_TESTS), (REMOTE_TESTS, HOOK_TESTS)],
                         ids=["hooks-first", "remote-first"])
def test_hook_and_remote_tests_pass_in_either_order(files):
    """A fresh pytest process, so this run's imports cannot hide the clash."""
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *map(str, files), "-k",
         " or ".join(SELECTED)],
        capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"{len(SELECTED)} passed" in done.stdout, done.stdout


FLOWSTATE_SKILL = SHARED / "skills" / "flowstate"
# `import flowstate` as the CLI, and `from flowstate.hooks` / `flowstate.scripts` as the skill package.
CLI_TESTS = FLOWSTATE_SKILL / "tests" / "test_idle_check.py"
PACKAGE_TESTS = (FLOWSTATE_SKILL / "hooks" / "test_lead_reply.py", HOOK_TESTS)
BOTH_NAMES = ("test_item_list_is_capped_but_the_total_is_reported", "test_closing_phrase_detection",
              "test_worker_delegate_only_warns_before_cutoff")


@pytest.mark.parametrize("files", [(CLI_TESTS, *PACKAGE_TESTS), (*PACKAGE_TESTS, CLI_TESTS)],
                         ids=["cli-first", "package-first"])
def test_cli_and_package_imports_of_flowstate_share_one_process(files):
    """Both meanings of the name `flowstate` work in one pytest process, in either order."""
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *map(str, files), "-k",
         " or ".join(BOTH_NAMES)],
        capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    assert " passed" in done.stdout and "failed" not in done.stdout, done.stdout
