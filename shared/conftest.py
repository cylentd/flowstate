"""Let hook tests and CLI tests share one pytest process, whichever is collected first.

Hooks import from `flowstate.*`, where `flowstate` is the skill folder; CLI tests `import flowstate`,
meaning scripts/flowstate.py. Load what the hooks need up front, then free the name before each test
module and test. A module already loaded under its full name stays importable.
"""
import importlib
import sys
from pathlib import Path

import pytest

_SKILLS = str(Path(__file__).resolve().parent / "skills")

sys.path.insert(0, _SKILLS)
importlib.import_module("flowstate.scripts.flowstate_core")
importlib.import_module("flowstate.hooks.warn_log")  # Imported lazily, while a hook decides.
sys.path.remove(_SKILLS)
# A namespace path is recomputed from its parent's, which the CLI module lacks: fix it as a list.
_scripts = sys.modules["flowstate.scripts"]
_scripts.__path__ = list(_scripts.__path__)


def _free_folder_package():
    """A relative import inside flowstate_core caches the folder as `flowstate` again; keep the CLI."""
    if getattr(sys.modules.get("flowstate"), "__file__", None) is None:
        sys.modules.pop("flowstate", None)


def pytest_collectstart(collector):
    if isinstance(collector, pytest.Module):
        _free_folder_package()


def pytest_runtest_setup():
    _free_folder_package()
