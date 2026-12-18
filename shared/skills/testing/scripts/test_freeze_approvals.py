"""Tests for freeze.py's opt-in approvals: a Test-Reapproved trailer needs a token Owner typed."""
import hashlib
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import freeze  # noqa: E402
import freeze_approvals  # noqa: E402
from test_freeze import TEST_A, check, commit, edit, freeze_base, git, init  # noqa: E402

OPT_IN = json.dumps({"freeze": {"approvals": True}})
TOKEN_HEX_LEN = 12  # the length the task names; a typed token must stay short enough to type
ONE = "tests/test_a.py::test_one"
TWO = "tests/test_a.py::test_two"
LOOSEN_ONE = ("assert double(2) == 4", "assert double(2) == 5")
ADD_ASSERT = ("assert double(2) == 4", "assert double(2) == 4\n    assert double(3) == 6")
SHRINK_KEY = "tests/test_a.py::EXPECTED"
LOWER_EXPECTED = ('EXPECTED = {"a": 1, "b": 2}', 'EXPECTED = {"a": 1}')
SETUP_TWO =("def test_two():\n", "def test_two():\n    spare = 3\n")


def make_repo(tmp_path, config):
    files = {"app.py": "x = 1\n", "tests/test_a.py": TEST_A}
    if config is not None:
        files[".testing.json"] = config
    return freeze_base(init(tmp_path, files))


@pytest.fixture
def home(tmp_path, monkeypatch):
    path = tmp_path / "land-home"
    path.mkdir()
    monkeypatch.setenv("AGENT_LAND_HOME", str(path))
    return path


@pytest.fixture
def repo(tmp_path, home):
    return make_repo(tmp_path, OPT_IN)


def expected_token(repo, keys):
    """Worked out from the spec: sha256 of the origin URL, then the sorted `key=old>new` hash lines, first 12 hex."""
    heads = freeze.collect_tree(str(repo), freeze.load_json(repo))
    olds = json.loads(git(repo, "show", "base:tests/.frozen.json").stdout)["entries"]
    url = git(repo, "config", "--get", "remote.origin.url", check=False).stdout.strip()
    text = url + "\n" + "\n".join(f"{k}={olds[k]}>{heads.get(k, '')}" for k in sorted(keys))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:TOKEN_HEX_LEN]


