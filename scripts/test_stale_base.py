"""Tests for stale_base.py: the land-time guard against a stale-base squash replacing main.

Every case uses a throwaway repo; `origin/main` is a local ref made with update-ref, so
nothing touches a network. The clock is injected, never read.
"""
import os
import shutil
import subprocess
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stale_base  # noqa: E402

BEFORE_ENFORCE = date(2026, 12, 6)
FROM_ENFORCE = date(2026, 12, 7)
OLD_LINES = [f"l{i}" for i in range(1, 11)]


def git(repo, *args):
    cmd = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
           "-c", "commit.gpgsign=false", "-c", f"core.hooksPath={repo}/nohooks", *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=True,
                          env=dict(os.environ, GIT_EDITOR="true")).stdout.strip()


def write(repo, name, lines):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def commit(repo, msg):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)


@pytest.fixture(scope="module")
def repo_template(tmp_path_factory):
    """main has a.txt (l1..l10) and old.txt; feat is cut from it, then main moves on."""
    folder = tmp_path_factory.mktemp("stale-base-template")
    git(folder, "init", "-q", "--template=", "-b", "main")
    write(folder, "a.txt", OLD_LINES)
    write(folder, "old.txt", ["old"])
    commit(folder, "base")
    git(folder, "checkout", "-q", "-b", "feat")  # reflog's first entry is this cut point
    git(folder, "checkout", "-q", "main")
    write(folder, "a.txt", OLD_LINES[:5] + ["main1", "main2"] + OLD_LINES[5:])
    write(folder, "job.txt", ["job"])
    commit(folder, "main moves on")
    git(folder, "update-ref", "refs/remotes/origin/main", "main")  # as a fetch would
    git(folder, "checkout", "-q", "feat")
    return folder


@pytest.fixture
def repo(repo_template, tmp_path):
    return shutil.copytree(repo_template, tmp_path, dirs_exist_ok=True)


def branch_edit(repo):
    """The branch's own work: edit its line l9, written on the stale tree."""
    write(repo, "a.txt", OLD_LINES[:8] + ["l9-feat"] + OLD_LINES[9:])
    commit(repo, "feat work")


def stale_squash(repo, trailer=""):
    """d8b0e57: soft-reset a stale branch onto origin/main, so the tree stays stale."""
    git(repo, "reset", "-q", "--soft", "origin/main")
    msg = "squash" + (f"\n\nReplaces-Main: {trailer}" if trailer else "")
    commit(repo, msg)


def paths(result):
    return {f.path for f in result.findings}


# --- the rule -------------------------------------------------------------

def test_d8b0e57_replay_stale_squash_deleting_a_file_main_added_is_refused(repo):
    branch_edit(repo)
    stale_squash(repo)
    result = stale_base.check(repo)
    assert "job.txt" in paths(result)
    assert result.refused


def test_stale_squash_removing_lines_main_added_is_refused_with_their_numbers(repo):
    branch_edit(repo)
    stale_squash(repo)
    finding = {f.path: f for f in stale_base.check(repo).findings}["a.txt"]
    assert finding.lines == 2  # main1, main2
    assert (finding.first, finding.last) == (6, 7)  # their place in origin/main


def test_clean_rebase_that_keeps_main_lines_passes_even_when_squashed(repo):
    branch_edit(repo)
    git(repo, "rebase", "-q", "origin/main")
    git(repo, "reset", "-q", "--soft", "origin/main")
    commit(repo, "squash after rebase")
    result = stale_base.check(repo)
    assert result.findings == []
    assert not result.refused


def test_branch_editing_its_own_line_in_a_file_main_added_to_passes(repo):
    write(repo, "a.txt", OLD_LINES[:7] + ["l8-feat"] + OLD_LINES[8:])  # a few lines below main's
    commit(repo, "feat work")
    git(repo, "rebase", "-q", "origin/main")
    assert stale_base.check(repo).findings == []


def test_removing_lines_that_existed_at_the_cut_is_not_flagged(repo):
    branch_edit(repo)
    git(repo, "rm", "-q", "old.txt")
    commit(repo, "drop old")
    git(repo, "rebase", "-q", "origin/main")
    assert stale_base.check(repo).findings == []


def test_deliberately_removing_main_lines_after_a_rebase_passes(repo):
    git(repo, "rebase", "-q", "origin/main")  # the branch now sits on main: the cut point moved
    write(repo, "a.txt", OLD_LINES)  # drops main1, main2 on purpose, on top of current main
    commit(repo, "replace main")
    assert stale_base.check(repo).findings == []


