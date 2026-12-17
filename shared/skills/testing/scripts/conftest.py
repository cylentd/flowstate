"""Keep every test in this folder off the real ~/.agent-land gate log."""
import os
import shutil
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_agent_land_home(tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("agent-land-home")
    monkeypatch.setenv("AGENT_LAND_HOME", str(home))


@pytest.fixture(autouse=True)
def git_for_windows_binary(monkeypatch):
    """Avoid launching the Git for Windows redirector for each real Git command."""
    if os.name != "nt" or (git_path := shutil.which("git")) is None:
        return
    launcher = Path(git_path)
    binary_dir = launcher.parent.parent / "mingw64" / "bin"
    if launcher.parent.name.lower() == "cmd" and (binary_dir / "git.exe").is_file():
        monkeypatch.setenv("PATH", str(binary_dir), prepend=os.pathsep)
