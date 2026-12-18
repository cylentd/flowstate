import os
import shutil

import pytest

from test_worktree_sweep import Env, env, env_template, g, ws  # noqa: F401


@pytest.fixture()
def sweep_repo_store(env, monkeypatch):
    home = env.root / "home"
    config = home / ".flowstate" / "config.json"
    config.parent.mkdir(parents=True)
    config.write_text('{"store": "repo"}', encoding="utf-8")
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    monkeypatch.delenv("FLOWSTATE_DIR", raising=False)
    monkeypatch.delenv("AGENT_CONDUCTOR_DIR", raising=False)
    legacy = home / ".agent-conductor" / "ledger.json"
    legacy.parent.mkdir()
    legacy.write_text('{"items": []}', encoding="utf-8")


@pytest.fixture()
def repo_store_env(env, env_template, monkeypatch, sweep_repo_store):
    other = Env(env.root / "other")
    shutil.copytree(env_template, other.root)
    monkeypatch.chdir(other.repo)
    fixture_cfg = env.cfg
    env.cfg = ws.Config.default()
    for attr in ("github", "t3", "captures", "jobs"):
        setattr(env.cfg, attr, getattr(fixture_cfg, attr))
    env.cfg.projects = other.cfg.github
    return other


def repo_ledger(repo, content):
    ledger = repo / ".flowstate" / "ledger.json"
    ledger.parent.mkdir()
    if content is not None:
        ledger.write_text(content, encoding="utf-8")


def test_sweep_uses_each_target_repos_ledger(env, repo_store_env):
    other = repo_store_env
    held = env.worktree("held")
    unheld = other.worktree("held")
    repo_ledger(env.repo, '{"items": [{"state": "running", "branch": "held"}]}')
    repo_ledger(other.repo, '{"items": []}')

    result = env.run()

    assert not result.aborted
    assert held.is_dir() and not unheld.exists()
    assert any(row["reason"] == "open ledger item" for row in result.rows)


@pytest.fixture()
def target_git_calls(env, monkeypatch):
    original_git = g.git
    target_calls = []

    def record_git(repo, *args, **kwargs):
        if os.path.samefile(repo, env.repo):
            target_calls.append(args)
        return original_git(repo, *args, **kwargs)

    monkeypatch.setattr(g, "git", record_git)
    return target_calls


@pytest.mark.parametrize("content", [None, "{broken"], ids=["missing", "invalid-json"])
def test_unreadable_repo_ledger_leaves_only_that_repo_untouched(env, repo_store_env, content, target_git_calls):
    other = repo_store_env
    wt = env.worktree("unverified")
    unheld = other.worktree("unheld")
    repo_ledger(env.repo, content)
    repo_ledger(other.repo, '{"items": []}')
    target_git_calls.clear()
    result = env.run()

    assert wt.is_dir() and not unheld.exists()
    assert target_git_calls == []
    assert any(row["outcome"] == "skip" and "ledger.json" in row["reason"] for row in result.rows)