MAIN_NEW = ["a", "b", "c", "d", "e", "main-new"]


def small_repo(tmp_path, main_lines, main_msg):
    """Reviewer probe shape: f.txt a..e, feat cut there, main commits main_lines; on feat."""
    git(tmp_path, "init", "-q", "--template=", "-b", "main")
    write(tmp_path, "f.txt", ["a", "b", "c", "d", "e"])
    commit(tmp_path, "base")
    git(tmp_path, "checkout", "-q", "-b", "feat")
    git(tmp_path, "checkout", "-q", "main")
    write(tmp_path, "f.txt", main_lines)
    commit(tmp_path, main_msg)
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "main")
    git(tmp_path, "checkout", "-q", "feat")
    return tmp_path


@pytest.fixture(scope="module")
def small_main_added_template(tmp_path_factory):
    folder = tmp_path_factory.mktemp("main-adds-line-template")
    return small_repo(folder, MAIN_NEW, "main adds a line")


@pytest.fixture
def small_main_added(small_main_added_template, tmp_path):
    return shutil.copytree(small_main_added_template, tmp_path, dirs_exist_ok=True)


def test_p1_rebase_with_a_resolved_conflict_passes(tmp_path):
    small_repo(tmp_path, ["a", "b-main", "c", "d", "e"], "main edits b")
    write(tmp_path, "f.txt", ["a", "b-feat", "c", "d", "e"])
    commit(tmp_path, "feat edits b")
    with pytest.raises(subprocess.CalledProcessError):  # the rebase stops on the conflict
        git(tmp_path, "rebase", "-q", "origin/main")
    write(tmp_path, "f.txt", ["a", "b-main-and-feat", "c", "d", "e"])
    git(tmp_path, "add", "f.txt")
    git(tmp_path, "-c", "core.editor=true", "rebase", "--continue")
    assert stale_base.check(tmp_path).findings == []


def test_p2_rebased_branch_editing_a_line_main_added_after_the_cut_passes(small_main_added):
    tmp_path = small_main_added
    write(tmp_path, "f.txt", ["a", "b", "c-feat", "d", "e"])
    commit(tmp_path, "feat edits c")
    git(tmp_path, "rebase", "-q", "origin/main")
    write(tmp_path, "f.txt", ["a", "b", "c-feat", "d", "e", "main-new-fixed"])
    commit(tmp_path, "fix main's typo")
    assert stale_base.check(tmp_path).findings == []


def test_p3_fresh_origin_main_with_an_unrebased_squash_is_still_refused(small_main_added):
    tmp_path = small_main_added
    write(tmp_path, "f.txt", ["a", "b", "c-feat", "d", "e"])
    commit(tmp_path, "feat edits c")
    stale_squash(tmp_path)
    result = stale_base.check(tmp_path)
    assert "f.txt" in paths(result)
    assert result.refused


@pytest.fixture(scope="module")
def stale_squash_template(small_main_added_template, tmp_path_factory):
    """Cut at base, main adds main-new, the branch squashes on a stale tree."""
    folder = tmp_path_factory.mktemp("stale-squash-template")
    shutil.copytree(small_main_added_template, folder, dirs_exist_ok=True)
    write(folder, "f.txt", ["a", "b", "c-feat", "d", "e"])
    commit(folder, "feat edits c")
    stale_squash(folder)
    return folder


@pytest.fixture
def small_stale_squash(stale_squash_template, tmp_path):
    return shutil.copytree(stale_squash_template, tmp_path, dirs_exist_ok=True)


def main_moves_again(repo):
    git(repo, "checkout", "-q", "main")
    write(repo, "g.txt", ["other"])
    commit(repo, "main moves again")
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    git(repo, "checkout", "-q", "feat")


def assert_drops_main_new(result):
    finding = {f.path: f for f in result.findings}["f.txt"]
    assert (finding.lines, finding.first, finding.last) == (1, 6, 6)  # main-new, still line 6
    assert result.refused


def test_p4_stale_squash_later_rebased_onto_a_moved_main_is_still_refused(small_stale_squash):
    t = small_stale_squash
    main_moves_again(t)
    git(t, "rebase", "-q", "origin/main")
    assert_drops_main_new(stale_base.check(t))


def test_p4b_stale_squash_moved_by_the_batch_rebase_onto_form_is_still_refused(small_stale_squash):
    t = small_stale_squash
    main_moves_again(t)
    git(t, "rebase", "-q", "--onto", "origin/main", "feat~1", "feat")  # testsched batch.py
    assert_drops_main_new(stale_base.check(t))


