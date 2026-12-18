"""Shared setup for the hook tests: no test inherits the running session's conductor identity.

A land run from a T3 conductor thread carries T3CODE_THREAD_ID (and a terminal conductor carries
CLAUDE_CONDUCTOR). fresh-start-guard.py exempts conductors, so its hold tests passed nowhere but a
plain shell (failed on 2026-11-14 inside the demo-app conductor). A test that wants a conductor sets
the variable itself with monkeypatch.setenv, which runs after this fixture.

The store variables are cleared and HOME points at a temp folder, so a hook test can never read or
write the real ledger (~/.agent-conductor or ~/.flowstate), whichever store the running session uses.
"""
import pytest

CONDUCTOR_ENV = ("CLAUDE_CONDUCTOR", "CLAUDE_CONDUCTOR_PATH", "T3CODE_THREAD_ID", "AGENT_CONDUCTOR_DIR",
                 "FLOWSTATE_DIR")
HOME_ENV = ("HOME", "USERPROFILE")  # POSIX and Windows spell home differently


@pytest.fixture(autouse=True)
def no_inherited_conductor(monkeypatch, tmp_path_factory):
    for name in CONDUCTOR_ENV:
        monkeypatch.delenv(name, raising=False)
    home = str(tmp_path_factory.mktemp("home"))
    for name in HOME_ENV:
        monkeypatch.setenv(name, home)
