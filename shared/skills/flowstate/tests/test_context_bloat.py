"""Tests for Flowstate preflight context-bloat check (#1338)."""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import flowstate  # noqa: E402
import preflight  # noqa: E402


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "core.hooksPath=", *args], cwd=str(repo), check=True, capture_output=True, text=True)


def _write_sized(path: Path, size_bytes: int, fill: str = "a") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((fill * size_bytes).encode("ascii"))
    return path


@pytest.fixture()
def isolated_dirs(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    home = tmp_path / "home"
    repo.mkdir()
    home.mkdir()
    return repo, home


@pytest.fixture()
def bloated_origin_repo(isolated_dirs, tmp_path: Path) -> tuple[Path, Path]:
    repo, home = isolated_dirs
    bare = tmp_path / "origin.git"
    _git(tmp_path, "init", "--bare", str(bare))
    for args in (
        ("init", "-b", "main"),
        ("config", "user.email", "test@example.com"),
        ("config", "user.name", "Test User"),
        ("config", "core.excludesFile", str(tmp_path / "no-global-ignore")),
    ):
        _git(repo, *args)
    _write_sized(repo / "AGENTS.md", preflight.CONTEXT_BLOAT_WARN_TOTAL_BYTES + 1024)
    for args in (("add", "AGENTS.md"), ("commit", "-m", "init"), ("remote", "add", "origin", str(bare)), ("push", "-u", "origin", "main")):
        _git(repo, *args)
    return repo, home


@pytest.fixture()
def isolated_flowstate_env(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    repo = tmp_path / "target"
    home = tmp_path / "home"
    repo.mkdir()
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path / "store"))
    monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)  # The user's own terminal, not the thread running the tests.
    return repo, home


def test_clean_small_repo_passes_with_bytes_and_token_estimate(isolated_dirs):
    repo, home = isolated_dirs
    _write_sized(repo / "AGENTS.md", 1200)
    _write_sized(repo / "CLAUDE.md", 801)
    _write_sized(repo / ".claude" / "rules" / "style.md", 400)

    res = preflight.check_context_bloat(repo, home_dir=home)
    assert (res.name, res.status) == ("context_bloat", preflight.PASS)
    assert res.data["total_bytes"] == 2401
    assert res.data["est_tokens"] == math.ceil(2401 / preflight.CONTEXT_BLOAT_BYTES_PER_TOKEN)
    assert [f["path"] for f in res.data["files"]] == ["AGENTS.md", "CLAUDE.md", ".claude/rules/style.md"]
    assert "2,401 B" in res.detail and f"~{math.ceil(2401 / 4):,} tok/turn" in res.detail


def test_missing_files_and_directories_handled_gracefully(tmp_path: Path):
    repo = tmp_path / "empty-repo"
    repo.mkdir()

    res = preflight.check_context_bloat(repo, home_dir=tmp_path / "no-such-home")
    assert res.status == preflight.PASS
    assert (res.data["total_bytes"], res.data["est_tokens"], res.data["file_count"]) == (0, 0, 0)
    assert res.data["files"] == []


def test_bloated_repo_warns_with_descending_top_offenders(isolated_dirs):
    repo, home = isolated_dirs
    _write_sized(repo / ".claude" / "rules" / "nested" / "deep.md", 5000)
    _write_sized(repo / "AGENTS.md", 20000)
    _write_sized(repo / ".claude" / "CLAUDE.md", 12000)
    _write_sized(home / ".claude" / "CLAUDE.md", 3000)

    res = preflight.check_context_bloat(repo, home_dir=home)
    assert res.status == preflight.WARN and bool(res.fix)
    assert (res.data["exceeds_total"], res.data["exceeds_file"]) == (True, True)
    assert (res.data["total_bytes"], res.data["est_tokens"]) == (40000, 10000)
    assert [f["path"] for f in res.data["files"]] == [
        "AGENTS.md", ".claude/CLAUDE.md", ".claude/rules/nested/deep.md", "~/.claude/CLAUDE.md",
    ]
    assert "40,000 B" in res.detail and "~10,000 tok/turn" in res.detail
    assert res.detail.index("AGENTS.md") < res.detail.index(".claude/CLAUDE.md")


def test_single_file_bloat_warns_even_when_total_within_budget(isolated_dirs):
    repo, home = isolated_dirs
    _write_sized(repo / "AGENTS.md", preflight.CONTEXT_BLOAT_WARN_FILE_BYTES + 100)

    res = preflight.check_context_bloat(repo, home_dir=home)
    assert res.status == preflight.WARN
    assert (res.data["exceeds_total"], res.data["exceeds_file"]) == (False, True)


