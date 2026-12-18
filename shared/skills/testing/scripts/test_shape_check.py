"""The shape check: test code a branch adds or changes stays small. Code already on the base is never judged."""
import subprocess

import pytest

import shape_check as shape

TEST = "tests/test_core.py"
CONFIG = {"source": ["*.py"], "tests": ["tests/**"]}
LONG_BODY = "".join("    x = 1\n" for _ in range(shape.MAX_LINES + 1))
MANY_ASSERTS = "".join("    assert 1 == 1\n" for _ in range(shape.MAX_ASSERTS + 1))
MANY_PATCHES = "".join("    monkeypatch.setattr(a, 'b', 1)\n" for _ in range(shape.MAX_PATCHES + 1))
LONG_TEST = f"def test_long():\n{LONG_BODY}    assert x == 1\n"
FIXTURE = "import pytest\n\n\n@pytest.fixture\ndef thing():\n    return 1\n\n\ndef test_x(thing):\n    assert thing == 1\n"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=a@b", "-c", "user.name=a", *args],
                          capture_output=True, text=True, check=True).stdout


def commit(repo, text, rel=TEST):
    path = repo / rel
    path.parent.mkdir(exist_ok=True)
    path.write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "x")


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q", "-b", "base")
    commit(tmp_path, "X = 1\n", "core.py")
    git(tmp_path, "checkout", "-qb", "work")
    return tmp_path


def check(repo, base="base"):
    return shape.gate_check(str(repo), base, CONFIG)


@pytest.mark.parametrize("text,name,reason", [
    (LONG_TEST, "test_long", shape.TOO_LONG),
    (f"def test_many():\n{MANY_ASSERTS}", "test_many", shape.TOO_MANY_ASSERTS),
    (f"def test_many(monkeypatch):\n{MANY_PATCHES}    assert 1 == 1\n", "test_many", shape.TOO_MANY_PATCHES),
    (f"def make():\n{LONG_BODY}    return x\n\n\ndef test_a():\n    assert make()\n\n\ndef test_b():\n    assert make()\n",
     "make", shape.TOO_LONG),
    ("def make():\n    return 1\n\n\ndef test_a():\n    assert make() == 1\n", "make", shape.USED_ONCE),
])
def test_new_code_over_a_budget_fails_and_names_the_reason(repo, text, name, reason):
    commit(repo, text)
    code, lines = check(repo)
    assert code == 1
    assert lines[0] == f"{TEST}:{text[:text.index(name)].count(chr(10)) + 1}: {name}: {reason}"


@pytest.mark.parametrize("text", [
    "def test_short():\n    assert 1 == 1\n",
    "def make():\n    return 1\n\n\ndef test_a():\n    assert make() == 1\n\n\ndef test_b():\n    assert make() == 1\n",
    FIXTURE,
    f"def test_real_race():  # shape: allow two processes need the whole sequence\n{LONG_BODY}    assert x == 1\n",
])
def test_new_code_within_the_budget_passes(repo, text):
    commit(repo, text)
    assert check(repo)[0] == 0


def test_an_old_long_test_is_not_judged_when_a_new_test_joins_its_file(repo):
    commit(repo, LONG_TEST)
    git(repo, "branch", "-f", "base", "HEAD")
    commit(repo, f"{LONG_TEST}\n\ndef test_new():\n    assert 1 == 1\n")
    assert check(repo)[0] == 0


def test_changing_an_old_long_test_makes_it_judged(repo):
    commit(repo, LONG_TEST)
    git(repo, "branch", "-f", "base", "HEAD")
    commit(repo, LONG_TEST.replace("assert x == 1", "assert x != 2"))
    assert check(repo)[0] == 1


def test_a_long_function_in_a_source_file_is_not_judged(repo):
    commit(repo, f"def long_one():\n{LONG_BODY}", "core.py")
    assert check(repo)[0] == 0


def test_an_unknown_base_is_an_error_not_a_pass(repo):
    assert check(repo, "no-such-ref")[0] == 2