def test_p4c_stale_squash_after_a_no_op_rebase_onto_is_still_refused(small_stale_squash):
    t = small_stale_squash
    git(t, "rebase", "-q", "--onto", "origin/main", "feat~1", "feat")  # main has not moved
    assert_drops_main_new(stale_base.check(t))


def test_p5_stale_squash_reworded_by_a_second_reset_is_still_refused(small_stale_squash):
    t = small_stale_squash
    git(t, "reset", "-q", "--soft", "HEAD~1")  # this reset's own target is current: it hides nothing
    commit(t, "stale squash, reworded")
    assert_drops_main_new(stale_base.check(t))


@pytest.fixture
def stale_refresh(small_main_added):
    """Cut at base, main adds main-new; the branch refreshes with a hard reset onto origin/main."""
    git(small_main_added, "reset", "-q", "--hard", "origin/main")
    return small_main_added


def test_s6_hard_reset_refresh_then_an_edit_of_a_line_main_just_gained_passes(stale_refresh):
    t = stale_refresh
    write(t, "f.txt", ["a", "b", "c", "d", "e", "main-new-fixed"])
    commit(t, "fix main's typo")
    assert stale_base.check(t).findings == []


def test_s6b_hard_reset_refresh_then_deleting_a_line_main_gained_is_still_refused(stale_refresh):
    t = stale_refresh
    write(t, "f.txt", ["a", "b", "c", "d", "e"])  # a deliberate drop looks like a stale squash
    commit(t, "drop main-new")
    assert stale_base.check(t).refused


@pytest.mark.parametrize("replacement", ["", "a"])  # text the old tip already held, far from the hunk
def test_b5_hard_reset_refresh_then_replacing_main_line_with_text_the_old_tip_had_passes(
        stale_refresh, replacement):
    t = stale_refresh
    write(t, "f.txt", ["a", "b", "c", "d", "e", replacement])  # edits main-new in place; "a" is not
    # next to it, so git has one way to align the diff and the hunk is always read as an edit
    commit(t, "replace main's line")
    assert stale_base.check(t).findings == []


def test_limit3_stale_squash_that_also_edits_the_line_beside_main_lines_passes(small_main_added):
    """Known limit: the squash commit edits the hunk where main's line was hidden."""
    tmp_path = small_main_added
    write(tmp_path, "f.txt", ["a", "b", "c", "d", "e-feat"])  # e is beside main-new
    commit(tmp_path, "feat edits e")
    git(tmp_path, "reset", "-q", "--soft", "origin/main")
    write(tmp_path, "f.txt", ["a", "b", "c", "d", "e-squash"])  # new text in the hidden hunk
    commit(tmp_path, "squash that also edits e")
    assert stale_base.check(tmp_path).findings == []


def test_limit3_stale_squash_filling_the_hidden_hunk_with_old_tip_text_passes(small_main_added):
    """Known limit, pinned as current behaviour: the fill is a blank line the old tip already has."""
    tmp_path = small_main_added
    write(tmp_path, "f.txt", ["a", "", "c", "d", "e"])  # the old tip holds a blank line
    commit(tmp_path, "feat blanks b")
    git(tmp_path, "reset", "-q", "--soft", "origin/main")
    write(tmp_path, "f.txt", ["a", "", "c", "d", "e", ""])  # a blank where main-new was hidden
    commit(tmp_path, "squash that fills the hunk with a blank")
    assert stale_base.check(tmp_path).findings == []


def test_stale_squash_whose_dropped_lines_were_restored_later_passes(small_stale_squash):
    t = small_stale_squash
    write(t, "f.txt", ["a", "b", "c-feat", "d", "e", "main-new"])
    commit(t, "restore main-new")
    assert stale_base.check(t).findings == []


def test_a_finding_tracked_through_a_rebase_says_it_was_matched_by_patch(small_stale_squash):
    t = small_stale_squash
    main_moves_again(t)
    git(t, "rebase", "-q", "origin/main")
    text = stale_base.render(stale_base.check(t), FROM_ENFORCE)
    assert "reset to" in text and "by patch" in text