def test_strict_mode_upgrades_bloat_warning_to_fail(isolated_dirs):
    repo, home = isolated_dirs
    _write_sized(repo / "AGENTS.md", preflight.CONTEXT_BLOAT_WARN_TOTAL_BYTES + 400)

    assert preflight.check_context_bloat(repo, home_dir=home, strict=False).status == preflight.WARN
    fail_res = preflight.check_context_bloat(repo, home_dir=home, strict=True)
    assert fail_res.status == preflight.FAIL and fail_res.data["strict"] is True


def test_os_symlinks_deduplicated_and_outside_bounds_skipped(isolated_dirs, tmp_path: Path):
    repo, home = isolated_dirs
    target_in_repo = _write_sized(repo / "AGENTS.md", 2000)
    outside_secret = _write_sized(tmp_path / "outside" / "huge-secret.md", 50000)
    os.symlink(target_in_repo, repo / "CLAUDE.md")
    (repo / ".claude" / "rules").mkdir(parents=True)
    os.symlink(outside_secret, repo / ".claude" / "rules" / "escape.md")

    res = preflight.check_context_bloat(repo, home_dir=home)
    assert res.status == preflight.PASS
    assert (res.data["file_count"], res.data["total_bytes"]) == (1, 2000)
    assert any(item["path"] == ".claude/rules/escape.md" for item in res.data["skipped_symlinks"])


def test_realpath_dedup_and_outside_bounds_protection(isolated_dirs, tmp_path: Path, monkeypatch):
    repo, home = isolated_dirs
    agents = _write_sized(repo / "AGENTS.md", 1500)
    claude = _write_sized(repo / "CLAUDE.md", 1500)
    escape = _write_sized(repo / ".claude" / "rules" / "escape.md", 100)
    secret = _write_sized(tmp_path / "outside" / "secret.md", 60000)
    orig = preflight.os.path.realpath
    overrides = {os.path.normcase(str(claude)): str(agents), os.path.normcase(str(escape)): str(secret)}
    monkeypatch.setattr(preflight.os.path, "realpath", lambda p: overrides.get(os.path.normcase(os.path.abspath(p)), orig(p)))

    res = preflight.check_context_bloat(repo, home_dir=home)
    assert res.status == preflight.PASS
    assert (res.data["file_count"], res.data["total_bytes"]) == (1, 1500)
    assert any(item["path"] == ".claude/rules/escape.md" for item in res.data["skipped_symlinks"])


def test_onboarding_preflight_includes_non_blocking_context_bloat(bloated_origin_repo, tmp_path: Path):
    repo, home = bloated_origin_repo
    by_name = {r.name: r for r in preflight.run_preflight(repo, config_dir=tmp_path / "cfg", home_dir=home)}
    assert by_name["context_bloat"].status == preflight.WARN
    assert by_name["context_bloat"].data["total_bytes"] == preflight.CONTEXT_BLOAT_WARN_TOTAL_BYTES + 1024


def test_dispatch_preflight_cli_warns_non_blocking_and_fails_when_strict(bloated_origin_repo, capsys, monkeypatch):
    repo, home = bloated_origin_repo
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    rc = preflight.main(["--dispatch", "--repo", str(repo), "--isolation", "worktree", "--json"])
    payload = {item["name"]: item for item in json.loads(capsys.readouterr().out)}
    assert rc == preflight.EXIT_OK
    assert payload["context_bloat"]["status"] == preflight.WARN
    assert payload["context_bloat"]["data"]["top_offenders"][0]["path"] == "AGENTS.md"

    rc_strict = preflight.main([
        "--dispatch", "--repo", str(repo), "--isolation", "worktree", "--strict-context-bloat", "--json",
    ])
    strict_payload = {item["name"]: item for item in json.loads(capsys.readouterr().out)}
    assert rc_strict == preflight.EXIT_FAIL and strict_payload["context_bloat"]["status"] == preflight.FAIL


def test_flowstate_launch_emits_non_blocking_context_bloat_warning(isolated_flowstate_env, capsys, monkeypatch):
    repo, _ = isolated_flowstate_env
    _write_sized(repo / "AGENTS.md", preflight.CONTEXT_BLOAT_WARN_TOTAL_BYTES + 512)
    with monkeypatch.context() as registration:
        registration.setenv("T3CODE_THREAD_ID", "coord-1")
        assert flowstate.main(["coordinator", "--session", "Coord t3:coord-1"]) == 0
        capsys.readouterr()
        rc = flowstate.main([
            "launch", "--by", "t3:coord-1", "--to", "t3:lead-1",
            "--repo", "bloated-scope", "--path", str(repo), "--note", "start work",
        ])
    captured = capsys.readouterr()
    assert rc == 0 and captured.out.strip() == "scope bloated-scope"
    assert "context-bloat warning" in captured.err and "AGENTS.md" in captured.err


