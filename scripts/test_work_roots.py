"""work.ps1 lists open branches from every root it is given, and a linked repo only once."""
import os
import subprocess
from pathlib import Path

from powershell_fixture import POWERSHELL

SCRIPT = Path(__file__).with_name("work.ps1")
GIT = ["git", "-c", "core.hooksPath=", "-c", "user.name=t", "-c", "user.email=t@example.com"]


def git(repo, *args):
    subprocess.run([*GIT, "-C", str(repo), *args], check=True, capture_output=True)


def make_repo(root, name, branch):
    repo = root / name
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "commit", "-q", "--allow-empty", "-m", "base")
    git(repo, "checkout", "-q", "-b", branch)
    git(repo, "commit", "-q", "--allow-empty", "-m", "work")
    git(repo, "checkout", "-q", "main")
    return repo


def run_work(*roots):
    quoted = ",".join(f"'{r}'" for r in roots)
    r = subprocess.run(
        [POWERSHELL, "-NoProfile", "-Command", f"& '{SCRIPT}' -Root {quoted} -All"],
        capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_lists_branches_from_both_roots(tmp_path):
    make_repo(tmp_path / "Github", "alpha", "feat-a")
    make_repo(tmp_path / "Projects", "beta", "feat-b")
    out = run_work(tmp_path / "Github", tmp_path / "Projects")
    assert "feat-a" in out
    assert "feat-b" in out
    assert "ready: 2" in out


def test_a_link_to_a_listed_repo_is_not_listed_twice(tmp_path):
    github = tmp_path / "Github"
    github.mkdir()
    real = make_repo(tmp_path / "Projects", "beta", "feat-b")
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(github / "beta-link"), str(real)],
                       check=True, capture_output=True)
    else:
        (github / "beta-link").symlink_to(real, target_is_directory=True)
    out = run_work(github, tmp_path / "Projects")
    assert out.count("feat-b") == 1
    assert "beta-link" not in out
    assert "ready: 1" in out


def test_pair_repo_is_found_under_the_other_root(tmp_path):
    producer = make_repo(tmp_path / "Github", "producer", "feat")
    consumer = make_repo(tmp_path / "Projects", "consumer", "feat")
    git(consumer, "config", "branch.feat.description", "pairs producer:feat, lands after it")
    out = run_work(tmp_path / "Github", tmp_path / "Projects")
    assert "waits on" in out
    assert "waits: 1" in out
    assert producer.name in out


def test_a_repo_with_neither_main_nor_master_is_skipped(tmp_path):
    make_repo(tmp_path / "Projects", "beta", "feat-b")
    archive = tmp_path / "Projects" / "archive"
    archive.mkdir()
    git(archive, "init", "-q", "-b", "spike")
    git(archive, "commit", "-q", "--allow-empty", "-m", "base")
    out = run_work(tmp_path / "Projects")
    assert "feat-b" in out
    assert "archive" not in out
    assert "ready: 1" in out


def test_a_link_with_a_relative_target_is_not_listed_twice(tmp_path):
    github = tmp_path / "Github"
    github.mkdir()
    make_repo(tmp_path / "Projects", "beta", "feat-b")
    link = github / "beta-link"
    link.symlink_to(Path("..") / "Projects" / "beta", target_is_directory=True)
    assert link.is_symlink()
    out = run_work(github, tmp_path / "Projects")
    assert out.count("feat-b") == 1
    assert "beta-link" not in out
    assert "ready: 1" in out


def test_a_pair_branch_that_does_not_exist_is_not_waited_on(tmp_path):
    # The consumer sits in the first root, so its pair repo has not been scanned yet when the
    # pair branch is looked up: the lookup's own result must decide, not a later git call's.
    consumer = make_repo(tmp_path / "Github", "consumer", "feat")
    make_repo(tmp_path / "Projects", "producer", "feat")
    git(consumer, "config", "branch.feat.description", "pairs producer:gone, lands after it")
    out = run_work(tmp_path / "Github", tmp_path / "Projects")
    assert "waits on" not in out
    assert "waits: 0" in out
    assert "ready: 2" in out


def test_one_root_still_works(tmp_path):
    make_repo(tmp_path / "Github", "alpha", "feat-a")
    out = run_work(tmp_path / "Github")
    assert "feat-a" in out
    assert "ready: 1" in out
