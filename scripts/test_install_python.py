"""The installer records one path for the Python that runs it, whichever of its names was used."""

from pathlib import Path
import plistlib
import shlex
import sys

import pytest

from install_entrypoints import git_values
from install_settings import command_map
from launchd_jobs import Job, agent

TEMPLATE = {"statusLine": {"command": "@PYTHON@ @CLAUDE_HOME@/statusline.py"}}


def recorded(home):
    """The Python paths written into the Claude settings, the Git alias and the scheduled job."""
    command, = command_map(TEMPLATE, home / ".claude").values()
    alias = git_values(home, home / ".git")["alias.timelog"].partition("&& ")[2]
    job = plistlib.loads(agent(Job("sweep", "scripts/sweep.py", 60), home))
    return {Path(shlex.split(command)[0]), Path(shlex.split(alias)[0]), Path(job["ProgramArguments"][0])}


@pytest.mark.parametrize("name", ["python", "python3", "python3.13"])
def test_every_name_of_one_python_is_recorded_as_python3(tmp_path, monkeypatch, name):
    (tmp_path / "python3.13").touch()
    for link in ("python", "python3"):  # hard links, because Windows restricts symlinks
        (tmp_path / link).hardlink_to(tmp_path / "python3.13")
    monkeypatch.setattr(sys, "executable", str(tmp_path / name))
    assert recorded(tmp_path) == {tmp_path / "python3"}


@pytest.mark.parametrize("beside", [(), ("python3",)], ids=["no-python3", "python3-is-another-version"])
def test_a_python_that_is_not_python3_keeps_its_own_name(tmp_path, monkeypatch, beside):
    for name in ("python3.12", *beside):
        (tmp_path / name).touch()
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python3.12"))
    assert recorded(tmp_path) == {tmp_path / "python3.12"}
