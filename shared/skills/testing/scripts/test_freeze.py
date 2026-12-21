"""Tests for freeze.py: approved tests are frozen by hash; the land fails on an unapproved change."""
import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SCRIPT = os.path.join(HERE, "freeze.py")
GATE = os.path.join(HERE, "land_gate.py")

import freeze  # noqa: E402


TEST_A = '''"""Module docstring."""
import pytest

EXPECTED = {"a": 1, "b": 2}
CASES = [(1, 2), (2, 4), (3, 6)]


def double(x):
    return x * 2


def test_one():
    assert double(2) == 4


def test_two():
    assert EXPECTED["b"] == 2


@pytest.mark.parametrize("x,y", CASES)
def test_cases(x, y):
    assert double(x) == y


@pytest.mark.parametrize("x,y", [(5, 10), (6, 12)])
def test_inline(x, y):
    assert double(x) == y


class TestGroup:
    LIMIT = 3

    def helper(self):
        return 1

    def test_in_class(self):
        assert self.helper() == 1
'''


def git(repo, *args, check=True):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=check)


def write(repo, files):
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")


def commit(repo, files, message="change"):
    write(repo, files)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


def update(repo, *extra):
    return subprocess.run([sys.executable, SCRIPT, "--repo", str(repo), "--update", *extra],
                          capture_output=True, text=True, encoding="utf-8")


def init(tmp_path, files):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "base", "--template=")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    git(r, "config", "commit.gpgsign", "false")
    git(r, "config", "core.autocrlf", "false")
    nohooks = r / ".git" / "nohooks"
    nohooks.mkdir()
    git(r, "config", "core.hooksPath", ".git/nohooks")
    write(r, files)
    return r


def freeze_base(r):
    """Freeze the working tree, commit it as the base, and branch `feature` from it."""
    assert update(r).returncode == 0
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base")
    git(r, "checkout", "-q", "-b", "feature")
    return r


@pytest.fixture(scope="module")
def frozen_template(tmp_path_factory):
    root = tmp_path_factory.mktemp("freeze-base")
    return freeze_base(init(root, {"app.py": "x = 1\n", "tests/test_a.py": TEST_A}))


@pytest.fixture
def repo(frozen_template, tmp_path):
    return shutil.copytree(frozen_template, tmp_path / "repo")


def check(repo, base="base"):
    return freeze.gate_check(str(repo), base, freeze.load_json(repo))


def edit(repo, old, new, message="change", path="tests/test_a.py"):
    text = (repo / path).read_text(encoding="utf-8")
    assert old in text, old
    write(repo, {path: text.replace(old, new)})
    git(repo, "commit", "-q", "-m", message, "--", path)


# ---------------------------------------------------------------- what a change is


def test_a_clean_branch_passes(repo):
    commit(repo, {"app.py": "x = 2\n"})
    code, lines = check(repo)
    assert code == 0, lines


def test_an_edited_frozen_test_fails_and_names_the_fix(repo):
    edit(repo, "assert double(2) == 4", "assert double(2) == 5")
    code, lines = check(repo)
    out = "\n".join(lines)
    assert code == 1 and failing(lines) == {"tests/test_a.py::test_one"}
    assert "Test-Reapproved: tests/test_a.py::test_one <reason>" in out
    assert "Owner says yes" in out


def test_a_whitespace_or_comment_only_edit_passes(repo):
    edit(repo, "def test_one():\n    assert double(2) == 4\n",
         "def test_one():\n    # why four\n    assert double(2)  ==  4   # still four\n\n")
    code, lines = check(repo)
    assert code == 0, lines


def test_a_docstring_only_edit_passes(repo):
    edit(repo, '"""Module docstring."""', '"""A better module docstring."""')
    edit(repo, "def test_two():\n", 'def test_two():\n    """Reads the expected value."""\n')
    code, lines = check(repo)
    assert code == 0, lines


def test_an_expected_value_deleted_from_a_constant_fails_on_that_constant_only(repo):
    edit(repo, 'EXPECTED = {"a": 1, "b": 2}', 'EXPECTED = {"a": 1}')
    code, lines = check(repo)
    assert code == 1 and failing(lines) == {"tests/test_a.py::EXPECTED"}


