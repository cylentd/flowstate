"""The swallow check: a Python except handler a branch adds must not silently drop the error."""
import datetime
import subprocess

import pytest

import land_gate
import swallow_check as swallow

CONFIG = {"source": ["*.py"], "tests": ["tests/**"]}
BEFORE = datetime.date(2026, 12, 10)
AFTER = swallow.FAIL_AFTER
SILENT = "def f():\n    try:\n        g()\n    except OSError:\n        pass\n"
LOGGED = "def f():\n    try:\n        g()\n    except OSError as exc:\n        log(exc)\n"
REASONED = SILENT.replace("pass", "pass  # swallow-ok: best-effort cleanup")
FINDING = "core.py:4: silent except: the handler only passes; log it, re-raise, or add '# swallow-ok: <reason>'"


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=a@b", "-c", "user.name=a", *args],
                   capture_output=True, text=True, check=True)


def commit(repo, text, rel="core.py"):
    (repo / rel).write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "x")


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q", "-b", "base")
    commit(tmp_path, "X = 1\n")
    git(tmp_path, "checkout", "-qb", "work")
    return tmp_path


def check(repo, today=BEFORE):
    return swallow.gate_check(str(repo), "base", CONFIG, today=today)


def test_a_new_silent_except_warns_with_its_line_before_the_fail_date(repo):
    commit(repo, SILENT)
    assert check(repo) == (0, [FINDING])


def test_a_new_silent_except_fails_on_the_fail_date(repo):
    commit(repo, SILENT)
    assert check(repo, AFTER) == (1, [FINDING])


@pytest.mark.parametrize("text", [LOGGED, REASONED, "def f():\n    return 1\n"])
def test_a_handler_that_acts_or_gives_a_reason_passes(repo, text):
    commit(repo, text)
    assert check(repo, AFTER) == (0, ["ok: no silent except handlers in 1 changed source files"])


def test_an_old_silent_except_is_not_judged_when_another_line_changes(repo):
    commit(repo, SILENT)
    git(repo, "branch", "-f", "base", "HEAD")
    commit(repo, SILENT + "Y = 1\n")
    assert check(repo, AFTER)[0] == 0


def test_a_silent_except_in_a_test_file_is_not_judged(repo):
    (repo / "tests").mkdir()
    commit(repo, SILENT, "tests/test_a.py")
    assert check(repo, AFTER)[0] == 0


def test_an_unknown_base_is_an_error_not_a_pass(repo):
    assert swallow.gate_check(str(repo), "no-such-ref", CONFIG, today=BEFORE)[0] == 2


def test_the_check_is_registered_in_the_land_gate_after_magic():
    names = [row[0] for row in land_gate.CHECKS]
    assert names[names.index("magic") + 1] == "swallow"
