"""readiness.py reports, read-only, what a repo or a root folder of repos lacks for agentic delivery."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import readiness  # noqa: E402
from readiness import check_repo, check_root, main  # noqa: E402


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def make_repo(path, files=None):
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.email", "t@example.com")
    git(path, "config", "user.name", "t")
    for rel, text in (files or {}).items():
        target = path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    if files:
        git(path, "add", "-A")
        git(path, "commit", "-q", "--no-verify", "-m", "init")
    return path


def ready_files():
    """Every file a ready non-UI repo carries, filled in."""
    files = {rel: f"# {rel}\n" for rel in readiness.scaffold_docs.DOCS}
    files["CLAUDE.md"] = "@AGENTS.md\n"
    files["AGENTS.md"] = "# demo\n\n## Testing\n\npytest\n"
    files[".testing.json"] = "{}\n"
    files["scripts/land.ps1"] = "# land\n"
    return files


def ready_repo(tmp_path, name="demo"):
    repo = make_repo(tmp_path / name, ready_files())
    git(repo, "remote", "add", "origin", "https://example.com/demo.git")
    return repo


def gaps(findings):
    return {f.check for f in findings if not f.ok}


@pytest.mark.parametrize("runner", ["scripts/land.py", "scripts/land.ps1"])
def test_a_ready_repo_has_no_gaps(tmp_path, runner):
    files = ready_files()
    files[runner] = files.pop("scripts/land.ps1")
    repo = make_repo(tmp_path / "demo", files)
    git(repo, "remote", "add", "origin", "https://example.com/demo.git")
    assert gaps(check_repo(repo, roots=[tmp_path])) == set()


def test_each_missing_piece_is_its_own_gap(tmp_path):
    repo = make_repo(tmp_path / "bare", {"README.md": "x\n"})
    found = gaps(check_repo(repo, roots=[tmp_path]))
    assert {"origin", "agents-md", "lifecycle-docs", "testing-config",
            "testing-section", "land-script"} <= found


def test_a_legacy_claude_md_is_named_with_the_move_hint(tmp_path):
    files = ready_files()
    files["CLAUDE.md"] = "# old instructions\n"
    repo = make_repo(tmp_path / "legacy", files)
    findings = [f for f in check_repo(repo, roots=[tmp_path]) if f.check == "agents-md"]
    assert len(findings) == 1 and not findings[0].ok
    assert "@AGENTS.md" in findings[0].fix


def test_tracked_css_turns_on_the_ui_documents(tmp_path):
    files = ready_files()
    files["web/site.css"] = "body{}\n"
    repo = make_repo(tmp_path / "ui", files)
    git(repo, "remote", "add", "origin", "https://example.com/ui.git")
    docs = [f for f in check_repo(repo, roots=[tmp_path]) if f.check == "lifecycle-docs"][0]
    assert not docs.ok
    assert "PRODUCT.md" in docs.detail and "DESIGN.md" in docs.detail


def test_a_repo_outside_every_root_cannot_auto_land(tmp_path):
    repo = ready_repo(tmp_path)
    found = gaps(check_repo(repo, roots=[tmp_path / "elsewhere"]))
    assert found == {"repo-root"}


def test_uncommitted_work_on_the_main_checkout_is_a_gap(tmp_path):
    repo = ready_repo(tmp_path)
    (repo / "stray.txt").write_text("x\n", encoding="utf-8")
    assert gaps(check_repo(repo, roots=[tmp_path])) == {"clean-main"}


def test_a_missing_ledger_entry_is_reported_but_is_not_a_gap(tmp_path, monkeypatch):
    repo = ready_repo(tmp_path)
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    (ledger / "ledger.json").write_text(json.dumps({"conductors": {}}), encoding="utf-8")
    monkeypatch.setenv("AGENT_CONDUCTOR_DIR", str(ledger))
    conductor = [f for f in check_repo(repo, roots=[tmp_path]) if f.check == "conductor"][0]
    assert conductor.ok and "no ledger entry" in conductor.detail


def test_a_root_lists_its_repos_and_flags_sibling_worktree_folders(tmp_path):
    root = tmp_path / "Projects"
    root.mkdir()
    (root / "AGENTS.md").write_text("stub\n", encoding="utf-8")
    ready_repo(root, "one")
    make_repo(root / "two", {"README.md": "x\n"})
    (root / "one-worktrees").mkdir()
    (root / "notes").mkdir()
    folder, repos = check_root(root)
    assert [r.name for r in repos] == ["one", "two"]
    assert gaps(folder) == {"stray-worktrees"}


def test_a_root_without_instructions_is_a_gap(tmp_path):
    root = tmp_path / "Projects"
    root.mkdir()
    folder, _ = check_root(root)
    assert "root-instructions" in gaps(folder)


def test_main_exits_1_on_a_gap_and_0_when_skipped(tmp_path, capsys):
    root = tmp_path / "Projects"
    root.mkdir()
    (root / "AGENTS.md").write_text("stub\n", encoding="utf-8")
    ready_repo(root, "one")
    make_repo(root / "two", {"README.md": "x\n"})
    assert main([str(root), "--roots", str(root)]) == 1
    out = capsys.readouterr().out
    assert "two" in out
    assert main([str(root), "--roots", str(root), "--skip", "two"]) == 0


def test_owner_is_read_from_https_and_ssh_urls():
    assert readiness.owner_of("https://github.com/Someone/Repo.git") == "someone"
    assert readiness.owner_of("git@github.com:someone/repo.git") == "someone"
    assert readiness.owner_of("C:/local/path") == ""


def test_a_clone_of_someone_elses_repo_is_information_only(tmp_path):
    repo = make_repo(tmp_path / "theirs", {"README.md": "x\n"})
    git(repo, "remote", "add", "origin", "https://github.com/other/theirs.git")
    findings = check_repo(repo, roots=[tmp_path], owner="me")
    assert [(f.check, f.ok) for f in findings] == [("third-party", True)]


def test_own_repos_are_still_checked_when_an_owner_is_given(tmp_path):
    repo = make_repo(tmp_path / "mine", {"README.md": "x\n"})
    git(repo, "remote", "add", "origin", "https://github.com/Me/mine.git")
    assert "agents-md" in gaps(check_repo(repo, roots=[tmp_path], owner="me"))


def test_a_linked_folder_under_a_root_is_not_audited_twice(tmp_path):
    root = tmp_path / "Projects"
    root.mkdir()
    real = ready_repo(tmp_path, "real")
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(real), str(root / "alias"))
    else:
        os.symlink(real, root / "alias", target_is_directory=True)
    _, repos = check_root(root)
    assert repos == []


def _root_with_a_clone(tmp_path):
    root = tmp_path / "Projects"
    root.mkdir()
    (root / "AGENTS.md").write_text("stub\n", encoding="utf-8")
    clone = make_repo(root / "theirs", {"README.md": "x\n"})
    git(clone, "remote", "add", "origin", "https://github.com/other/theirs.git")
    return root


def test_a_root_audit_passes_the_owner_down_to_each_repo(tmp_path, capsys):
    root = _root_with_a_clone(tmp_path)
    assert main([str(root), "--roots", str(root), "--owner", "me"]) == 0
    assert "GAP" not in capsys.readouterr().out


def test_a_single_clone_audited_alone_is_information_only(tmp_path, capsys):
    clone = _root_with_a_clone(tmp_path) / "theirs"
    assert main([str(clone), "--roots", str(clone.parent), "--owner", "me"]) == 0
    assert "third-party" in capsys.readouterr().out


def test_without_owner_flag_the_owner_comes_from_agent_config(tmp_path, monkeypatch, capsys):
    root = _root_with_a_clone(tmp_path)
    monkeypatch.setattr(readiness, "default_owner", lambda: "me")
    assert main([str(root), "--roots", str(root)]) == 0
    assert "third-party" in capsys.readouterr().out


def test_main_on_a_ready_repo_exits_0_and_on_no_folder_exits_2(tmp_path):
    repo = ready_repo(tmp_path)
    assert main([str(repo), "--roots", str(tmp_path), "--owner", "example"]) == 0
    assert main([str(tmp_path / "missing")]) == 2


def test_main_never_writes(tmp_path):
    repo = make_repo(tmp_path / "bare", {"README.md": "x\n"})
    before = sorted(p.relative_to(repo) for p in repo.rglob("*") if ".git" not in p.parts)
    main([str(repo), "--roots", str(tmp_path)])
    after = sorted(p.relative_to(repo) for p in repo.rglob("*") if ".git" not in p.parts)
    assert after == before