def test_a_parametrize_case_removed_from_a_module_list_fails(repo):
    edit(repo, "CASES = [(1, 2), (2, 4), (3, 6)]", "CASES = [(1, 2)]")
    code, lines = check(repo)
    assert code == 1 and "tests/test_a.py::CASES" in "\n".join(lines)


def test_a_parametrize_case_removed_from_the_decorator_fails(repo):
    edit(repo, "[(5, 10), (6, 12)]", "[(5, 10)]")
    code, lines = check(repo)
    assert code == 1 and "tests/test_a.py::test_inline" in "\n".join(lines)


def test_an_edited_helper_fails_on_the_helper_not_its_callers(repo):
    edit(repo, "return x * 2", "return x + x if x else 0")
    code, lines = check(repo)
    assert code == 1 and failing(lines) == {"tests/test_a.py::double"}


def failing(lines):
    """The entry keys the gate listed as changed or deleted."""
    return {line.split()[-1] for line in lines if line.split()[:1] in (["changed"], ["deleted"])}


def test_a_class_method_is_its_own_entry_and_the_class_body_another(repo):
    edit(repo, "assert self.helper() == 1", "assert self.helper() >= 0")
    code, lines = check(repo)
    assert code == 1 and failing(lines) == {"tests/test_a.py::TestGroup::test_in_class"}
    edit(repo, "LIMIT = 3", "LIMIT = 30")
    code, lines = check(repo)
    assert failing(lines) == {"tests/test_a.py::TestGroup::test_in_class", "tests/test_a.py::TestGroup"}


def test_a_deleted_frozen_test_fails(repo):
    edit(repo, "def test_one():\n    assert double(2) == 4\n\n\n", "")
    code, lines = check(repo)
    out = "\n".join(lines)
    assert code == 1 and "tests/test_a.py::test_one" in out and "deleted" in out


def test_a_change_that_reached_main_outside_land_is_not_blamed_on_the_branch(repo):
    git(repo, "checkout", "-q", "base")
    edit(repo, "assert double(2) == 4", "assert double(2) == 5", "plain git land, .frozen.json not rewritten")
    git(repo, "checkout", "-q", "-B", "feature2")
    commit(repo, {"app.py": "x = 2\n"})
    code, lines = check(repo)
    assert code == 0, lines
    edit(repo, 'assert EXPECTED["b"] == 2', 'assert EXPECTED["b"] == 3')
    code, lines = check(repo)
    assert code == 1 and failing(lines) == {"tests/test_a.py::test_two"}


def test_a_deletion_that_reached_main_outside_land_is_not_blamed_on_the_branch(repo):
    git(repo, "checkout", "-q", "base")
    edit(repo, "def test_one():\n    assert double(2) == 4\n\n\n", "", "deleted outside land")
    git(repo, "checkout", "-q", "-B", "feature3")
    commit(repo, {"app.py": "x = 2\n"})
    code, lines = check(repo)
    assert code == 0, lines


def test_an_entry_added_to_the_base_after_the_manifest_requires_disclosure(repo):
    path = "tests/test_later.py"
    git(repo, "checkout", "-q", "base")
    commit(repo, {path: "def test_later():\n    assert 2 + 2 == 4\n"}, "new base test")
    git(repo, "checkout", "-q", "-b", "feature-later")
    edit(repo, "2 + 2 == 4", "2 + 2 > 0", path=path)
    code, lines = check(repo)
    assert code == 1 and failing(lines) == {f"{path}::test_later"}


def test_reverting_a_base_change_to_the_old_manifest_hash_requires_disclosure(repo):
    git(repo, "checkout", "-q", "base")
    edit(repo, "assert double(2) == 4", "assert double(3) == 6", "base tightens fixture")
    git(repo, "checkout", "-q", "-b", "feature-revert")
    edit(repo, "assert double(3) == 6", "assert double(2) == 4")
    code, lines = check(repo)
    assert code == 1 and failing(lines) == {"tests/test_a.py::test_one"}


def test_a_renamed_frozen_test_fails(repo):
    edit(repo, "def test_one():", "def test_one_renamed():")
    code, lines = check(repo)
    assert code == 1 and "tests/test_a.py::test_one" in "\n".join(lines)


def test_a_deleted_test_file_fails(repo):
    git(repo, "rm", "-q", "tests/test_a.py")
    git(repo, "commit", "-q", "-m", "drop")
    code, lines = check(repo)
    assert code == 1 and "tests/test_a.py::test_one" in "\n".join(lines)


