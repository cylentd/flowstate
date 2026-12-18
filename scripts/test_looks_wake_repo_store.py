"""wake_url reads a repo-store wake file from the named repo, whatever folder the server runs in."""
import json
import subprocess

from test_looks_wake import WAKE_PREFIX, home, looks_api  # noqa: F401  (home is a fixture)


def repo_store_home(home, monkeypatch, repo):
    for name in ("AGENT_CONDUCTOR_DIR", "FLOWSTATE_DIR"):
        monkeypatch.delenv(name, raising=False)
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    (home / ".flowstate").mkdir()
    (home / ".flowstate" / "config.json").write_text(json.dumps({"store": "repo"}), encoding="utf-8")
    folder = home / "Github" / repo
    subprocess.run(["git", "init", "-q", str(folder)], check=True, capture_output=True)
    return folder


def test_wake_url_resolves_the_named_repos_store_not_the_working_folder(home, monkeypatch):
    folder = repo_store_home(home, monkeypatch, "demo-app")
    (folder / ".flowstate" / "wake").mkdir(parents=True)
    (folder / ".flowstate" / "wake" / "demo-app.url").write_text(WAKE_PREFIX + "tok\n", encoding="utf-8")
    elsewhere = home / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    assert looks_api.wake_url("demo-app") == WAKE_PREFIX + "tok"


def test_wake_url_is_none_when_the_repo_store_has_no_file_for_that_repo(home, monkeypatch):
    repo_store_home(home, monkeypatch, "demo-app")
    monkeypatch.chdir(home)

    assert looks_api.wake_url("demo-app") is None
