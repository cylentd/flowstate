"""Tests here run with the machine budget off: under pytest, `run_suites.main()` would otherwise claim on the real
~/.loadgate ledger and wait on its lock. Subprocesses inherit it."""
import os
import sys

import pytest

from platform_ci.skip_ledger import windows_requirement


def pytest_collection_modifyitems(items):
    if os.name == "nt":
        return
    for item in items:
        reason = windows_requirement(item.nodeid)
        if reason:
            item.add_marker(pytest.mark.skip(reason=reason))


@pytest.fixture(autouse=True)
def _no_machine_budget(monkeypatch):
    monkeypatch.setenv("LOADGATE", "off")


@pytest.fixture(autouse=True)
def _no_flowstate_dir(monkeypatch):
    # FLOWSTATE_DIR outranks AGENT_CONDUCTOR_DIR in flowstate_core/store.py, so a leaked value would
    # send a test's ledger to the real store while the tests set only AGENT_CONDUCTOR_DIR.
    monkeypatch.delenv("FLOWSTATE_DIR", raising=False)


@pytest.fixture(autouse=True)
def _no_live_cache():
    # /__looks/live keeps a 10 s result (#1962); a test must never read the previous test's ledger.
    module = sys.modules.get("looks_snapshot")
    if module:
        module.clear_cache()


@pytest.fixture(autouse=True)
def _isolated_attempt_home(request, monkeypatch):
    if request.module.__name__.startswith("test_attempt_"):
        home = str(request.getfixturevalue("tmp_path"))
        for variable in ("HOME", "USERPROFILE"):
            monkeypatch.setenv(variable, home)
