import pytest

from test_readiness import check_repo, make_repo


@pytest.fixture()
def readiness_repo_store(tmp_path, monkeypatch):
    home = tmp_path / "home"
    config = home / ".flowstate" / "config.json"
    config.parent.mkdir(parents=True)
    config.write_text('{"store": "repo"}', encoding="utf-8")
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    for name in ("FLOWSTATE_DIR", "AGENT_CONDUCTOR_DIR"):
        monkeypatch.delenv(name, raising=False)


def test_readiness_reads_the_inspected_repos_store(tmp_path, readiness_repo_store):
    repo = make_repo(tmp_path / "demo")
    store = repo / ".flowstate"
    store.mkdir()
    (store / "ledger.json").write_text('{"conductors": {"demo": {}}}', encoding="utf-8")

    conductor = next(f for f in check_repo(repo, roots=[tmp_path]) if f.check == "conductor")

    assert conductor.ok and conductor.detail == "ledger entry present"
