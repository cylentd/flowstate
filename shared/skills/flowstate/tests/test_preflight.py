"""Tests for shared/skills/flowstate/scripts/preflight.py."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
import preflight  # noqa: E402


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "core.hooksPath=", *args], cwd=str(repo), check=True, capture_output=True, text=True)


def _make_repo_with_origin(tmp_path: Path) -> Path:
    bare = tmp_path / "origin.git"
    _git(tmp_path, "init", "--bare", str(bare))
    repo = tmp_path / "demo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "core.excludesFile", str(tmp_path / "no-global-ignore"))
    (repo / "README.md").write_text("# demo\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "init")
    _git(repo, "remote", "add", "origin", str(bare))
    _git(repo, "push", "-u", "origin", "main")
    return repo


def _install_fake_agents(agents_dir: Path, *, reviewer_block: str | None = None, include_builder: bool = True) -> None:
    agents_dir.mkdir(parents=True, exist_ok=True)
    if include_builder:
        (agents_dir / "builder.md").write_text("---\nname: builder\ndisallowedTools: Agent\n---\n", encoding="utf-8")
    rev = reviewer_block if reviewer_block is not None else "---\nname: reviewer\ntools: Read, Grep, Glob, Bash\n---\n"
    (agents_dir / "reviewer.md").write_text(rev, encoding="utf-8")
    (agents_dir / "qa.md").write_text("---\nname: qa\ntools: Read, Grep, Glob, Bash\n---\n", encoding="utf-8")


@pytest.fixture()
def configured_repo(tmp_path: Path):
    repo = _make_repo_with_origin(tmp_path)
    (repo / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
    skills = repo / ".claude" / "skills"
    for name in ("flowstate", "lead"):
        folder = skills / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "SKILL.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8")
    scripts = skills / "flowstate" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    (scripts / "flowstate.py").write_text("import sys\nprint('/tmp/fake-ledger')\nsys.exit(0)\n", encoding="utf-8")
    agents = repo / ".claude" / "agents"
    _install_fake_agents(agents)
    return repo, skills, agents, tmp_path / "flowstate-cfg"


def test_preflight_passes_on_configured_repo(configured_repo):
    repo, skills, agents, cfg = configured_repo
    results = preflight.run_preflight(repo, skills_dir=skills, agents_dir=agents, config_dir=cfg, init=True)
    by_name = {r.name: r for r in results}

    assert all(by_name[k].status == preflight.PASS for k in ("repo_git", "repo_remote", "skills", "agents", "ledger_cli"))
    assert by_name["test_command"].detail == "detected `python -m pytest -q` (python project files)"


def test_preflight_init_adds_gitignore_and_default_config_idempotently(configured_repo):
    repo, skills, agents, cfg = configured_repo
    preflight.run_preflight(repo, skills_dir=skills, agents_dir=agents, config_dir=cfg, init=True)
    preflight.run_preflight(repo, skills_dir=skills, agents_dir=agents, config_dir=cfg, init=True)

    lines = (repo / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert lines.count(".claude/worktrees/") == 1
    assert json.loads((cfg / "config.json").read_text(encoding="utf-8")) == {"store": "repo"}


def test_preflight_init_preserves_existing_config_and_rejects_non_object(tmp_path):
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    (cfg_dir / "config.json").write_text('{"store": "/custom"}\n', encoding="utf-8")
    res = preflight.check_config(cfg_dir, init=True)
    assert res.status == preflight.PASS and "/custom" in res.detail

    (cfg_dir / "config.json").write_text('["not-an-object"]\n', encoding="utf-8")
    assert preflight.check_config(cfg_dir, init=True).status == preflight.FAIL


def test_preflight_fails_when_origin_missing(tmp_path):
    repo = tmp_path / "no-origin"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    res = preflight.check_repo_remote(repo)
    assert res.status == preflight.FAIL
    assert "origin" in res.detail


@pytest.mark.parametrize(
    ("reviewer_block", "include_builder"),
    [
        ("---\nname: reviewer\ntools: [Read, Edit]\n---\n", True),
        ("---\nname: reviewer\ntools:\n  - Read\n  - Write(*)\n---\n", True),
        ("---\nname: reviewer\ntools: Read, MultiEdit\n---\n", False),
        ("# No frontmatter\n---\ntools: Read, Bash\n---\n", True),
    ],
)
def test_preflight_fails_on_bypassed_or_missing_readonly_allowlist(tmp_path, reviewer_block, include_builder):
    agents = tmp_path / "agents"
    _install_fake_agents(agents, reviewer_block=reviewer_block, include_builder=include_builder)
    assert preflight.check_agents(agents).status == preflight.FAIL


def test_preflight_handles_missing_git_without_crashing(tmp_path, monkeypatch):
    monkeypatch.setattr(preflight.shutil, "which", lambda name: None if name == "git" else "/bin/claude")
    results = preflight.run_preflight(tmp_path, config_dir=tmp_path / "cfg", home_dir=tmp_path)
    by_name = {r.name: r for r in results}
    assert by_name["git"].status == preflight.FAIL
    assert "repo_git" not in by_name


def test_resolve_dir_falls_back_to_home_when_repo_dir_lacks_flowstate(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".claude" / "skills").mkdir(parents=True)
    home = tmp_path / "home"
    (home / ".claude" / "skills" / "flowstate").mkdir(parents=True)
    (home / ".claude" / "skills" / "flowstate" / "SKILL.md").write_text("---\nname: flowstate\n---\n", encoding="utf-8")

    picked = preflight._resolve_dir(None, repo, "skills", home, preflight._has_flowstate_skills)
    assert picked == home / ".claude" / "skills"


@pytest.mark.parametrize(
    ("filename", "content", "expected"),
    [
        ("package.json", '{"scripts": {"test": "vitest run"}}', "npm test"),
        ("Cargo.toml", "[package]\nname = 'demo'\n", "cargo test"),
        ("go.mod", "module example.com/demo\n", "go test ./..."),
        (".testing.json", '{"command": "pytest -m unit"}', "pytest -m unit"),
    ],
)
def test_detect_test_command_across_ecosystems(tmp_path, filename, content, expected):
    (tmp_path / filename).write_text(content, encoding="utf-8")
    cmd, _ = preflight.detect_test_command(tmp_path)
    assert cmd == expected


def test_preflight_cli_json_output_and_exit_code_on_missing_skills(tmp_path, capsys):
    repo = _make_repo_with_origin(tmp_path)
    rc = preflight.main(["--repo", str(repo), "--skills", str(tmp_path / "missing"),
                         "--agents", str(tmp_path / "missing-agents"),
                         "--config-dir", str(tmp_path / "cfg"), "--json"])
    assert rc == preflight.EXIT_FAIL
    payload = json.loads(capsys.readouterr().out)
    assert any(item["name"] == "skills" and item["status"] == "FAIL" for item in payload)


def _make_local_repo_no_remote(tmp_path: Path, name: str = "local-only", *, with_commit: bool = True, branch: str = "main") -> Path:
    repo = tmp_path / name
    repo.mkdir()
    _git(repo, "init", "-b", branch)
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "core.excludesFile", str(tmp_path / "no-global-ignore"))
    if with_commit:
        (repo / "README.md").write_text("# local\n", encoding="utf-8")
        _git(repo, "add", "README.md")
        _git(repo, "commit", "-m", "init")
    return repo


def test_dispatch_preflight_dirty_root_checkout_isolated_succeeds_on_origin_main(tmp_path, capsys):
    repo = _make_repo_with_origin(tmp_path)
    # Dirty both tracked and untracked files in the Lead root checkout.
    (repo / "README.md").write_text("# dirty edit\n", encoding="utf-8")
    (repo / "untracked.txt").write_text("scratch\n", encoding="utf-8")

    rc = preflight.main(["--dispatch", "--repo", str(repo), "--isolation", "worktree", "--json"])
    assert rc == preflight.EXIT_OK
    payload = {item["name"]: item for item in json.loads(capsys.readouterr().out)}
    assert payload["dispatch_base"]["status"] == preflight.PASS
    assert "origin/main" in payload["dispatch_base"]["detail"]
    assert payload["dispatch_checkout"]["status"] == preflight.PASS
    assert "ignores dirty Lead checkout" in payload["dispatch_checkout"]["detail"]


def _commit_file(repo: Path, name: str, content: str, msg: str) -> None:
    (repo / name).write_text(content, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "commit", "-m", msg)


def test_dispatch_preflight_lead_worktree_non_main_branch_succeeds_on_origin_main(tmp_path, capsys):
    repo = _make_repo_with_origin(tmp_path)
    lead_wt = tmp_path / "lead-worktree"
    _git(repo, "worktree", "add", "-b", "lead/triage-branch", str(lead_wt), "origin/main")
    (lead_wt / "wip.txt").write_text("uncommitted\n", encoding="utf-8")

    rc = preflight.main(["--dispatch", "--repo", str(lead_wt), "--isolation", "worktree", "--json"])
    assert rc == preflight.EXIT_OK
    payload = {item["name"]: item for item in json.loads(capsys.readouterr().out)}
    assert payload["repo_git"]["status"] == preflight.PASS
    assert payload["dispatch_base"]["status"] == preflight.PASS
    assert "origin/main" in payload["dispatch_base"]["detail"]
    assert payload["dispatch_checkout"]["status"] == preflight.PASS


def test_dispatch_preflight_fails_when_lead_head_ahead_of_origin_main(tmp_path, capsys):
    repo = _make_repo_with_origin(tmp_path)
    lead_wt = tmp_path / "lead-ahead"
    _git(repo, "worktree", "add", "-b", "lead/local-work", str(lead_wt), "origin/main")
    _commit_file(lead_wt, "notes.txt", "lead note\n", "lead local commit")

    rc = preflight.main(["--dispatch", "--repo", str(lead_wt), "--isolation", "worktree", "--json"])
    assert rc == preflight.EXIT_FAIL
    payload = {item["name"]: item for item in json.loads(capsys.readouterr().out)}
    assert payload["dispatch_base"]["status"] == preflight.PASS
    assert payload["dispatch_checkout"]["status"] == preflight.FAIL
    assert "does not match origin/main" in payload["dispatch_checkout"]["detail"]


def test_dispatch_preflight_fails_when_lead_head_behind_origin_main(tmp_path, capsys):
    repo = _make_repo_with_origin(tmp_path)
    _commit_file(repo, "second.txt", "second\n", "second commit")
    _git(repo, "push", "origin", "main")
    _git(repo, "reset", "--hard", "HEAD~1")

    rc = preflight.main(["--dispatch", "--repo", str(repo), "--isolation", "worktree", "--json"])
    assert rc == preflight.EXIT_FAIL
    payload = {item["name"]: item for item in json.loads(capsys.readouterr().out)}
    assert payload["dispatch_base"]["status"] == preflight.PASS
    assert payload["dispatch_checkout"]["status"] == preflight.FAIL
    assert "does not match origin/main" in payload["dispatch_checkout"]["detail"]


def test_dispatch_preflight_missing_remote_falls_back_to_local_main(tmp_path, capsys):
    repo = _make_local_repo_no_remote(tmp_path)
    # Switch Lead checkout off main and dirty it; local main still resolves as fallback anchor.
    _git(repo, "switch", "-c", "feature/lead")
    (repo / "dirty.txt").write_text("wip\n", encoding="utf-8")

    rc = preflight.main(["--dispatch", "--repo", str(repo), "--isolation", "worktree", "--json"])
    assert rc == preflight.EXIT_OK
    payload = {item["name"]: item for item in json.loads(capsys.readouterr().out)}
    assert payload["dispatch_base"]["status"] == preflight.WARN
    assert "local main" in payload["dispatch_base"]["detail"]
    assert payload["dispatch_checkout"]["status"] == preflight.PASS


def test_dispatch_preflight_fails_closed_when_origin_main_unresolved(tmp_path, capsys):
    bare = tmp_path / "empty-origin.git"
    _git(tmp_path, "init", "--bare", str(bare))
    repo = _make_local_repo_no_remote(tmp_path, name="unfetched-origin")
    _git(repo, "remote", "add", "origin", str(bare))

    rc = preflight.main(["--dispatch", "--repo", str(repo), "--isolation", "worktree", "--json"])
    assert rc == preflight.EXIT_FAIL
    payload = {item["name"]: item for item in json.loads(capsys.readouterr().out)}
    assert payload["dispatch_base"]["status"] == preflight.FAIL
    assert "origin/main" in payload["dispatch_base"]["detail"]


def test_dispatch_preflight_fails_closed_when_no_remote_and_no_default_branch(tmp_path, capsys):
    repo = _make_local_repo_no_remote(tmp_path, name="unborn", with_commit=False)

    rc = preflight.main(["--dispatch", "--repo", str(repo), "--isolation", "worktree", "--json"])
    assert rc == preflight.EXIT_FAIL
    payload = {item["name"]: item for item in json.loads(capsys.readouterr().out)}
    assert payload["dispatch_base"]["status"] == preflight.FAIL


def test_dispatch_preflight_fails_closed_on_explicit_unresolved_base_ref(tmp_path, capsys):
    repo = _make_repo_with_origin(tmp_path)

    rc = preflight.main(["--dispatch", "--repo", str(repo), "--base-ref", "origin/does-not-exist", "--json"])
    assert rc == preflight.EXIT_FAIL
    payload = {item["name"]: item for item in json.loads(capsys.readouterr().out)}
    assert payload["dispatch_base"]["status"] == preflight.FAIL
    assert "origin/does-not-exist" in payload["dispatch_base"]["detail"]


def test_dispatch_preflight_fails_closed_on_dirty_shared_checkout(tmp_path, capsys):
    repo = _make_repo_with_origin(tmp_path)
    (repo / "README.md").write_text("# dirty shared\n", encoding="utf-8")

    rc = preflight.main(["--dispatch", "--repo", str(repo), "--isolation", "shared", "--json"])
    assert rc == preflight.EXIT_FAIL
    payload = {item["name"]: item for item in json.loads(capsys.readouterr().out)}
    assert payload["dispatch_base"]["status"] == preflight.PASS
    assert payload["dispatch_checkout"]["status"] == preflight.FAIL
    assert "dirty" in payload["dispatch_checkout"]["detail"]


def test_dispatch_preflight_allows_clean_shared_checkout(tmp_path, capsys):
    repo = _make_repo_with_origin(tmp_path)

    rc = preflight.main(["--dispatch", "--repo", str(repo), "--isolation", "shared", "--json"])
    assert rc == preflight.EXIT_OK
    payload = {item["name"]: item for item in json.loads(capsys.readouterr().out)}
    assert payload["dispatch_base"]["status"] == preflight.PASS
    assert payload["dispatch_checkout"]["status"] == preflight.PASS


def test_dispatch_preflight_accepts_clean_target_isolated_worktree(tmp_path):
    repo = _make_repo_with_origin(tmp_path)
    (repo / "README.md").write_text("# dirty root\n", encoding="utf-8")
    worker_wt = tmp_path / "worker-wt"
    _git(repo, "worktree", "add", "-b", "worker/task-1", str(worker_wt), "origin/main")

    by_name = {r.name: r for r in preflight.run_dispatch_preflight(repo, isolation="worktree", worktree=worker_wt)}
    assert by_name["dispatch_base"].status == preflight.PASS
    assert by_name["dispatch_checkout"].status == preflight.PASS
    assert by_name["target_worktree"].status == preflight.PASS


def test_dispatch_preflight_rejects_dirty_target_isolated_worktree(tmp_path):
    repo = _make_repo_with_origin(tmp_path)
    worker_wt = tmp_path / "worker-wt"
    _git(repo, "worktree", "add", "-b", "worker/task-1", str(worker_wt), "origin/main")
    (worker_wt / "dirty.txt").write_text("dirty\n", encoding="utf-8")

    by_name = {r.name: r for r in preflight.run_dispatch_preflight(repo, isolation="worktree", worktree=worker_wt)}
    assert by_name["target_worktree"].status == preflight.FAIL
    assert "dirty" in by_name["target_worktree"].detail


@pytest.mark.parametrize("kind", ["missing", "non_git", "subdir"])
def test_dispatch_preflight_rejects_invalid_target_worktree_paths(tmp_path, kind):
    repo = _make_repo_with_origin(tmp_path)
    target = tmp_path / "nope"
    if kind == "non_git":
        target = tmp_path / "plain-dir"
        target.mkdir()
    elif kind == "subdir":
        target = repo / "nested"
        target.mkdir()

    by_name = {r.name: r for r in preflight.run_dispatch_preflight(repo, isolation="worktree", worktree=target)}
    assert by_name["target_worktree"].status == preflight.FAIL


def test_dispatch_preflight_rejects_foreign_repo_target_worktree(tmp_path):
    repo = _make_repo_with_origin(tmp_path)
    other_repo = _make_local_repo_no_remote(tmp_path, name="other-repo")

    by_name = {r.name: r for r in preflight.run_dispatch_preflight(repo, isolation="worktree", worktree=other_repo)}
    assert by_name["target_worktree"].status == preflight.FAIL
    assert "does not belong" in by_name["target_worktree"].detail


def test_dispatch_preflight_rejects_lead_checkout_as_target_worktree(tmp_path):
    repo = _make_repo_with_origin(tmp_path)

    by_name = {r.name: r for r in preflight.run_dispatch_preflight(repo, isolation="worktree", worktree=repo)}
    assert by_name["target_worktree"].status == preflight.FAIL
    assert "distinct" in by_name["target_worktree"].detail


@pytest.mark.parametrize("ref_kind", ["branch", "tag"])
def test_dispatch_preflight_ignores_spoofed_local_origin_main_ref(tmp_path, ref_kind):
    bare = tmp_path / "empty-origin.git"
    _git(tmp_path, "init", "--bare", str(bare))
    repo = _make_local_repo_no_remote(tmp_path, name=f"spoof-{ref_kind}")
    _git(repo, "remote", "add", "origin", str(bare))
    _git(repo, "branch", "origin/main") if ref_kind == "branch" else _git(repo, "tag", "origin/main")

    by_name = {r.name: r for r in preflight.run_dispatch_preflight(repo, isolation="worktree")}
    assert by_name["dispatch_base"].status == preflight.FAIL
    assert preflight.check_repo_remote(repo).status == preflight.WARN


def test_dispatch_preflight_fails_closed_when_worktree_dirty_check_errors(tmp_path, monkeypatch):
    repo = _make_repo_with_origin(tmp_path)
    monkeypatch.setattr(preflight, "_is_worktree_dirty", lambda _path: (None, "status error"))

    by_name = {r.name: r for r in preflight.run_dispatch_preflight(repo, isolation="worktree")}
    assert by_name["dispatch_checkout"].status == preflight.FAIL
    assert "status error" in by_name["dispatch_checkout"].detail


@pytest.mark.parametrize(
    "argv",
    [
        ["--isolation", "worktree"],
        ["--worktree", "some-wt"],
        ["--base-ref", "origin/main"],
        ["--fetch"],
        ["--dispatch", "--init"],
    ],
)
def test_preflight_cli_rejects_invalid_dispatch_flag_combinations(tmp_path, argv):
    with pytest.raises(SystemExit) as exc_info:
        preflight.main(["--repo", str(tmp_path), *argv])
    assert exc_info.value.code == 2


def test_dispatch_preflight_fetch_updates_origin_main_and_fails_on_bad_remote(tmp_path):
    repo = _make_repo_with_origin(tmp_path)
    results = {r.name: r for r in preflight.run_dispatch_preflight(repo, fetch=True)}
    assert results["dispatch_base"].status == preflight.PASS
    assert "origin/main" in results["dispatch_base"].detail

    _git(repo, "remote", "set-url", "origin", str(tmp_path / "missing-remote.git"))
    bad_results = {r.name: r for r in preflight.run_dispatch_preflight(repo, fetch=True)}
    assert bad_results["dispatch_base"].status == preflight.FAIL
    assert "fetch" in bad_results["dispatch_base"].detail


@pytest.fixture()
def dispatch_lead_env(tmp_path: Path, monkeypatch):
    from datetime import datetime, timezone
    from flowstate_core import codex_context
    repo, store = _make_repo_with_origin(tmp_path), tmp_path / "store"
    store.mkdir()
    monkeypatch.setenv("FLOWSTATE_DIR", str(store))
    monkeypatch.setenv("T3CODE_THREAD_ID", "lead-preflight")
    def setup(*, rotate: bool, used_tokens: int):
        entry = {"session": "t3:lead-preflight", "seen": datetime.now(timezone.utc).isoformat(), **({"rotate": True} if rotate else {})}
        (store / "ledger.json").write_text(json.dumps({"conductors": {"demo": entry}, "items": []}), encoding="utf-8")
        monkeypatch.setattr(codex_context, "sample", lambda *_: (used_tokens, "native-1"))
        return repo, store
    return setup


def test_dispatch_preflight_fails_closed_when_standing_lead_needs_rotation(dispatch_lead_env, capsys):
    repo, store = dispatch_lead_env(rotate=True, used_tokens=195_000)
    rc = preflight.main(["--dispatch", "--repo", str(repo), "--json"])
    assert rc == preflight.EXIT_FAIL
    payload = {item["name"]: item for item in json.loads(capsys.readouterr().out)}
    assert payload["lead_rotation"]["status"] == preflight.FAIL
    assert "rotate-lead --repo demo prepare" in payload["lead_rotation"]["detail"]
    saved = json.loads((store / "ledger.json").read_text(encoding="utf-8"))
    assert saved["lead_rotations"]


@pytest.mark.parametrize(("rotate", "used_tokens"), [(True, 120_000), (False, 250_000)])
def test_dispatch_preflight_passes_when_below_threshold_or_not_opted_in(dispatch_lead_env, capsys, rotate, used_tokens):
    repo, _ = dispatch_lead_env(rotate=rotate, used_tokens=used_tokens)
    rc = preflight.main(["--dispatch", "--repo", str(repo), "--json"])
    assert rc == preflight.EXIT_OK
    payload = {item["name"]: item for item in json.loads(capsys.readouterr().out)}
    assert payload["lead_rotation"]["status"] == preflight.PASS
