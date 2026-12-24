"""Tests for run_suites.py: a runner that swallows a failure is a land gate that passes everything."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import run_suites  # noqa: E402

PASSES = [sys.executable, "-c", "raise SystemExit(0)"]
FAILS = [sys.executable, "-c", "raise SystemExit(3)"]


def test_a_failing_suite_is_named_and_the_rest_still_run():
    assert run_suites.run_all([("a", FAILS), ("b", PASSES), ("c", FAILS)]) == ["a", "c"]


def test_every_suite_passing_names_none():
    assert run_suites.run_all([("a", PASSES)]) == []


def test_main_exits_1_when_a_suite_fails(monkeypatch):
    monkeypatch.setattr(run_suites, "suites", lambda: [("a", PASSES), ("b", FAILS)])
    assert run_suites.main() == 1


def test_main_exits_0_when_every_suite_passes(monkeypatch):
    monkeypatch.setattr(run_suites, "suites", lambda: [("a", PASSES)])
    assert run_suites.main() == 0


def test_full_run_logs_its_own_exit_status_and_marker_value(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(run_suites, "suites", lambda: [("a", PASSES)])
    monkeypatch.setattr(run_suites, "testsched_suite", lambda workers: ("t", PASSES))
    marker = tmp_path / "completed"
    status = run_suites.main(["--full", "--completion-file", str(marker)])
    assert (status, marker.read_text()) == (0, "0")
    assert "run_suites: returning exit 0, marker 0" in capsys.readouterr().out.splitlines()


def test_unreadable_marker_cannot_change_the_exit_status(monkeypatch, tmp_path):
    monkeypatch.setattr(run_suites, "suites", lambda: [("a", PASSES)])
    monkeypatch.setattr(run_suites, "testsched_suite", lambda workers: ("t", PASSES))

    def locked(self, *args, **kwargs):
        raise PermissionError("locked")

    monkeypatch.setattr(pathlib.Path, "read_text", locked)
    assert run_suites.main(["--full", "--completion-file", str(tmp_path / "completed")]) == 0


def test_suites_run_without_background_git_maintenance_and_keep_the_callers_git_settings(monkeypatch):
    for name, value in {"COUNT": "1", "KEY_0": "user.name", "VALUE_0": "caller"}.items():
        monkeypatch.setenv(f"GIT_CONFIG_{name}", value)
    show = [run_suites.run_child(["git", "config", "--get", key]).stdout.strip()
            for key in ("maintenance.auto", "user.name")]
    assert show == ["false", "caller"]


@pytest.mark.parametrize("source", ["def test_x():\n    assert False\n",
                                    "class TestX:\n    def test_x(self):\n        assert False\n"],
                         ids=["function", "class"])
def test_a_file_defining_failing_tests_with_no_main_fails_under_pytest(tmp_path, source):
    tests = tmp_path / "test_defined.py"
    tests.write_text(source, encoding="utf-8")
    assert run_suites.run_all([("defined", run_suites.python_argv(tests))]) == ["defined"]


@pytest.mark.parametrize("source", [
    "async def test_x():\n    pass\n",
    "from unittest import TestCase\nclass Checks(TestCase):\n    def test_x(self):\n        pass\n",
    "import unittest\nclass Checks(unittest.TestCase):\n    def test_x(self):\n        pass\n",
    "from unittest import IsolatedAsyncioTestCase\nclass Checks(IsolatedAsyncioTestCase):\n"
    "    async def test_x(self):\n        pass\n",
    "import unittest\nclass Checks(unittest.IsolatedAsyncioTestCase):\n    async def test_x(self):\n        pass\n",
], ids=["async-function", "test-case", "qualified-test-case", "isolated-async-case", "qualified-isolated-async-case"])
def test_async_functions_and_unittest_cases_are_sent_to_pytest(tmp_path, source):
    tests = tmp_path / "test_defined.py"
    tests.write_text(source, encoding="utf-8")
    assert run_suites.python_argv(tests) == [
        sys.executable, "-m", "pytest", str(tests), "-q", "-p", "no:cacheprovider",
    ]


@pytest.mark.parametrize("not_a_guard", ["SOURCE = 'if __name__ == \"__main__\":'\n",
                                         'SOURCE = """\nif __name__ == "__main__":\n    pass\n"""\n',
                                         'if __name__ == "other":\n    pass\n',
                                         'if __name__ != "__main__":\n    pass\n',
                                         'def f():\n    if __name__ == "__main__":\n        pass\n',
                                         'if True:\n    if __name__ == "__main__":\n        pass\n',
                                         "x = 1" + "+1" * 3000 + "\n",
                                         "if 1" + "+1" * 1000 + ":\n    pass\n"],
                         ids=["one-line-string", "multi-line-string", "other-name", "not-equal", "in-a-def", "in-an-if",
                              "too-deep-to-parse", "too-deep-to-compare"])
def test_only_a_real_main_guard_makes_a_file_a_script(tmp_path, not_a_guard):
    tests = tmp_path / "test_unguarded.py"
    tests.write_text(not_a_guard + "def test_x():\n    assert False\n", encoding="utf-8")
    assert run_suites.python_argv(tests)[:3] == [sys.executable, "-m", "pytest"]


def test_a_file_that_does_not_parse_is_named_and_the_rest_still_run(tmp_path):
    broken = tmp_path / "test_broken.py"
    broken.write_text("def test_x(:\n    pass\n", encoding="utf-8")
    assert run_suites.run_all([("broken", run_suites.python_argv(broken)), ("a", PASSES)]) == ["broken"]


def test_a_file_that_is_not_utf8_is_named_and_the_rest_still_run(tmp_path):
    utf16 = tmp_path / "test_utf16.py"
    utf16.write_text("def test_x():\n    pass\n", encoding="utf-16")
    assert run_suites.run_all([("utf16", run_suites.python_argv(utf16)), ("a", PASSES)]) == ["utf16"]


def test_a_byte_order_mark_does_not_hide_a_test_on_the_first_line(tmp_path):
    marked = tmp_path / "test_marked.py"
    marked.write_text("def test_x():\n    assert False\n", encoding="utf-8-sig")
    assert run_suites.python_argv(marked)[:3] == [sys.executable, "-m", "pytest"]


def test_a_byte_order_mark_does_not_hide_a_main_guard(tmp_path):
    marked = tmp_path / "test_marked.py"
    marked.write_text('if __name__ == "__main__":\n    pass\ndef test_x():\n    pass\n', encoding="utf-8-sig")
    assert run_suites.python_argv(marked) == [sys.executable, str(marked)]


@pytest.mark.parametrize("source", [
    'if __name__ == "__main__":\n    raise SystemExit(0)\n',
    "def test_x():\n    pass\nif __name__ == '__main__':\n    test_x()\n",
    "assert 1 + 1 == 2\n",
    "class Foo(object):\n    pass\n",
    'SOURCE = "class Checks(TestCase):"\n',
    "def outer():\n    async def test_x():\n        pass\n",
], ids=["main", "tests-and-main", "top-level-checks", "plain-class", "test-case-in-string", "nested-async-function"])
def test_a_file_that_runs_its_own_checks_runs_as_a_script(tmp_path, source):
    script = tmp_path / "test_script.py"
    script.write_text(source, encoding="utf-8")
    assert run_suites.python_argv(script) == [sys.executable, str(script)]


def test_discovery_finds_each_kind_of_suite():
    names = [name for name, _ in run_suites.suites()]
    assert "shared/hooks/test_compound_check.py" in names
    assert "claude/hooks/test_fresh_start_guard.py" in names
    assert "shared/skills/skill-review/scripts/test_scan_agentic_file.py" in names
    assert "scripts/test_git_land.sh" in names
    assert "git-hooks/test_pre_push.sh" in names
