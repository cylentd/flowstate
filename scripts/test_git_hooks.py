"""Git ignores a hook without the executable bit on macOS and Linux and prints only a hint, so main loses its guard."""
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXECUTABLE = "100755"


@pytest.mark.parametrize("hook", ["pre-commit", "pre-push"])
def test_hook_is_committed_executable(hook):
    # The mode in the index, because a Windows checkout has no executable bit to read.
    entry = subprocess.check_output(["git", "ls-files", "-s", "--", f"git-hooks/{hook}"], cwd=ROOT, text=True)
    assert entry.split()[0] == EXECUTABLE
