"""Verify the global ignore file, the excludesfile guard and the optional repo template."""

import subprocess

from test_install_portable import ROOT, git, home, installed, repo, run_install


def configured(home):
    result = subprocess.run(["git", "config", "--file", str(home / ".gitconfig"), "--get", "core.excludesfile"],
                            capture_output=True, text=True, encoding="utf-8")
    return result.stdout.strip()


def test_install_writes_global_ignore_and_points_git_at_it(home, repo):
    installed(home)
    ours = home / ".flowstate/gitignore"
    lines = ours.read_text(encoding="utf-8").splitlines()
    assert {".claude/worktrees/", ".claude/scratch/", ".claude/wake-home/"} <= {line.removeprefix("**/") for line in lines}
    assert configured(home) == ours.as_posix()


def test_install_never_replaces_an_existing_excludesfile(home, repo):
    theirs = home / "mine.ignore"
    theirs.write_text("*.mine\n", encoding="utf-8")
    subprocess.run(["git", "config", "--file", str(home / ".gitconfig"), "core.excludesfile", str(theirs)], check=True)
    out = installed(home)
    assert configured(home) == str(theirs)
    assert (home / ".flowstate/gitignore").is_file()
    assert "excludesfile" in out and str(home / ".flowstate/gitignore") in out


def test_check_reports_gitignore_state_and_install_is_idempotent(home, repo):
    assert "FIX gitignore" in run_install(home, "--check").stdout
    installed(home)
    before = (home / ".flowstate/gitignore").read_bytes(), (home / ".gitconfig").read_bytes()
    out = installed(home)
    assert ((home / ".flowstate/gitignore").read_bytes(), (home / ".gitconfig").read_bytes()) == before
    assert "OK  gitignore" in run_install(home, "--check").stdout
    assert "FIX gitignore" not in out


def test_template_flag_creates_gitignore_only_when_asked(home, repo, tmp_path):
    target = tmp_path / "project"
    target.mkdir()
    installed(home)
    assert not (target / ".gitignore").exists()
    installed(home, "--gitignore-template", str(target))
    wanted = (ROOT / "templates/gitignore").read_text(encoding="utf-8")
    assert (target / ".gitignore").read_text(encoding="utf-8") == wanted


def test_template_flag_appends_only_missing_lines_and_keeps_existing(home, repo, tmp_path):
    target = tmp_path / "project"
    target.mkdir()
    existing = "dist/\n.claude/worktrees/"  # no trailing newline, one template line already present
    (target / ".gitignore").write_text(existing, encoding="utf-8")
    installed(home, "--gitignore-template", str(target))
    first = (target / ".gitignore").read_text(encoding="utf-8")
    assert first.startswith(existing + "\n") and first.count(".claude/worktrees/") == 1
    assert ".claude/scratch/" in first
    installed(home, "--gitignore-template", str(target))
    assert (target / ".gitignore").read_text(encoding="utf-8") == first


def test_template_flag_rejects_a_missing_target(home, repo, tmp_path):
    result = run_install(home, "--gitignore-template", str(tmp_path / "absent"))
    assert result.returncode == 1 and "not a directory" in result.stderr