def test_flowstate_hello_emits_warning_only_when_over_budget(isolated_flowstate_env, tmp_path: Path, capsys):
    clean_repo, _ = isolated_flowstate_env
    bloated_repo = tmp_path / "bloated"
    _write_sized(clean_repo / "AGENTS.md", 500)
    _write_sized(bloated_repo / "AGENTS.md", preflight.CONTEXT_BLOAT_WARN_FILE_BYTES + 256)

    assert flowstate.main(["hello", "--repo", "clean-scope", "--session", "Lead t3:l1", "--path", str(clean_repo)]) == 0
    assert "context-bloat warning" not in capsys.readouterr().err
    assert flowstate.main(["hello", "--repo", "bloated-scope", "--session", "Lead t3:l2", "--path", str(bloated_repo)]) == 0
    err = capsys.readouterr().err
    assert "context-bloat warning" in err and "AGENTS.md" in err


def test_human_readable_report_shows_context_bloat_warning_and_fix(isolated_dirs):
    repo, home = isolated_dirs
    _write_sized(repo / "AGENTS.md", preflight.CONTEXT_BLOAT_WARN_TOTAL_BYTES + 100)
    _write_sized(repo / "CLAUDE.md", 4000)

    report = preflight.format_report([preflight.check_context_bloat(repo, home_dir=home)], dispatch=True)
    assert "WARN  context_bloat" in report and "AGENTS.md" in report
    assert "fix:" in report and "Ready for dispatch with 1 warning(s)." in report


def test_path_scoped_claude_rules_excluded_while_unconditional_counted(isolated_dirs):
    repo, home = isolated_dirs
    rules_dir = repo / ".claude" / "rules"
    rules_dir.mkdir(parents=True)
    (rules_dir / "docs-only.md").write_text("---\npaths:\n  - docs/**/*.md\n---\n" + ("x" * 17027), encoding="utf-8")
    (rules_dir / "py-glob.md").write_text('---\nglobs: "**/*.py"\n---\n' + ("y" * 17027), encoding="utf-8")
    (rules_dir / "always.md").write_text("---\ndescription: unconditional\n---\n" + ("z" * 500), encoding="utf-8")
    _write_sized(repo / "AGENTS.md", 1000)

    res = preflight.check_context_bloat(repo, home_dir=home, strict=True)
    assert res.status == preflight.PASS
    assert [f["path"] for f in res.data["files"]] == ["AGENTS.md", ".claude/rules/always.md"]


def test_flowstate_hello_without_path_audits_retained_repo_path(isolated_flowstate_env, capsys):
    repo, _ = isolated_flowstate_env
    _write_sized(repo / "AGENTS.md", 17000)

    assert flowstate.main(["hello", "--repo", "bloated-scope", "--session", "Lead t3:l-repeat", "--path", str(repo)]) == 0
    capsys.readouterr()
    assert flowstate.main(["hello", "--repo", "bloated-scope", "--session", "Lead t3:l-repeat"]) == 0
    err = capsys.readouterr().err
    assert "context-bloat warning" in err and "AGENTS.md" in err


@pytest.mark.parametrize(
    ("name", "frontmatter"),
    [
        ("empty-list-comment.md", "---\npaths: [] # intentionally empty\n---\n"),
        ("malformed-unterminated.md", "---\npaths: [unterminated\n---\n"),
        ("null-paths.md", "---\npaths: null\n---\n"),
        ("empty-string.md", '---\npaths: ""\n---\n'),
        ("whitespace-list.md", '---\npaths: ["  "]\n---\n'),
        ("non-string-scope.md", "---\npaths: true\n---\n"),
        ("unclosed-frontmatter.md", "---\npaths:\n  - docs/**\n"),
        ("non-dict-frontmatter.md", "---\n- docs/**\n---\n"),
        ("invalid-date-metadata.md", "---\ndate: 2026-02-30\npaths:\n  - docs/**\n---\n"),
        ("mixed-list-non-string.md", "---\npaths: [docs/**, false]\n---\n"),
        ("misspelled-case-key.md", "---\nPaths:\n  - docs/**\n---\n"),
    ],
)
def test_invalid_or_empty_frontmatter_scope_fails_closed_as_always_loaded(isolated_dirs, name, frontmatter):
    repo, home = isolated_dirs
    rule = repo / ".claude" / "rules" / name
    rule.parent.mkdir(parents=True, exist_ok=True)
    rule.write_text(frontmatter + ("x" * (preflight.CONTEXT_BLOAT_WARN_FILE_BYTES + 512)), encoding="utf-8")

    res = preflight.check_context_bloat(repo, home_dir=home, strict=True)
    assert res.status == preflight.FAIL
    assert [f["path"] for f in res.data["files"]] == [f".claude/rules/{name}"]


