"""Exercise the controlled rebase against disposable, offline Git histories."""
import json
import subprocess
import sys

import pytest

from test_verdict import HERE, commit, git, history, isolated, make_repo, record_pass, run_cli
import verdict

BOUND = {"verdict": {"required": True, "bind_base": True}}


@pytest.fixture
def reviewed_branch(tmp_path):
    root = make_repo(tmp_path, testing_json=BOUND)
    assert record_pass(root) == 0
    return root, git(root, "rev-parse", "HEAD"), git(root, "rev-parse", "main")


def advance(root, files):
    git(root, "checkout", "-q", "main")
    commit(root, files, "upstream")
    git(root, "checkout", "-q", "feat")


def rebase(root):
    return subprocess.run(
        [sys.executable, str(HERE / "verdict_rebase.py"), "--repo", str(root), "--base", "main", "--branch", "feat"],
        capture_output=True, text=True, timeout=30,
    )


def test_carry_binds_original_reviewer_to_new_head(tmp_path, reviewed_branch):
    root, reviewed, old_base = reviewed_branch
    advance(root, {"other.py": "upstream = True\n"})
    result = rebase(root)
    assert result.returncode == 0, result.stdout + result.stderr
    assert run_cli(root, "check") == 0
    original, carried = history(tmp_path)
    assert (original["head"], original["base"]) == (reviewed, old_base)
    assert (carried["head"], carried["base"]) == (git(root, "rev-parse", "HEAD"), git(root, "rev-parse", "main"))
    assert (carried["by"], carried["carried_from"], carried["key"]) == ("reviewer", reviewed, original["key"])
    assert verdict.review_count(root) == 1


@pytest.mark.parametrize(("upstream", "status", "message"), [
    ("prefix\nline1\nline2\nline3\nline4\nline5\nline6\nline7\nline8\n", 10, "patch bytes changed"),
    ("line1\nline2\nline3\nline4\nconflicting\nline6\nline7\nline8\n", 1, "CONFLICT"),
])
def test_rebase_refuses_changed_patch_or_conflict(tmp_path, reviewed_branch, upstream, status, message):
    root, _, _ = reviewed_branch
    before = history(tmp_path)
    advance(root, {"lib.py": upstream})
    result = rebase(root)
    assert result.returncode == status, result.stdout + result.stderr
    assert message in result.stdout + result.stderr
    assert history(tmp_path) == before


def test_a_manual_rebase_cannot_receive_a_carry(tmp_path, reviewed_branch):
    root, _, _ = reviewed_branch
    advance(root, {"other.py": "upstream = True\n"})
    git(root, "rebase", "main")
    result = rebase(root)
    assert result.returncode == 10, result.stdout + result.stderr
    assert "review does not match" in result.stdout + result.stderr
    assert len(history(tmp_path)) == 1


def test_rebase_refuses_a_pass_missing_from_history(tmp_path, reviewed_branch):
    root, _, _ = reviewed_branch
    log = tmp_path / "land-home" / "reviews.jsonl"
    log.write_text("", encoding="utf-8")
    advance(root, {"other.py": "upstream = True\n"})
    result = rebase(root)
    assert result.returncode == 10, result.stdout + result.stderr
    assert "no source PASS" in result.stdout + result.stderr
    assert log.read_text(encoding="utf-8") == ""


def test_carried_pass_cannot_be_reused_at_a_third_base(tmp_path, reviewed_branch):
    root, _, _ = reviewed_branch
    advance(root, {"other.py": "upstream = True\n"})
    assert rebase(root).returncode == 0
    advance(root, {".testing.json": '{"verdict": {"required": true}}'})
    result = rebase(root)
    assert result.returncode == 10
    assert "cannot chain carries" in result.stderr
    assert run_cli(root, "check") == 1
    assert len(history(tmp_path)) == 2


def test_check_requires_the_original_review_history(tmp_path, reviewed_branch, capsys):
    root, _, _ = reviewed_branch
    advance(root, {"other.py": "upstream = True\n"})
    assert rebase(root).returncode == 0
    capsys.readouterr()
    _, carried = history(tmp_path)
    (tmp_path / "land-home" / "reviews.jsonl").write_text(json.dumps(carried) + "\n", encoding="utf-8")

    assert run_cli(root, "check") == 1
    assert "review history" in capsys.readouterr().out


def test_carried_pass_is_bound_to_its_worktree(tmp_path, reviewed_branch, capsys):
    root, _, _ = reviewed_branch
    advance(root, {"other.py": "upstream = True\n"})
    git(root, "checkout", "-q", "main")
    linked = tmp_path / "linked"
    moved = tmp_path / "moved"
    git(root, "worktree", "add", "-q", str(linked), "feat")
    assert record_pass(linked) == 0
    assert rebase(linked).returncode == 0
    git(root, "worktree", "move", str(linked), str(moved))
    capsys.readouterr()

    assert run_cli(moved, "check") == 1
    assert "checkout" in capsys.readouterr().out
