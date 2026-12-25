"""Run the dispatch gate fixtures without the user's own Flowstate config."""
import pytest


@pytest.fixture(autouse=True)
def _isolated_dispatch_home(request, monkeypatch):
    if request.module.__name__ in ("test_agent_gate", "test_shell_gate", "test_t3_tool_gate"):
        home = str(request.getfixturevalue("tmp_path"))
        for variable in ("HOME", "USERPROFILE"):
            monkeypatch.setenv(variable, home)
