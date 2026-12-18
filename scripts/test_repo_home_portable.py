"""Portable checkout selection through a disposable home directory."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from flowstate_platform.folder_links import ensure  # noqa: E402
from repo_home import repo_home  # noqa: E402

OLD = "Github\x2fagent-config"
NEW = "Projects\x2fflowstate"


@pytest.mark.parametrize(("directories", "want", "warns"), [
    ([], OLD, False),
    ([OLD], OLD, False),
    ([NEW], NEW, False),
    ([OLD, NEW], OLD, True),
])
def test_repo_home_selects_real_checkout(tmp_path, monkeypatch, capsys, directories, want, warns):
    monkeypatch.delenv("FLOWSTATE_HOME", raising=False)
    for name in directories:
        (tmp_path / name).mkdir(parents=True)
    assert repo_home(tmp_path) == tmp_path / want
    assert bool(capsys.readouterr().err) is warns


def test_repo_home_prefers_new_checkout_when_old_is_a_native_link(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("FLOWSTATE_HOME", raising=False)
    new = tmp_path / NEW
    new.mkdir(parents=True)
    ensure(tmp_path / OLD, new, set())
    assert repo_home(tmp_path) == new
    assert capsys.readouterr().err == ""


def test_repo_home_prefers_override(tmp_path, monkeypatch):
    override = tmp_path / "répo choisi"
    monkeypatch.setenv("FLOWSTATE_HOME", str(override))
    assert repo_home(tmp_path) == override


def test_repo_home_preserves_old_file_selection(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("FLOWSTATE_HOME", raising=False)
    old, new = tmp_path / OLD, tmp_path / NEW
    old.parent.mkdir()
    old.touch()
    new.mkdir(parents=True)
    assert repo_home(tmp_path) == old
    assert f"using {old}" in capsys.readouterr().err