def test_a_new_test_on_the_branch_passes(repo):
    commit(repo, {"tests/test_b.py": "def test_new():\n    assert 1 == 1\n"})
    edit(repo, "class TestGroup:", "def test_also_new():\n    assert 2 == 2\n\n\nclass TestGroup:")
    code, lines = check(repo)
    assert code == 0, lines


def test_no_frozen_file_at_the_base_passes(tmp_path):
    r = init(tmp_path, {"tests/test_a.py": TEST_A})
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base")
    git(r, "checkout", "-q", "-b", "feature")
    edit(r, "assert double(2) == 4", "assert double(2) == 5")
    code, lines = check(r)
    assert code == 0 and "nothing frozen" in "\n".join(lines)


def test_a_malformed_frozen_file_at_the_base_is_an_error(tmp_path):
    r = init(tmp_path, {"tests/test_a.py": TEST_A, freeze.FILE: "{not json"})
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "base")
    code, lines = check(r)
    assert code == 2


def test_an_unknown_base_is_an_error(repo):
    code, lines = check(repo, base="nope")
    assert code == 2


# ---------------------------------------------------------------- reapproval


def test_a_reapproval_passes_only_the_entry_it_names(repo):
    edit(repo, "assert double(2) == 4", "assert double(2) == 4.0")
    edit(repo, 'assert EXPECTED["b"] == 2', 'assert EXPECTED["b"] >= 2',
         "loosen\n\nTest-Reapproved: tests/test_a.py::test_one float is fine, Owner said yes\n")
    code, lines = check(repo)
    out = "\n".join(lines)
    assert code == 1
    assert "tests/test_a.py::test_two" in out
    assert "Test-Reapproved: tests/test_a.py::test_one" not in out
    commit(repo, {"note.txt": "x\n"}, "more\n\nTest-Reapproved: tests/test_a.py::test_two range check, approved\n")
    code, lines = check(repo)
    out = "\n".join(lines)
    assert code == 0, lines
    assert "float is fine, Owner said yes" in out and "range check, approved" in out


def test_a_reapproval_without_a_reason_fails(repo):
    edit(repo, "assert double(2) == 4", "assert double(2) == 5",
         "change\n\nTest-Reapproved: tests/test_a.py::test_one\n")
    code, lines = check(repo)
    out = "\n".join(lines)
    assert code == 1 and "needs a reason" in out


def test_a_reapproval_must_start_the_line(repo):
    edit(repo, "assert double(2) == 4", "assert double(2) == 5",
         "see Test-Reapproved: tests/test_a.py::test_one because\n")
    assert check(repo)[0] == 1


def test_a_reapproval_for_a_prefix_of_the_key_does_not_count(repo):
    edit(repo, "assert double(2) == 4", "assert double(2) == 5",
         "change\n\nTest-Reapproved: tests/test_a.py::test_on e typo\n")
    assert check(repo)[0] == 1


def test_a_reapproval_on_the_base_does_not_count(repo):
    git(repo, "checkout", "-q", "base")
    git(repo, "commit", "-q", "--allow-empty", "-m", "old\n\nTest-Reapproved: tests/test_a.py::test_one stale")
    git(repo, "checkout", "-q", "-B", "feature2")
    edit(repo, "assert double(2) == 4", "assert double(2) == 5")
    assert check(repo)[0] == 1


def test_a_reapproval_lets_a_deleted_test_go(repo):
    edit(repo, "def test_one():\n    assert double(2) == 4\n\n\n", "",
         "drop\n\nTest-Reapproved: tests/test_a.py::test_one covered by test_two, Owner agreed\n")
    code, lines = check(repo)
    assert code == 0, lines


# ---------------------------------------------------------------- tightening


def test_a_tightening_passes_and_is_printed_with_its_reason(repo):
    edit(repo, "assert double(2) == 4", "assert double(2) == 4\n    assert double(3) == 6",
         "tighten\n\nTest-Tightened: tests/test_a.py::test_one also checks double(3)\n")
    code, lines = check(repo)
    out = "\n".join(lines)
    assert code == 0, lines
    assert "tightened  tests/test_a.py::test_one -- also checks double(3)" in out
    assert "1 tightened" in out


