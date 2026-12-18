"""Every test runs with LOADGATE_HOME in a temp dir, never the real ~/.loadgate.

Two layers. At import, this process's LOADGATE_HOME points at a session temp dir, so anything that runs after
a test's own env is restored still misses the real one: a Claim left unreleased writes its release event from
atexit, after every monkeypatch is undone. Per test, LOADGATE_HOME is the test's own tmp_path (subprocesses
inherit it), and state.home_path() fails the test if it would resolve to the real ~/.loadgate."""
import atexit
import os
import pathlib
import shutil
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from loadgate import state  # noqa: E402

REAL_HOME = (pathlib.Path.home() / ".loadgate").resolve()
_SESSION_HOME = tempfile.mkdtemp(prefix="loadgate-tests-")
os.environ["LOADGATE_HOME"] = _SESSION_HOME
atexit.register(shutil.rmtree, _SESSION_HOME, True)    # registered first, so it runs after every release


def _is_real(path):
    return not path or pathlib.Path(path).resolve() == REAL_HOME


@pytest.fixture(autouse=True)
def _isolated_loadgate_home(tmp_path, monkeypatch):
    monkeypatch.setenv("LOADGATE_HOME", str(tmp_path / "lg"))
    for name in state.OFF_NAMES:
        monkeypatch.delenv(name, raising=False)
    real_home = state.home_path

    def guarded():
        if _is_real(os.environ.get("LOADGATE_HOME")):
            raise AssertionError("a test resolved loadgate home to the real ~/.loadgate")
        return real_home()

    monkeypatch.setattr(state, "home_path", guarded)
