"""An adapter whose flowstate hook module crashes at import (not just fails to import) warns once and
exits 0, so a broken install can never fail a prompt."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent
ADAPTERS = {"clear-guard.py": "clear_guard", "conductor-context.py": "conductor_context",
            "conductor-read-cap.py": "conductor_read_cap", "fresh-start-guard.py": "fresh_start_guard"}


@pytest.fixture(params=ADAPTERS)
def crashing_install(request, tmp_path):
    """The adapter copied beside a flowstate package whose hook module raises at import."""
    name = request.param
    hooks = tmp_path / "claude" / "hooks"
    hooks.mkdir(parents=True)
    shutil.copy(HOOKS / name, hooks / name)
    package = tmp_path / "shared" / "skills" / "flowstate" / "hooks"
    package.mkdir(parents=True)
    (package.parent / "__init__.py").write_text("", encoding="utf-8")
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / f"{ADAPTERS[name]}.py").write_text("raise RuntimeError('broken at import')\n", encoding="utf-8")
    return hooks / name


def test_hook_module_that_raises_at_import_warns_on_stderr_and_exits_zero(crashing_install):
    result = subprocess.run([sys.executable, str(crashing_install)], input="{}", capture_output=True,
                            text=True, encoding="utf-8")

    assert result.returncode == 0
    assert "flowstate" in result.stderr.lower()
    assert result.stderr.count("\n") == 1
    assert result.stdout == ""
