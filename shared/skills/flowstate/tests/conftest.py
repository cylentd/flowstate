"""Provide a temporary home, a clean git repo, and a ledger guard for tests and their Python children."""
import importlib
import subprocess
import sys

import pytest
from _fresh_helpers import FLOWSTATE, REAL_LEDGER, run, sandbox_env
from _ledger_write_guard import LedgerWriteGuard


# Hook tests may already hold the namespace and its submodules. Reload in
# place so those references survive when the CLI supplies flowstate.main.
# test_ledger_guard copies this file to a temp folder that has no CLI.
if (FLOWSTATE / "scripts" / "flowstate.py").is_file():
    sys.path.insert(0, str(FLOWSTATE / "scripts"))
    flowstate = importlib.import_module("flowstate")
    if flowstate.__file__ is None:
        importlib.reload(flowstate)
    flowstate.__path__ = [str(FLOWSTATE)]


class LedgerViolationReporter:
    def __init__(self):
        self.violations = []

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_teardown(self):
        """Report even swallowed guard errors after the item and its fixtures finish."""
        outcome = yield
        if not self.violations:
            return
        message = "\n".join(self.violations)
        self.violations.clear()
        if outcome.excinfo is not None:
            outcome.excinfo[1].add_note(message)
        else:
            outcome.force_exception(pytest.fail.Exception(message, pytrace=False))


@pytest.fixture(scope="session", autouse=True)
def real_ledger_untouched(pytestconfig):
    """Block and record matched writes in pytest, not writes by other processes."""
    reporter = LedgerViolationReporter()
    guard = LedgerWriteGuard(REAL_LEDGER.resolve(), reporter.violations.append)
    pytestconfig.pluginmanager.register(reporter)
    sys.addaudithook(guard)
    try:
        yield
    finally:
        guard.ledger_path = None
        pytestconfig.pluginmanager.unregister(reporter)


@pytest.fixture(scope="session")
def installed_home(tmp_path_factory):
    """A temp HOME with Flowstate installed by install.py using only its defaults."""
    home = tmp_path_factory.mktemp("home")
    done = run([FLOWSTATE / "install.py"], sandbox_env(home), home)
    assert done.returncode == 0, done.stderr
    return home


@pytest.fixture()
def repo(tmp_path):
    """A clean git repository with no commits and no conductors."""
    folder = tmp_path / "project"
    folder.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=folder, env=sandbox_env(tmp_path), check=True)
    return folder


@pytest.fixture()
def ledger(installed_home, repo):
    """ledger(*args) runs the installed flowstate.py inside the clean repo and returns the process."""
    script = installed_home / ".claude" / "skills" / "flowstate" / "scripts" / "flowstate.py"
    return lambda *args: run([script, *args], sandbox_env(installed_home), repo)