def test_a_tightening_cannot_let_a_deleted_test_go(repo):
    edit(repo, "def test_one():\n    assert double(2) == 4\n\n\n", "",
         "drop\n\nTest-Tightened: tests/test_a.py::test_one covered elsewhere\n")
    code, lines = check(repo)
    out = "\n".join(lines)
    assert code == 1
    assert "Test-Tightened cannot cover a deleted entry: tests/test_a.py::test_one" in out


def test_a_tightening_without_a_reason_fails(repo):
    edit(repo, "assert double(2) == 4", "assert double(2) == 4 and double(0) == 0",
         "tighten\n\nTest-Tightened: tests/test_a.py::test_one\n")
    code, lines = check(repo)
    out = "\n".join(lines)
    assert code == 1 and "Test-Tightened: tests/test_a.py::test_one needs a reason; ignored" in out


def test_the_fix_message_names_both_trailers(repo):
    edit(repo, "assert double(2) == 4", "assert double(2) == 5")
    out = "\n".join(check(repo)[1])
    assert "Test-Tightened: tests/test_a.py::test_one <what got stricter>" in out
    assert "Test-Reapproved: tests/test_a.py::test_one <reason>" in out
    assert "Test-Reapproved: tests/test_a.py::test_one <a or b, and the approval it follows>" in out
    assert "For weakening, loosening, skipping or deleting a check, add the trailer after Owner says yes." in out
    assert "With freeze.approvals: true, Owner's typed token is required." not in out


def test_the_fix_message_names_the_typed_token_when_approvals_are_on(tmp_path):
    cfg = json.dumps({"freeze": {"approvals": True}})
    r = freeze_base(init(tmp_path, {".testing.json": cfg, "tests/test_a.py": TEST_A}))
    edit(r, "assert double(2) == 4", "assert double(2) == 5")
    out = "\n".join(check(r)[1])
    assert "With freeze.approvals: true, Owner's typed token is required." in out


# ---------------------------------------------------------------- config: files, constants, JS


@pytest.fixture(scope="module")
def configured_template(tmp_path_factory):
    cfg = {"freeze": {"files": ["tests/golden/render.json"], "constants": ["tools/limits.py:MAX_LINES"]}}
    return freeze_base(init(tmp_path_factory.mktemp("freeze-configured"), {
        ".testing.json": json.dumps(cfg),
        "tests/test_a.py": TEST_A,
        "tests/golden/render.json": '{"digest": "<div>4</div>"}\n',
        "tools/limits.py": "MAX_LINES = 500\nOTHER = 1\n\ndef f():\n    return 1\n",
        "web/__tests__/nav.test.js": "test('nav', () => { expect(1).toBe(1); });\n",
    }))


@pytest.fixture
def configured(configured_template, tmp_path):
    return shutil.copytree(configured_template, tmp_path / "repo")


def test_a_golden_file_change_fails(configured):
    commit(configured, {"tests/golden/render.json": '{"digest": "<div>5</div>"}\n'})
    code, lines = check(configured)
    assert code == 1 and "tests/golden/render.json" in "\n".join(lines)


def test_a_named_constant_in_a_source_file_is_frozen_and_the_rest_is_not(configured):
    edit(configured, "OTHER = 1", "OTHER = 2", path="tools/limits.py")
    edit(configured, "return 1", "return 2", path="tools/limits.py")
    assert check(configured)[0] == 0
    edit(configured, "MAX_LINES = 500", "MAX_LINES = 600", path="tools/limits.py")
    code, lines = check(configured)
    assert code == 1 and "tools/limits.py::MAX_LINES" in "\n".join(lines)


def test_a_js_test_file_is_frozen_whole(configured):
    edit(configured, "toBe(1)", "toBe(2)", path="web/__tests__/nav.test.js")
    code, lines = check(configured)
    assert code == 1 and "web/__tests__/nav.test.js" in "\n".join(lines)


def test_a_golden_split_into_new_frozen_files_names_only_the_deleted_one(configured):
    """A file the branch adds to `files` is new, not missing at the fork (worker-app golden split, 2026-10-07)."""
    commit(configured, {
        ".testing.json": json.dumps({"freeze": {"files": ["tests/golden/digest.json"],
                                                "constants": ["tools/limits.py:MAX_LINES"]}}),
        "tests/golden/digest.json": '{"digest": "<div>4</div>"}\n',
    })
    git(configured, "rm", "-q", "tests/golden/render.json")
    git(configured, "commit", "-q", "-m", "split")
    code, lines = check(configured)
    assert code == 1, lines
    assert [ln.strip() for ln in lines if ln.strip().startswith("deleted")] == ["deleted  tests/golden/render.json"]


