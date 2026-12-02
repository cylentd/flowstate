"""The land path: a fast-forward to the local bare origin only with a current review PASS and QA
evidence for the exact diff."""
import subprocess
import sys

import pytest
from conftest import TOOLS, sh

CHANGE = 'def count_lines(text):\n    return len(text.splitlines())\n'


def tool(project, name, *args):
    work, env = project
    return subprocess.run([sys.executable, str(TOOLS / name), *args], cwd=work, env=env,
                          capture_output=True, text=True, encoding="utf-8")


def commit(project, name, text, message):
    work, env = project
    with open(work / name, "a", encoding="utf-8") as handle:
        handle.write(text)
    sh(work, env, "git", "add", name)
    sh(work, env, "git", "commit", "-q", "-m", message)


def review(project, verdict):
    done = tool(project, "verdict.py", "record", "--verdict", verdict, "--by", "reviewer", "--note", verdict)
    assert done.returncode == 0, done.stderr


def qa(project, result, *extra):
    return tool(project, "verdict.py", "qa", "--result", result, "--by", "qa", "--note", result, *extra)


def qa_with_evidence(project, result):
    done = qa(project, result, "--evidence", evidence_file(project, "$ python wordcount.py notes.txt\n3\n"))
    assert done.returncode == 0, done.stderr


def evidence_file(project, text):
    """A QA transcript saved outside the worktree, so the tree stays clean."""
    path = project[0].parent / "qa-evidence.txt"
    path.write_text(text, encoding="utf-8")
    return path


def origin_main(project):
    work, env = project
    return sh(work, env, "git", "ls-remote", "../origin.git", "refs/heads/main").split()[0]


@pytest.fixture()
def changed(project):
    """The feature branch with one commit on top of origin/main."""
    commit(project, "wordcount.py", "\n\n" + CHANGE, "Add count_lines")
    return project


def test_land_refuses_a_branch_with_no_verdict(changed):
    before = origin_main(changed)
    landed = tool(changed, "land.py")
    assert landed.returncode == 1
    assert "no review verdict exists for this exact diff" in landed.stdout
    assert origin_main(changed) == before


def test_land_refuses_when_a_fail_follows_a_pass(changed):
    review(changed, "pass")
    review(changed, "fail")
    landed = tool(changed, "land.py")
    assert landed.returncode == 1
    assert "verdict fail (reviewer: fail)" in landed.stdout


def test_land_refuses_a_pass_made_stale_by_a_new_commit(changed):
    review(changed, "pass")
    commit(changed, "wordcount.py", "# later\n", "Later edit")
    landed = tool(changed, "land.py")
    assert landed.returncode == 1
    assert "verdict stale: the last review covered" in landed.stdout


def move_base_and_rebase(project):
    """Land an unrelated commit on origin/main, then rebase the feature branch onto it."""
    work, env = project
    sh(work, env, "git", "checkout", "-q", "-b", "other", "origin/main")
    commit(project, "README.md", "More.\n", "Docs on main")
    sh(work, env, "git", "push", "-q", "origin", "other:main")
    sh(work, env, "git", "checkout", "-q", "feature")
    sh(work, env, "git", "fetch", "-q", "origin")
    sh(work, env, "git", "rebase", "-q", "origin/main")


def test_land_refuses_a_pass_made_stale_by_a_moved_base(changed):
    review(changed, "pass")
    move_base_and_rebase(changed)
    landed = tool(changed, "land.py")
    assert landed.returncode == 1
    assert "verdict stale: recorded on base" in landed.stdout


def test_land_refuses_qa_made_stale_by_a_moved_base_after_a_new_review(changed):
    review(changed, "pass")
    qa_with_evidence(changed, "pass")
    move_base_and_rebase(changed)
    review(changed, "pass")
    landed = tool(changed, "land.py")
    assert landed.returncode == 1
    assert "QA stale: recorded on base" in landed.stdout


def test_land_refuses_a_branch_behind_its_base(changed):
    work, env = changed
    sh(work, env, "git", "push", "-q", "origin", "feature:main")
    sh(work, env, "git", "reset", "-q", "--hard", "HEAD~1")
    commit(changed, "README.md", "Diverged.\n", "Diverge")
    landed = tool(changed, "land.py")
    assert landed.returncode == 1
    assert "not a fast-forward of origin/main" in landed.stdout


def test_land_refuses_a_review_pass_with_no_qa_evidence(changed):
    before = origin_main(changed)
    review(changed, "pass")
    landed = tool(changed, "land.py")
    assert landed.returncode == 1
    assert "no QA evidence exists for this exact diff" in landed.stdout
    assert origin_main(changed) == before


def test_land_refuses_when_qa_records_a_fail(changed):
    review(changed, "pass")
    qa_with_evidence(changed, "fail")
    landed = tool(changed, "land.py")
    assert landed.returncode == 1
    assert "QA fail (qa: fail)" in landed.stdout


def test_land_refuses_qa_made_stale_by_a_new_commit_even_after_a_new_review(changed):
    review(changed, "pass")
    qa_with_evidence(changed, "pass")
    commit(changed, "wordcount.py", "# later\n", "Later edit")
    review(changed, "pass")
    landed = tool(changed, "land.py")
    assert landed.returncode == 1
    assert "QA stale: the last QA covered" in landed.stdout


def test_a_qa_pass_without_an_evidence_file_is_refused(changed):
    done = qa(changed, "pass")
    assert done.returncode == 2
    assert "QA pass needs --evidence" in done.stderr


def test_a_qa_pass_with_an_empty_evidence_file_is_refused(changed):
    done = qa(changed, "pass", "--evidence", evidence_file(changed, " \n"))
    assert done.returncode == 2
    assert "evidence file is empty" in done.stderr


def test_qa_cannot_be_recorded_by_the_reviewer_role(changed):
    done = tool(changed, "verdict.py", "qa", "--result", "pass", "--by", "reviewer", "--note", "x")
    assert done.returncode == 2
    assert "invalid choice: 'reviewer'" in done.stderr


def test_land_accepts_not_runnable_qa_that_gives_a_reason(changed):
    work, env = changed
    review(changed, "pass")
    skipped = qa(changed, "not-runnable", "--note", "no product entry point changed")
    landed = tool(changed, "land.py")
    assert skipped.returncode == 0, skipped.stderr
    assert landed.returncode == 0, landed.stdout + landed.stderr
    assert "QA not-runnable (qa: no product entry point changed)" in landed.stdout
    assert origin_main(changed) == sh(work, env, "git", "rev-parse", "HEAD")


def test_land_refuses_when_a_check_command_fails(changed):
    review(changed, "pass")
    qa_with_evidence(changed, "pass")
    landed = tool(changed, "land.py", "--check", f"{sys.executable} -c \"raise SystemExit(3)\"")
    assert landed.returncode == 1
    assert "check failed (3)" in landed.stdout


def test_land_fast_forwards_origin_main_on_a_current_pass(changed):
    work, env = changed
    review(changed, "pass")
    qa_with_evidence(changed, "pass")
    landed = tool(changed, "land.py", "--check", f"{sys.executable} -m pytest -q -p no:cacheprovider test_wordcount.py")
    head = sh(work, env, "git", "rev-parse", "HEAD")
    assert landed.returncode == 0, landed.stdout + landed.stderr
    assert landed.stdout.strip().endswith(f"landed {head[:12]} on origin/main")
    assert origin_main(changed) == head
