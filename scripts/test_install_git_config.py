"""Verify installed Git config syntax and main-revision alias execution."""

from test_install_portable import git, home, installed, repo


def test_git_config_aliases_preserve_double_quotes_round_trip(home, repo):
    installed(home)
    got = git(repo, "config", "--file", str(home / ".gitconfig"), "--get", "alias.land")
    assert '"$t"' in got and '"$@"' in got and f"--git-dir='{(repo / '.git').as_posix()}'" in got


def test_installed_timelog_alias_uses_main_and_preserves_arguments(home, repo):
    script = repo / "scripts/timelog.py"
    script.parent.mkdir()
    script.write_text("import sys\nprint(repr(sys.argv[1:]))\n", encoding="utf-8")
    git(repo, "add", "--", "scripts/timelog.py")
    tree = git(repo, "write-tree")
    commit = git(repo, "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                 "-c", "commit.gpgsign=false", "commit-tree", tree, "-m", "alias fixture")
    git(repo, "update-ref", "refs/heads/main", commit)
    script.write_text("raise SystemExit('working tree copy')\n", encoding="utf-8")
    installed(home)
    assert git(repo, "timelog", "two words", "literal & argument") == "['two words', 'literal & argument']"