def test_a_missing_named_constant_is_an_error(configured):
    commit(configured, {".testing.json": json.dumps({"freeze": {"constants": ["tools/limits.py:NOPE"]}})})
    code, lines = check(configured)
    assert code == 2 and "NOPE" in "\n".join(lines)


def test_a_wrong_config_shape_is_an_error(repo):
    code, lines = freeze.gate_check(str(repo), "base", {"freeze": {"files": "tests/golden.json"}})
    assert code == 2


def test_paths_limits_what_is_frozen(tmp_path):
    cfg = {"freeze": {"paths": ["spec/**"]}}
    r = freeze_base(init(tmp_path, {".testing.json": json.dumps(cfg), "tests/test_a.py": TEST_A,
                                    "spec/test_s.py": "def test_s():\n    assert 1 == 1\n"}))
    edit(r, "assert double(2) == 4", "assert double(2) == 5")
    assert check(r)[0] == 0
    edit(r, "assert 1 == 1", "assert 1 == 2", path="spec/test_s.py")
    assert check(r)[0] == 1


# ---------------------------------------------------------------- shrink-only ratchets

BUDGETS = '''BACKLOG = {"a.js": 300, "b.js": {"f": 80, "g": 70}}
LIMIT = 10
FILES = ["x.py", "y.py"]
OTHER = 5
COMPUTED = len("abc")


def test_budget():
    assert LIMIT >= OTHER
'''


@pytest.fixture(scope="module")
def ratchet_template(tmp_path_factory):
    shrink = [f"tests/test_budgets.py::{n}" for n in ("BACKLOG", "LIMIT", "FILES", "COMPUTED")]
    root = tmp_path_factory.mktemp("freeze-ratchet")
    return freeze_base(init(root, {".testing.json": json.dumps({"freeze": {"shrink": shrink}}),
                                   "tests/test_budgets.py": BUDGETS}))


@pytest.fixture
def ratchet(ratchet_template, tmp_path):
    return shutil.copytree(ratchet_template, tmp_path / "repo")


def budget(repo, old, new, message="ratchet"):
    edit(repo, old, new, message, path="tests/test_budgets.py")
    return check(repo)


def test_a_lowered_number_passes_without_a_trailer(ratchet):
    code, lines = budget(ratchet, "LIMIT = 10", "LIMIT = 8")
    assert code == 0, lines
    assert "shrunk: tests/test_budgets.py::LIMIT" in "\n".join(lines)


def test_a_raised_number_fails(ratchet):
    code, lines = budget(ratchet, "LIMIT = 10", "LIMIT = 11")
    assert code == 1 and failing(lines) == {"tests/test_budgets.py::LIMIT"}


def test_a_removed_key_and_a_lowered_nested_value_pass(ratchet):
    code, lines = budget(ratchet, '{"a.js": 300, "b.js": {"f": 80, "g": 70}}', '{"b.js": {"f": 60}}')
    assert code == 0, lines
    assert "shrunk: tests/test_budgets.py::BACKLOG" in "\n".join(lines)


def test_an_added_key_fails(ratchet):
    code, lines = budget(ratchet, '"a.js": 300,', '"a.js": 300, "c.js": 1,')
    assert code == 1 and failing(lines) == {"tests/test_budgets.py::BACKLOG"}


def test_a_raised_nested_value_fails(ratchet):
    code, lines = budget(ratchet, '"g": 70', '"g": 71')
    assert code == 1 and failing(lines) == {"tests/test_budgets.py::BACKLOG"}


def test_a_list_that_drops_an_item_passes_and_one_that_adds_fails(ratchet):
    assert budget(ratchet, 'FILES = ["x.py", "y.py"]', 'FILES = ["y.py"]')[0] == 0
    code, lines = budget(ratchet, 'FILES = ["y.py"]', 'FILES = ["y.py", "z.py"]')
    assert code == 1 and failing(lines) == {"tests/test_budgets.py::FILES"}