def approve(home, token):
    with open(home / "approvals.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"time": "2026-10-30T00:00:00Z", "token": token}) + "\n")


def reapprove(repo, old, new, key, path="tests/test_a.py"):
    edit(repo, old, new, f"change {key}\n\nTest-Reapproved: {key} agreed", path)


def test_without_the_opt_in_a_reapproved_trailer_passes_as_before(tmp_path, home):
    r = make_repo(tmp_path, None)
    reapprove(r, *LOOSEN_ONE, ONE)
    code, lines = check(r)
    assert code == 0, lines


def test_with_the_opt_in_a_trailer_alone_fails_and_prints_the_line_to_type(repo):
    reapprove(repo, *LOOSEN_ONE, ONE)
    code, lines = check(repo)
    assert code == 1
    assert f"reapprove {expected_token(repo, [ONE])}" in "\n".join(lines)


def test_with_the_opt_in_a_logged_token_for_that_change_passes(repo, home):
    reapprove(repo, *LOOSEN_ONE, ONE)
    approve(home, expected_token(repo, [ONE]))
    code, lines = check(repo)
    assert code == 0, lines


def test_a_token_logged_for_another_change_does_not_pass(repo, home):
    reapprove(repo, *LOOSEN_ONE, ONE)
    approve(home, expected_token(repo, [ONE]))
    reapprove(repo, "assert double(2) == 5", "assert double(2) == 6", ONE)
    code, lines = check(repo)
    assert code == 1
    assert f"reapprove {expected_token(repo, [ONE])}" in "\n".join(lines)


def test_the_token_covers_the_whole_set_of_changed_entries(repo, home):
    reapprove(repo, *LOOSEN_ONE, ONE)
    reapprove(repo, 'assert EXPECTED["b"] == 2', 'assert EXPECTED["b"] == 3', TWO)
    approve(home, expected_token(repo, [ONE]))
    code, lines = check(repo)
    assert code == 1
    assert f"reapprove {expected_token(repo, [ONE, TWO])}" in "\n".join(lines)


def test_a_branch_cannot_switch_the_opt_in_off(repo):
    commit(repo, {".testing.json": "{}"}, "drop the opt-in")
    reapprove(repo, *LOOSEN_ONE, ONE)
    code, lines = check(repo)
    assert code == 1, lines


def test_with_the_opt_in_an_edit_with_no_trailer_still_fails_on_the_trailer(repo, home):
    edit(repo, *LOOSEN_ONE)
    approve(home, expected_token(repo, [ONE]))
    code, lines = check(repo)
    assert code == 1
    assert f"Test-Reapproved: {ONE} <reason>" in "\n".join(lines)


@pytest.mark.parametrize("approvals", [False, True])
def test_freeze_hint_shows_reviewer_guidance_only_when_approvals_are_off(tmp_path, home, approvals):
    repo = make_repo(tmp_path, json.dumps({"freeze": {"approvals": approvals}}))
    edit(repo, *LOOSEN_ONE)

    code, lines = check(repo)
    hint = "\n".join(lines)

    assert code == 1
    assert ("a reviewer can confirm (a) no assertion changed or (b)" in hint) is (not approvals)
    assert (f"Test-Reapproved: {ONE} <a or b, and the approval it follows>" in hint) is (not approvals)
    assert f"Test-Tightened: {ONE} <what got stricter>" in hint


def tighten(repo, old, new, key, path="tests/test_a.py"):
    edit(repo, old, new, f"tighten {key}\n\nTest-Tightened: {key} stricter", path)


def test_a_non_assertion_edit_needs_the_token_like_any_other(repo):
    reapprove(repo, *SETUP_TWO, TWO)
    code, lines = check(repo)
    assert code == 1
    assert f"reapprove {expected_token(repo, [TWO])}" in "\n".join(lines)


def test_with_the_opt_in_a_tightened_trailer_alone_fails_and_prints_the_line_to_type(repo):
    tighten(repo, *ADD_ASSERT, ONE)
    code, lines = check(repo)
    assert code == 1
    assert f"reapprove {expected_token(repo, [ONE])}" in "\n".join(lines)


def test_with_the_opt_in_a_tightened_trailer_passes_with_the_token(repo, home):
    tighten(repo, *ADD_ASSERT, ONE)
    approve(home, expected_token(repo, [ONE]))
    code, lines = check(repo)
    assert code == 0, lines


def test_a_loosened_assert_under_a_tightened_trailer_fails_with_the_opt_in(repo):
    tighten(repo, *LOOSEN_ONE, ONE)
    code, lines = check(repo)
    assert code == 1


def test_a_deleted_assert_under_a_tightened_trailer_fails_with_the_opt_in(repo):
    tighten(repo, 'def test_two():\n    assert EXPECTED["b"] == 2\n', "def test_two():\n    pass\n", TWO)
    code, lines = check(repo)
    assert code == 1


def test_without_the_opt_in_a_tightened_trailer_passes_as_before(tmp_path, home):
    r = make_repo(tmp_path, None)
    tighten(r, *ADD_ASSERT, ONE)
    code, lines = check(r)
    assert code == 0, lines


def test_a_token_logged_on_another_repo_does_not_pass_here(repo, home):
    reapprove(repo, *LOOSEN_ONE, ONE)
    approve(home, expected_token(repo, [ONE]))
    git(repo, "remote", "add", "origin", "https://example.com/other/repo.git")
    code, lines = check(repo)
    assert code == 1
    assert f"reapprove {expected_token(repo, [ONE])}" in "\n".join(lines)


def test_the_token_changes_with_the_old_hash_of_the_entry():
    heads = {ONE: "new"}
    assert (freeze_approvals.token_for([ONE], {ONE: "old1"}, heads, "u")
            != freeze_approvals.token_for([ONE], {ONE: "old2"}, heads, "u"))


def test_a_branch_cannot_add_a_shrink_entry_to_lower_a_value_under_the_opt_in(repo):
    commit(repo, {".testing.json": json.dumps({"freeze": {"approvals": True, "shrink": [SHRINK_KEY]}})})
    edit(repo, *LOWER_EXPECTED)
    code, lines = check(repo)
    assert code == 1, lines


def test_a_shrink_entry_in_the_fork_points_config_still_lowers_a_value_under_the_opt_in(tmp_path, home):
    r = make_repo(tmp_path, json.dumps({"freeze": {"approvals": True, "shrink": [SHRINK_KEY]}}))
    edit(r, *LOWER_EXPECTED)
    code, lines = check(r)
    assert code == 0, lines


def test_a_line_that_is_not_utf8_is_skipped_and_later_tokens_still_count(repo, home):
    reapprove(repo, *LOOSEN_ONE, ONE)
    (home / "approvals.jsonl").write_bytes(b'{"token": "\xff\xfe"}\n')
    approve(home, expected_token(repo, [ONE]))
    code, lines = check(repo)
    assert code == 0, lines


def test_a_log_of_only_non_utf8_bytes_counts_as_no_tokens(home):
    (home / "approvals.jsonl").write_bytes(b"\xff\xfe\x00\n\x80\n")
    assert freeze_approvals.logged_tokens() == set()


