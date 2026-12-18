"""Tests for diff_assertions.py: a branch may not lose an assertion or gain a skip against its merge base."""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import diff_assertions as da  # noqa: E402
import land_gate  # noqa: E402

PY_BASE = '''import pytest


def test_one():
    assert add(1, 1) == 2
    assert add(2, 2) == 4


def test_two():
    with pytest.raises(ValueError):
        add("a", 1)
'''

JS_BASE = '''import test from "node:test";
import assert from "node:assert";

test("adds", () => {
  assert.equal(add(1, 1), 2);
  assert.equal(add(2, 2), 4);
});
'''


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)


def commit(repo, files, message="change"):
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "base")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    git(r, "config", "commit.gpgsign", "false")
    nohooks = tmp_path / "nohooks"
    nohooks.mkdir()
    git(r, "config", "core.hooksPath", str(nohooks))
    commit(r, {"app.py": "x = 1\n", "tests/test_a.py": PY_BASE, "tests/a.test.mjs": JS_BASE}, "base")
    git(r, "checkout", "-q", "-b", "feature")
    return r


def check(repo):
    return da.gate_check(str(repo), "base", {})


def test_unchanged_tests_pass(repo):
    commit(repo, {"app.py": "x = 2\n"})
    code, lines = check(repo)
    assert code == 0, lines


def test_a_dropped_python_assert_is_removed_assert(repo):
    commit(repo, {"tests/test_a.py": PY_BASE.replace("    assert add(2, 2) == 4\n", "")})
    code, lines = check(repo)
    assert code == 1
    assert "tests/test_a.py: REMOVED_ASSERT test_one 2 -> 1" in lines


def test_a_replaced_assert_is_not_removed(repo):
    commit(repo, {"tests/test_a.py": PY_BASE.replace("assert add(2, 2) == 4", "assert add(3, 3) == 6")})
    code, lines = check(repo)
    assert code == 0, lines


def test_a_dropped_pytest_raises_counts(repo):
    commit(repo, {"tests/test_a.py": PY_BASE.replace(
        '    with pytest.raises(ValueError):\n        add("a", 1)\n', "    add('a', 1)\n")})
    code, lines = check(repo)
    assert code == 1
    assert "tests/test_a.py: REMOVED_ASSERT test_two 1 -> 0" in lines


def test_a_deleted_test_counts_as_zero(repo):
    commit(repo, {"tests/test_a.py": PY_BASE.split("def test_two")[0]})
    code, lines = check(repo)
    assert code == 1
    assert "tests/test_a.py: REMOVED_ASSERT test_two 1 -> 0" in lines


def test_a_dropped_js_assert_is_removed_assert(repo):
    commit(repo, {"tests/a.test.mjs": JS_BASE.replace("  assert.equal(add(2, 2), 4);\n", "")})
    code, lines = check(repo)
    assert code == 1
    assert "tests/a.test.mjs: REMOVED_ASSERT adds 2 -> 1" in lines


def test_an_assertion_removed_trailer_passes_and_states_the_reason(repo):
    commit(repo, {"tests/test_a.py": PY_BASE.replace("    assert add(2, 2) == 4\n", "")},
           "trim\n\nAssertion-Removed: duplicate of test_two")
    code, lines = check(repo)
    assert code == 0, lines
    assert any("duplicate of test_two" in line for line in lines)


@pytest.mark.parametrize("marker", [
    "@pytest.mark.skip(reason='later')",
    "@pytest.mark.xfail",
    "@pytest.mark.skipif(True, reason='later')",
])
def test_a_new_python_skip_marker_is_new_skip(repo, marker):
    commit(repo, {"tests/test_a.py": PY_BASE.replace("def test_two", marker + "\ndef test_two")})
    code, lines = check(repo)
    assert code == 1
    assert "tests/test_a.py: NEW_SKIP 1 added" in lines


@pytest.mark.parametrize("marker", [
    "@unittest.skipIf(True, 'later')",
    "@unittest.skipUnless(False, 'later')",
    "@unittest.skip('later')",
])
def test_a_new_unittest_skip_decorator_is_new_skip(repo, marker):
    commit(repo, {"tests/test_a.py": PY_BASE.replace("def test_two", marker + "\ndef test_two")})
    code, lines = check(repo)
    assert code == 1
    assert "tests/test_a.py: NEW_SKIP 1 added" in lines


def test_a_new_self_skiptest_call_is_new_skip(repo):
    commit(repo, {"tests/test_a.py": PY_BASE.replace(
        "    assert add(1, 1) == 2\n", "    self.skipTest('later')\n    assert add(1, 1) == 2\n")})
    code, lines = check(repo)
    assert code == 1
    assert "tests/test_a.py: NEW_SKIP 1 added" in lines


@pytest.mark.parametrize("name", ["xit", "xtest", "xdescribe"])
def test_a_new_js_x_prefixed_disable_is_new_skip(repo, name):
    commit(repo, {"tests/a.test.mjs": JS_BASE + f'\n{name}("later", () => {{}});\n'})
    code, lines = check(repo)
    assert code == 1
    assert any("NEW_SKIP" in line for line in lines)


def test_a_new_js_skip_is_new_skip(repo):
    commit(repo, {"tests/a.test.mjs": JS_BASE.replace('test("adds"', 'test.skip("adds"')})
    code, lines = check(repo)
    assert code == 1
    assert any("NEW_SKIP" in line for line in lines)


def test_a_skip_already_on_the_base_is_not_new(repo):
    skipped = PY_BASE.replace("def test_two", "@pytest.mark.skip(reason='x')\ndef test_two")
    git(repo, "checkout", "-q", "base")
    commit(repo, {"tests/test_a.py": skipped}, "base skip")
    git(repo, "checkout", "-q", "-b", "f2")
    commit(repo, {"app.py": "x = 3\n"})
    code, lines = da.gate_check(str(repo), "base", {})
    assert code == 0, lines


def test_a_trailer_does_not_excuse_a_new_skip(repo):
    commit(repo, {"tests/test_a.py": PY_BASE.replace("def test_two", "@pytest.mark.xfail\ndef test_two")},
           "x\n\nAssertion-Removed: n/a")
    code, lines = check(repo)
    assert code == 1


def test_non_test_files_are_ignored(repo):
    commit(repo, {"app.py": "def f():\n    assert True\n"})
    commit(repo, {"app.py": "def f():\n    pass\n"})
    code, lines = check(repo)
    assert code == 0, lines


def test_an_unparsable_test_file_is_an_error(repo):
    commit(repo, {"tests/test_a.py": "def broken(:\n"})
    code, lines = check(repo)
    assert code == 2


def test_an_unknown_base_is_an_error(repo):
    code, lines = da.gate_check(str(repo), "nope", {})
    assert code == 2


def test_the_check_is_a_land_gate_row():
    assert ("diff-assertions", "revamp", "assertions_check", False) in land_gate.CHECKS