@pytest.mark.parametrize(
    ("name", "frontmatter"),
    [
        ("zero-indent-list.md", "---\npaths:\n- docs/**\n---\n"),
        ("indented-list.md", "---\npaths:\n  - docs/**\n---\n"),
        ("inline-list.md", '---\npaths: ["docs/**"]\n---\n'),
        ("glob-string.md", '---\nglobs: "docs/**"\n---\n'),
    ],
)
def test_valid_yaml_frontmatter_scope_variants_excluded_from_budget(isolated_dirs, name, frontmatter):
    repo, home = isolated_dirs
    rule = repo / ".claude" / "rules" / name
    rule.parent.mkdir(parents=True, exist_ok=True)
    rule.write_text(frontmatter + ("x" * (preflight.CONTEXT_BLOAT_WARN_FILE_BYTES + 512)), encoding="utf-8")

    res = preflight.check_context_bloat(repo, home_dir=home, strict=True)
    assert res.status == preflight.PASS
    assert res.data["files"] == []


def test_missing_pyyaml_fails_closed_as_always_loaded(isolated_dirs, monkeypatch):
    repo, home = isolated_dirs
    rule = repo / ".claude" / "rules" / "scoped.md"
    rule.parent.mkdir(parents=True, exist_ok=True)
    rule.write_text("---\npaths:\n- docs/**\n---\n" + ("x" * (preflight.CONTEXT_BLOAT_WARN_FILE_BYTES + 512)), encoding="utf-8")
    monkeypatch.setattr(preflight, "yaml", None)

    res = preflight.check_context_bloat(repo, home_dir=home, strict=True)
    assert res.status == preflight.FAIL
    assert [f["path"] for f in res.data["files"]] == [".claude/rules/scoped.md"]


def test_symlinked_parent_rules_dir_skipped_before_walk(isolated_dirs, tmp_path: Path, monkeypatch):
    repo, home = isolated_dirs
    outside = tmp_path / "outside-claude"
    _write_sized(outside / "rules" / "secret.md", 50000)
    os.symlink(outside, repo / ".claude", target_is_directory=True)
    walked: list[str] = []
    monkeypatch.setattr(preflight.os, "walk", lambda p, **kw: walked.append(p) or iter(()))

    res = preflight.check_context_bloat(repo, home_dir=home)
    assert res.status == preflight.PASS and res.data["files"] == []
    assert walked == []
    assert any(item["path"] == ".claude/rules" for item in res.data["skipped_symlinks"])


def test_nested_junction_rule_dir_pruned_before_descent(isolated_dirs, tmp_path: Path):
    repo, home = isolated_dirs
    outside = tmp_path / "outside-junction"
    _write_sized(outside / "secret.md", 50000)
    rules = repo / ".claude" / "rules"
    rules.mkdir(parents=True)
    nested = rules / "linked"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(nested), str(outside)], check=True, capture_output=True)
    else:
        os.symlink(outside, nested, target_is_directory=True)

    res = preflight.check_context_bloat(repo, home_dir=home)
    assert res.status == preflight.PASS and res.data["files"] == []
    assert any(item["path"] == ".claude/rules/linked" for item in res.data["skipped_symlinks"])


def test_in_root_junction_pruned_without_path_is_junction(isolated_dirs, monkeypatch):
    repo, home = isolated_dirs
    target = repo / "extra-rules"
    _write_sized(target / "rule.md", 50000)
    nested = repo / ".claude" / "rules" / "linked"
    nested.parent.mkdir(parents=True)
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(nested), str(target)], check=True, capture_output=True)
    else:
        os.symlink(target, nested, target_is_directory=True)
    monkeypatch.setattr(Path, "is_junction", None, raising=False)
    res = preflight.check_context_bloat(repo, home_dir=home)
    assert res.status == preflight.PASS and res.data["files"] == []
    assert any(item["path"] == ".claude/rules/linked" for item in res.data["skipped_symlinks"])

