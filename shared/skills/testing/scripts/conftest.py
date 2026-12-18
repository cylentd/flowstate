"""Keep every test in this folder off the real ~/.agent-land gate log."""
import os
import shutil
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_agent_land_home(tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("agent-land-home")
    monkeypatch.setenv("AGENT_LAND_HOME", str(home))


WINDOWS_ENV = ("SYSTEMROOT", "COMSPEC", "PATHEXT")  # Windows Python and Git cannot start without these.


@pytest.fixture(scope="module")
def minimal_environ(tmp_path_factory):
    """Replace the process environment with a built one for a whole module, so no subprocess, assertion or
    traceback ever holds the real environment. Yields the built mapping. Never print the real one."""
    git = shutil.which("git")
    built = {"PATH": os.pathsep.join(filter(None, [git and str(Path(git).parent), os.defpath])),
             "HOME": str(tmp_path_factory.mktemp("home"))}
    built.update({name: os.environ[name] for name in ("TMPDIR", *WINDOWS_ENV) if name in os.environ})
    with pytest.MonkeyPatch.context() as patch:
        for name in list(os.environ):
            patch.delenv(name)
        for name, value in built.items():
            patch.setenv(name, value)
        yield dict(built)


@pytest.fixture(autouse=True)
def git_for_windows_binary(monkeypatch):
    """Avoid launching the Git for Windows redirector for each real Git command."""
    if os.name != "nt" or (git_path := shutil.which("git")) is None:
        return
    launcher = Path(git_path)
    binary_dir = launcher.parent.parent / "mingw64" / "bin"
    if launcher.parent.name.lower() == "cmd" and (binary_dir / "git.exe").is_file():
        monkeypatch.setenv("PATH", str(binary_dir), prepend=os.pathsep)