def test_a_rebase_after_an_earlier_reset_moves_the_cut_point_too(repo):
    branch_edit(repo)
    git(repo, "reset", "-q", "--soft", "HEAD~1")  # an unrelated reset, before the rebase
    commit(repo, "feat work again")
    git(repo, "rebase", "-q", "origin/main")
    write(repo, "a.txt", OLD_LINES[:5] + ["main1-fixed", "main2"] + OLD_LINES[5:])
    commit(repo, "fix main's line")
    assert stale_base.check(repo).findings == []


def test_branch_with_no_changes_passes(repo):
    git(repo, "reset", "-q", "--hard", "origin/main")
    assert stale_base.check(repo).findings == []


# --- the trailer ----------------------------------------------------------

def test_replaces_main_trailer_passes_and_says_it_needs_owners_recorded_yes(repo):
    branch_edit(repo)
    stale_squash(repo, trailer="drops job.txt, superseded by new runner")
    result = stale_base.check(repo)
    assert result.findings and not result.refused
    assert result.trailers == ["drops job.txt, superseded by new runner"]
    assert "Owner's recorded yes" in stale_base.render(result, BEFORE_ENFORCE)
    assert "Owner's recorded yes" in stale_base.render(result, FROM_ENFORCE)


def test_empty_replaces_main_trailer_does_not_pass(repo):
    branch_edit(repo)
    git(repo, "reset", "-q", "--soft", "origin/main")
    commit(repo, "squash\n\nReplaces-Main:")
    result = stale_base.check(repo)
    assert result.trailers == []
    assert result.refused


# --- the creation point ---------------------------------------------------

def test_creation_point_comes_from_the_reflog_and_is_reported(repo):
    branch_edit(repo)
    stale_squash(repo)
    result = stale_base.check(repo)
    assert result.point_source == "reflog"
    assert "reflog" in stale_base.render(result, FROM_ENFORCE)


def test_without_a_reflog_it_falls_back_to_merge_base_and_says_so(repo):
    branch_edit(repo)
    stale_squash(repo)
    git(repo, "reflog", "expire", "--expire=now", "--all")
    result = stale_base.check(repo)
    assert result.point_source == "merge-base"
    assert "merge-base" in stale_base.render(result, FROM_ENFORCE)


# --- warn, then enforce, on an injected clock -----------------------------

def run_main(repo, today, capsys):
    code = stale_base.main(["--repo", str(repo)], today=today)
    return code, capsys.readouterr().err


def test_enforce_date_is_2026_12_07():
    assert stale_base.ENFORCE_FROM == date(2026, 12, 7)


def test_before_the_enforce_date_a_refusal_is_a_warning_and_the_land_continues(repo, capsys):
    branch_edit(repo)
    stale_squash(repo)
    code, err = run_main(repo, BEFORE_ENFORCE, capsys)
    assert code == 0
    assert "WARNING" in err and "2026-12-07" in err
    assert "rebase onto origin/main" in err


def test_from_the_enforce_date_a_refusal_stops_the_land(repo, capsys):
    branch_edit(repo)
    stale_squash(repo)
    code, err = run_main(repo, FROM_ENFORCE, capsys)
    assert code == stale_base.EXIT_REFUSED != 0
    assert "WARNING" not in err
    assert "rebase onto origin/main" in err


@pytest.mark.parametrize("today", [BEFORE_ENFORCE, FROM_ENFORCE])
def test_a_clean_branch_is_silent_and_passes_on_both_sides_of_the_date(repo, capsys, today):
    git(repo, "reset", "-q", "--hard", "origin/main")
    assert run_main(repo, today, capsys) == (0, "")


@pytest.mark.parametrize("today", [BEFORE_ENFORCE, FROM_ENFORCE])
def test_trailer_passes_on_both_sides_of_the_date(repo, capsys, today):
    branch_edit(repo)
    stale_squash(repo, trailer="drops job.txt, superseded")
    code, err = run_main(repo, today, capsys)
    assert code == 0
    assert "Owner's recorded yes" in err


def test_the_clock_env_var_sets_today_when_none_is_injected(repo, monkeypatch, capsys):
    branch_edit(repo)
    stale_squash(repo)
    monkeypatch.setenv("STALE_BASE_TODAY", "2026-12-07")
    assert stale_base.main(["--repo", str(repo)]) == stale_base.EXIT_REFUSED


def test_missing_base_ref_fails_open_with_a_message(tmp_path, capsys):
    git(tmp_path, "init", "-q", "--template=", "-b", "main")
    write(tmp_path, "a.txt", ["x"])
    commit(tmp_path, "base")
    code, err = run_main(tmp_path, FROM_ENFORCE, capsys)
    assert code == 0
    assert "origin/main" in err
