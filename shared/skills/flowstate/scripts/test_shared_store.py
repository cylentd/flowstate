import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from flowstate_core.store import shared_store_dir  # noqa: E402


@pytest.fixture
def home(tmp_path, monkeypatch):
    for key in ("FLOWSTATE_DIR", "AGENT_CONDUCTOR_DIR"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path


def write_config(home, store):
    (home / ".flowstate").mkdir()
    (home / ".flowstate" / "config.json").write_text(json.dumps({"store": store}), encoding="utf-8")


def test_env_override_wins_over_repo_config(home, monkeypatch):
    write_config(home, "repo")
    monkeypatch.setenv("FLOWSTATE_DIR", str(home / "env-store"))
    assert shared_store_dir() == home / "env-store"


def test_repo_config_has_no_shared_store(home):
    write_config(home, "repo")
    assert shared_store_dir() is None


def test_default_is_agent_conductor_dir_under_home(home):
    assert shared_store_dir() == home / ".agent-conductor"
