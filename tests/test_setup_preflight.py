"""Tests for setup.py, preflight.py, and standalone packages/agent-framework/install.py."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from conftest import CHECKOUT

SETUP_PY = CHECKOUT / "setup.py"
PREFLIGHT_PY = CHECKOUT / ".claude" / "skills" / "flowstate" / "tools" / "preflight.py"
AF_INSTALLER = CHECKOUT / "packages" / "agent-framework" / "install.py"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "core.hooksPath=", *args], cwd=str(cwd), check=True, capture_output=True, text=True)


def _make_repo(tmp_path: Path) -> Path:
    bare = tmp_path / "origin.git"
    _git(tmp_path, "init", "--bare", str(bare))
    repo = tmp_path / "sample"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "dev@example.com")
    _git(repo, "config", "user.name", "Dev")
    _git(repo, "config", "core.excludesFile", str(tmp_path / "no-global-ignore"))
    (repo / "pyproject.toml").write_text("[project]\nname = 'sample'\n", encoding="utf-8")
    _git(repo, "add", "pyproject.toml")
    _git(repo, "commit", "-m", "initial")
    _git(repo, "remote", "add", "origin", str(bare))
    _git(repo, "push", "-u", "origin", "main")
    return repo


def test_setup_project_installs_flowstate_and_passes_preflight(tmp_path):
    repo = _make_repo(tmp_path)
    cfg_dir = tmp_path / "cfg"
    res = subprocess.run(
        [sys.executable, str(SETUP_PY), "--project", str(repo), "--config-dir", str(cfg_dir)],
        capture_output=True, text=True, check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert (repo / ".claude" / "skills" / "flowstate" / "SKILL.md").is_file()
    assert (repo / ".claude" / "agents" / "reviewer.md").is_file()
    assert ".claude/worktrees/" in (repo / ".gitignore").read_text(encoding="utf-8")
    assert json.loads((cfg_dir / "config.json").read_text(encoding="utf-8")) == {"store": "repo"}


def test_setup_refuses_conflicting_agent_without_partial_writes_and_force_replaces(tmp_path):
    repo = _make_repo(tmp_path)
    agents_dst = repo / ".claude" / "agents"
    agents_dst.mkdir(parents=True)
    (agents_dst / "reviewer.md").write_text("# custom reviewer\n", encoding="utf-8")

    refused = subprocess.run(
        [sys.executable, str(SETUP_PY), "--project", str(repo), "--config-dir", str(tmp_path / "cfg")],
        capture_output=True, text=True, check=False,
    )
    assert refused.returncode == 2
    assert not (agents_dst / "builder.md").exists()
    assert (agents_dst / "reviewer.md").read_text(encoding="utf-8") == "# custom reviewer\n"

    forced = subprocess.run(
        [sys.executable, str(SETUP_PY), "--project", str(repo), "--config-dir", str(tmp_path / "cfg"), "--force"],
        capture_output=True, text=True, check=False,
    )
    assert forced.returncode == 0, forced.stdout + forced.stderr
    assert (agents_dst / "builder.md").is_file()


def test_setup_handles_self_project_without_same_file_error(tmp_path):
    res = subprocess.run(
        [sys.executable, str(SETUP_PY), "--project", str(CHECKOUT), "--dry-run"],
        capture_output=True, text=True, check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert "unchanged" in res.stdout


def test_preflight_blocks_when_origin_missing(tmp_path):
    repo = tmp_path / "no-remote"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    res = subprocess.run(
        [sys.executable, str(PREFLIGHT_PY), "--repo", str(repo),
         "--skills", str(CHECKOUT / ".claude" / "skills"),
         "--agents", str(CHECKOUT / ".claude" / "agents"),
         "--config-dir", str(tmp_path / "cfg"), "--json"],
        capture_output=True, text=True, check=False,
    )
    assert res.returncode == 1
    items = {item["name"]: item for item in json.loads(res.stdout)}
    assert items["repo_remote"]["status"] == "FAIL"


def test_setup_framework_only_installs_checks_and_uninstalls_with_overrides(tmp_path):
    target = tmp_path / "home"
    overrides = tmp_path / "overrides"
    target.mkdir()
    (overrides / ".agents" / "references" / "domains").mkdir(parents=True)
    (overrides / ".agents" / "references" / "domains" / "custom.md").write_text("# Custom\n", encoding="utf-8")

    res = subprocess.run(
        [sys.executable, str(SETUP_PY), "--framework-only", "--target", str(target),
         "--overrides-dir", str(overrides)],
        capture_output=True, text=True, check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    assert (target / ".agents" / "references" / "domains" / "index.md").is_file()
    assert (target / ".agents" / "references" / "domains" / "custom.md").is_file()
    assert (target / ".agents" / "standards" / "baseline.md").is_file()

    un = subprocess.run(
        [sys.executable, str(AF_INSTALLER), "uninstall", "--target", str(target)],
        capture_output=True, text=True, check=False,
    )
    assert un.returncode == 0, un.stdout + un.stderr
    assert not (target / ".agents" / "references" / "domains" / "index.md").exists()
    assert not (target / ".agents" / "references" / "domains" / "custom.md").exists()
