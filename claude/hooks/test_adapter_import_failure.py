import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent
ADAPTERS = ["clear-guard.py", "conductor-context.py", "conductor-read-cap.py", "fresh-start-guard.py"]


@pytest.mark.parametrize("name", ADAPTERS)
def test_missing_flowstate_install_warns_on_stderr_and_exits_zero(tmp_path, name):
    hooks = tmp_path / "claude" / "hooks"
    hooks.mkdir(parents=True)
    shutil.copy(HOOKS / name, hooks / name)  # no shared/skills/flowstate beside it: a partial install

    result = subprocess.run([sys.executable, str(hooks / name)], input="{}", capture_output=True,
                            text=True, encoding="utf-8")

    assert result.returncode == 0
    assert "flowstate" in result.stderr.lower()
    assert result.stderr.count("\n") == 1
    assert result.stdout == ""