def test_a_non_literal_change_fails(ratchet):
    code, lines = budget(ratchet, 'COMPUTED = len("abc")', 'COMPUTED = len("ab")')
    assert code == 1 and failing(lines) == {"tests/test_budgets.py::COMPUTED"}


def test_a_literal_turned_into_an_expression_fails(ratchet):
    code, lines = budget(ratchet, "LIMIT = 10", "LIMIT = 10 - 2")
    assert code == 1 and failing(lines) == {"tests/test_budgets.py::LIMIT"}


def test_a_constant_not_listed_in_shrink_still_needs_a_trailer(ratchet):
    code, lines = budget(ratchet, "OTHER = 5", "OTHER = 4")
    assert code == 1 and failing(lines) == {"tests/test_budgets.py::OTHER"}


def test_a_deleted_shrink_constant_fails(ratchet):
    code, lines = budget(ratchet, "LIMIT = 10\n", "")
    assert code == 1 and failing(lines) == {"tests/test_budgets.py::LIMIT"}


def test_shrink_must_be_a_list_of_entries(repo):
    code, lines = freeze.gate_check(str(repo), "base", {"freeze": {"shrink": "tests/x.py::A"}})
    assert code == 2


@pytest.mark.parametrize("old,new,ok", [
    (10, 10, True), (10, 9.5, True), (10, 11, False), (True, 3, False), (10, "9", False),
    ({"a": 1}, {}, True), ({"a": 1}, {"b": 1}, False), ([1, 2], [2], True), ([1], [1, 1], True),
    ({1, 2}, {1}, True), ((1, 2), (3,), False), ("abc", "ab", False), (None, None, True),
])
def test_shrinks(old, new, ok):
    assert freeze.shrinks(old, new) is ok


# ---------------------------------------------------------------- --update, --check, land_gate


def test_update_round_trip(tmp_path):
    r = init(tmp_path, {"tests/test_a.py": TEST_A})
    res = update(r)
    assert res.returncode == 0, res.stderr
    raw = (r / freeze.FILE).read_bytes()
    assert b"\r\n" not in raw and raw.endswith(b"}\n")
    data = json.loads(raw)
    keys = list(data["entries"])
    assert keys == sorted(keys)
    assert "tests/test_a.py::test_one" in keys and "tests/test_a.py::TestGroup::test_in_class" in keys
    assert raw.count(b"\n") >= len(keys)  # one entry per line
    before = data["entries"]

    text = (r / "tests/test_a.py").read_text(encoding="utf-8")
    text = text.replace("assert double(2) == 4", "assert double(2) == 5")
    text = text.replace("def test_two():", "def test_three():")
    write(r, {"tests/test_a.py": text})
    dry = update(r, "--dry-run")
    assert dry.returncode == 0 and "entries" in dry.stdout
    assert (r / freeze.FILE).read_bytes() == raw  # dry run writes nothing
    assert update(r).returncode == 0
    after = json.loads((r / freeze.FILE).read_text(encoding="utf-8"))["entries"]
    assert after["tests/test_a.py::test_one"] != before["tests/test_a.py::test_one"]
    assert "tests/test_a.py::test_three" in after and "tests/test_a.py::test_two" not in after
    assert after["tests/test_a.py::CASES"] == before["tests/test_a.py::CASES"]
    assert update(r).returncode == 0
    assert json.loads((r / freeze.FILE).read_text(encoding="utf-8"))["entries"] == after  # stable


def test_hashes_from_the_working_tree_match_hashes_from_head(repo):
    tree = freeze.collect_tree(str(repo), {})
    head = freeze.collect_ref(str(repo), "HEAD", {})
    assert tree == head and len(tree) > 5


def test_check_cli_prints_and_exits_with_the_gate_code(repo):
    edit(repo, "assert double(2) == 4", "assert double(2) == 5")
    r = subprocess.run([sys.executable, SCRIPT, "--repo", str(repo), "--check", "--base", "base"],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 1 and "tests/test_a.py::test_one" in r.stdout


def test_land_gate_runs_the_freeze_check(repo):
    edit(repo, "assert double(2) == 4", "assert double(2) == 5")
    r = subprocess.run([sys.executable, GATE, "--repo", str(repo), "--base", "base", "--only", "freeze"],
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 1 and "[freeze] FAIL" in r.stdout
