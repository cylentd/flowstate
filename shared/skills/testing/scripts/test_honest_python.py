"""Tests for honest_python.py, through honest_tests.check_text: Python test files."""
import os
import sys
import textwrap

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import honest_tests  # noqa: E402


def found(name, src):
    """[(line, code)] the checker reports for `src` saved as `name`."""
    out = honest_tests.check_text(name, textwrap.dedent(src))
    return sorted((f.line, f.code) for f in out)


# ---------------------------------------------------------------- Python

PY_CASES = [
    # id, source, expected [(line, code)]
    ("sleep: time.sleep", """\
        import time

        def test_a():
            time.sleep(1)
            assert 1 + 1 == 2
        """, [(4, "SLEEP")]),
    ("sleep: asyncio literal", """\
        import asyncio

        async def test_a():
            await asyncio.sleep(0.5)
            assert 1 + 1 == 2
        """, [(4, "SLEEP")]),
    ("sleep: asyncio variable is not a literal", """\
        import asyncio

        async def test_a(delay):
            await asyncio.sleep(delay)
            assert 1 + 1 == 2
        """, []),
    ("sleep: zero is a yield, not a wait", """\
        import asyncio, time

        async def test_a():
            await asyncio.sleep(0)
            time.sleep(0)
            assert 1 + 1 == 2
        """, []),
    ("sleep: playwright python", """\
        def test_a(page):
            page.wait_for_timeout(500)
            assert page.title() == "x"
        """, [(2, "SLEEP")]),
    ("sleep: bare sleep imported from time", """\
        from time import sleep

        def test_a():
            sleep(2)
            assert 1 + 1 == 2
        """, [(4, "SLEEP")]),
    ("sleep: the interval of a poll loop with a condition is not a fixed wait", """\
        import time

        def test_a(ready):
            deadline = time.monotonic() + 30
            while not ready() and time.monotonic() < deadline:
                time.sleep(0.05)
            assert ready()
        """, []),
    ("sleep: while True is a fixed pause in a loop", """\
        import time

        def test_a(ready):
            while True:
                time.sleep(1)
                if ready():
                    break
            assert ready()
        """, [(5, "SLEEP")]),
    ("sleep: a for loop is still fixed pauses", """\
        import time

        def test_a(ready):
            for _ in range(3):
                time.sleep(1)
            assert ready()
        """, [(5, "SLEEP")]),
    ("sleep: in a string or comment is not a call", """\
        def test_a():
            note = "time.sleep(1)"
            # time.sleep(1)
            assert note
        """, []),
    ("sleep: opt-out with a reason", """\
        import time

        def test_a():
            time.sleep(1)  # honest: allow SLEEP the device needs a real second
            assert 1 + 1 == 2
        """, []),
    ("sleep: opt-out without a reason does not count", """\
        import time

        def test_a():
            time.sleep(1)  # honest: allow SLEEP
            assert 1 + 1 == 2
        """, [(4, "SLEEP")]),
    ("sleep: opt-out for another code does not count", """\
        import time

        def test_a():
            time.sleep(1)  # honest: allow SKIP not this one
            assert 1 + 1 == 2
        """, [(4, "SLEEP")]),
    ("skip: bare mark.skip", """\
        import pytest

        @pytest.mark.skip
        def test_a():
            assert 1 + 1 == 2
        """, [(3, "SKIP")]),
    ("skip: mark.skip() empty call", """\
        import pytest

        @pytest.mark.skip()
        def test_a():
            assert 1 + 1 == 2
        """, [(3, "SKIP")]),
    ("skip: mark.skip with reason keyword", """\
        import pytest

        @pytest.mark.skip(reason="no node on this box")
        def test_a():
            assert 1 + 1 == 2
        """, []),
    ("skip: mark.skip with positional reason", """\
        import pytest

        @pytest.mark.skip("no node on this box")
        def test_a():
            assert 1 + 1 == 2
        """, []),
    ("skip: skipif without reason", """\
        import pytest, sys

        @pytest.mark.skipif(sys.platform == "win32")
        def test_a():
            assert 1 + 1 == 2
        """, [(3, "SKIP")]),
    ("skip: skipif with reason", """\
        import pytest, sys

        @pytest.mark.skipif(sys.platform == "win32", reason="posix only")
        def test_a():
            assert 1 + 1 == 2
        """, []),
    ("skip: xfail without reason", """\
        import pytest

        @pytest.mark.xfail
        def test_a():
            assert 1 + 1 == 2
        """, [(3, "SKIP")]),
    ("skip: xfail with reason", """\
        import pytest

        @pytest.mark.xfail(reason="bug 12")
        def test_a():
            assert 1 + 1 == 2
        """, []),
    ("skip: pytest.skip() no message", """\
        import pytest

        def test_a():
            pytest.skip()
        """, [(4, "SKIP")]),
    ("skip: pytest.skip with message", """\
        import pytest

        def test_a():
            pytest.skip("needs node")
        """, []),
    ("skip: pytest.skip with reason keyword", """\
        import pytest

        def test_a():
            pytest.skip(reason="needs node")
        """, []),
    ("skip: importorskip is about the machine", """\
        import pytest

        def test_a():
            np = pytest.importorskip("numpy")
            assert np
        """, []),
    ("skip: unittest.skip with a message", """\
        import unittest

        class T(unittest.TestCase):
            @unittest.skip("later")
            def test_a(self):
                self.assertEqual(2, 1 + 1)
        """, []),
    ("skip: unittest.skip with an empty message", """\
        import unittest

        class T(unittest.TestCase):
            @unittest.skip("")
            def test_a(self):
                self.assertEqual(2, 1 + 1)
        """, [(4, "SKIP")]),
    ("skip: skipTest without message", """\
        import unittest

        class T(unittest.TestCase):
            def test_a(self):
                self.skipTest()
        """, [(5, "SKIP")]),
    ("skip: skipTest with message", """\
        import unittest

        class T(unittest.TestCase):
            def test_a(self):
                self.skipTest("no network")
        """, []),
    ("skip: module-level pytestmark", """\
        import pytest

        pytestmark = pytest.mark.skip
        """, [(3, "SKIP")]),
    ("noassert: no assertion", """\
        def test_a():
            x = 1 + 1
        """, [(1, "NOASSERT")]),
    ("noassert: async def", """\
        async def test_a():
            await something()
        """, [(1, "NOASSERT")]),
    ("noassert: assert statement", """\
        def test_a():
            assert 1 + 1 == 2
        """, []),
    ("noassert: pytest.raises", """\
        import pytest

        def test_a():
            with pytest.raises(ValueError):
                int("x")
        """, []),
    ("noassert: pytest.warns", """\
        import pytest

        def test_a():
            with pytest.warns(UserWarning):
                warn()
        """, []),
    ("noassert: self.assert method", """\
        import unittest

        class T(unittest.TestCase):
            def test_a(self):
                self.assertEqual(2, 1 + 1)
        """, []),
    ("noassert: assertRaises context", """\
        import unittest

        class T(unittest.TestCase):
            def test_a(self):
                with self.assertRaises(ValueError):
                    int("x")
        """, []),
    ("noassert: helper named assert_*", """\
        def test_a():
            assert_valid(build())
        """, []),
    ("noassert: helper named check_*", """\
        def test_a():
            check_output(build())
        """, []),
    ("noassert: helper named expect_*", """\
        def test_a():
            expect_error(build())
        """, []),
    ("noassert: mock.assert_called", """\
        def test_a(m):
            run(m)
            m.assert_called_once()
        """, []),
    ("noassert: ending on wait_for_function asserts the condition came true", """\
        def test_a(page):
            page.click("#go")
            page.wait_for_function("document.body.classList.contains('on')")
        """, []),
    ("noassert: a helper that is not a test", """\
        def make():
            return 1
        """, []),
    ("noassert: opt-out with a reason", """\
        def test_a():  # honest: allow NOASSERT smoke test, passes if nothing raises
            run()
        """, []),
    ("tautology: assert True", """\
        def test_a():
            assert True
        """, [(2, "TAUTOLOGY")]),
    ("tautology: assert 1", """\
        def test_a():
            assert 1
        """, [(2, "TAUTOLOGY")]),
    ("tautology: same name both sides", """\
        def test_a():
            x = 1
            assert x == x
        """, [(3, "TAUTOLOGY")]),
    ("tautology: same attribute both sides", """\
        def test_a(a):
            assert a.b == a.b
        """, [(2, "TAUTOLOGY")]),
    ("tautology: different sides", """\
        def test_a(x, y):
            assert x == y
        """, []),
    ("tautology: a call on both sides is a determinism check", """\
        def test_a():
            assert build() == build()
        """, []),
    ("tautology: assert False is not one", """\
        def test_a():
            assert False, "unreachable"
        """, []),
    ("tautology: assertEqual(x, x)", """\
        import unittest

        class T(unittest.TestCase):
            def test_a(self):
                x = 1
                self.assertEqual(x, x)
        """, [(6, "TAUTOLOGY")]),
    ("tautology: assertTrue(True)", """\
        import unittest

        class T(unittest.TestCase):
            def test_a(self):
                self.assertTrue(True)
        """, [(5, "TAUTOLOGY")]),
    ("tautology: opt-out with a reason", """\
        def test_a(x):
            assert x == x  # honest: allow TAUTOLOGY NaN must not equal itself is checked elsewhere
        """, []),
    ("cond: assert inside if", """\
        def test_a(x):
            if x:
                assert x == 1
        """, [(3, "COND_ASSERT")]),
    ("cond: assert in an else branch", """\
        def test_a(x):
            if x:
                y = 1
            else:
                assert x == 0
            assert x is not None
        """, [(5, "COND_ASSERT")]),
    ("cond: assert inside a for over literal cases", """\
        def test_a():
            for n in (1, 2, 3):
                assert n > 0
        """, [(3, "COND_ASSERT")]),
    ("cond: assert inside a while", """\
        def test_a(q):
            while q:
                assert q.pop()
        """, [(3, "COND_ASSERT")]),
    ("cond: assert inside try and in except", """\
        def test_a():
            try:
                assert run() == 1
            except ValueError:
                assert False, "boom"
        """, [(3, "COND_ASSERT"), (5, "COND_ASSERT")]),
    ("cond: a try with only finally is cleanup, not a condition: every assert runs", """\
        def test_a(ctx):
            try:
                assert run() == 1
            finally:
                ctx.close()
                assert done()
        """, []),
    ("cond: a return in finally swallows the body's failure, so that try is a condition", """\
        def test_a(ctx):
            try:
                assert run() == 1
            finally:
                return
        """, [(3, "COND_ASSERT")]),
    ("cond: a try with except and finally still guards its body", """\
        def test_a(ctx):
            try:
                assert run() == 1
            except ValueError:
                pass
            finally:
                ctx.close()
        """, [(3, "COND_ASSERT")]),
    ("cond: with pytest.raises is not a condition", """\
        import pytest

        def test_a():
            with pytest.raises(ValueError):
                run()
            assert True is not False
        """, []),
    ("cond: assert in a with is flat", """\
        def test_a(db):
            with db.open() as c:
                assert c.ok()
        """, []),
    ("cond: with inside an if still counts the if", """\
        def test_a(db, x):
            if x:
                with db.open() as c:
                    assert c.ok()
        """, [(4, "COND_ASSERT")]),
    ("cond: unittest assert call inside a loop", """\
        import unittest

        class T(unittest.TestCase):
            def test_a(self):
                for n in (1, 2):
                    self.assertEqual(n, n + 0)
        """, [(6, "COND_ASSERT")]),
    ("cond: a loop in a helper that is not a test is left alone", """\
        def check_all(rows):
            for r in rows:
                assert r
        """, []),
    ("cond: a comprehension is not a statement loop", """\
        def test_a(rows):
            assert all(r > 0 for r in rows)
        """, []),
    ("cond: a nested helper's loop is not the test's", """\
        def test_a(rows):
            def each():
                for r in rows:
                    assert r
            each()
            assert rows
        """, []),
    ("cond: opt-out with a reason", """\
        def test_a():
            for n in (1, 2):
                assert n  # honest: allow COND_ASSERT table-driven, each case is one row
        """, []),
]


def test_python_findings_name_their_enclosing_function():
    src = textwrap.dedent("""\
        def helper():
            pass

        class T:
            def test_a(self, x):
                if x:
                    assert x
    """)
    out = honest_tests.check_text("test_sample.py", src)
    assert [(f.code, f.func) for f in out] == [("COND_ASSERT", "test_a")]


@pytest.mark.parametrize("src,expected", [c[1:] for c in PY_CASES], ids=[c[0] for c in PY_CASES])
def test_python_cases(src, expected):
    assert found("test_sample.py", src) == expected


def test_python_syntax_error_is_reported_not_crashed():
    out = honest_tests.check_text("test_sample.py", "def test_a(:\n")
    assert [f.code for f in out] == ["SYNTAX"]
