"""Tests for mutate_ops.py: masking, every operator, the nomutate pragma, sampling."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import mutate_ops as ops_mod  # noqa: E402


def ops(src, py=False, lines=None):
    return [(m["op"], m["old"], m["new"]) for m in ops_mod.mutants_of(src, py, lines)]


# ---------------------------------------------------------------- operators


def test_comparison_operators_flip():
    assert ops("if (a < b) x();") == [("cmp", "<", "<=")]
    assert ops("if (a >= b) x();") == [("cmp", ">=", ">")]
    assert ops("if (a === b) x();") == [("cmp", "===", "!==")]
    assert ops("if (a != b) x();") == [("cmp", "!=", "==")]


def test_arithmetic_flips_only_a_binary_operator():
    assert ops("const c = a + b;") == [("arith", "+", "-")]
    assert ops("const c = a * (b / d);") == [("arith", "*", "/"), ("arith", "/", "*")]
    assert ops("const c = -a;") == []
    assert ops("const c = f(-a, +b, ...r);") == []
    assert ops("i++; j += 2; k **= 2;") == [("const", "2", "3"), ("const", "2", "3")]


def test_an_arrow_and_a_keyword_are_not_operators():
    assert ops("const f = (a) => a;") == []
    assert ops("return -x;", py=False) == [("return", "-x", "null")]
    assert ops("from m import *", py=True) == []


def test_boolean_operators_and_literals():
    assert ops("ok = a && b;") == [("bool", "&&", "||")]
    assert ops("ok = a || true;") == [("bool", "||", "&&"), ("bool", "true", "false")]
    assert ops("ok = a and b or False", py=True) == [("bool", "and", "or"), ("bool", "or", "and"),
                                                     ("bool", "False", "True")]
    assert ops("ok = a.true || b_true;") == [("bool", "||", "&&")]


def test_return_value_becomes_null_or_none():
    assert ops("function f(){ return a + 1; }") == [("arith", "+", "-"), ("const", "1", "2"),
                                                     ("return", "a + 1", "null")]
    assert ops("  return {a: [1, 2]};") == [("const", "1", "2"), ("const", "2", "3"),
                                            ("return", "{a: [1, 2]}", "null")]
    assert ops("def f():\n    return x, y\n", py=True) == [("return", "x, y", "None")]
    assert ops("return null;") == []
    assert ops("def f():\n    return None\n", py=True) == []
    assert ops("return;") == []


def test_a_return_that_continues_on_the_next_line_is_left_alone():
    assert ops("  return (\n    a\n  );") == []
    assert ops("def f():\n    return foo(\n        a)\n", py=True) == []


def test_integer_constants_nudge_by_one_but_floats_and_hex_do_not():
    assert ops("x = 5;") == [("const", "5", "6")]
    assert ops("x = 1.5 + 0x10 + 1e3 + a2;") == [("arith", "+", "-"), ("arith", "+", "-"), ("arith", "+", "-")]
    assert ops("x = obj.3;") == []


def test_comments_strings_and_regexes_are_skipped():
    src = 'const s = "a < b && 7"; // c > d, true\n/* 1 + 2 */ const t = `x ${a} < 3`;\nconst r = /a+b/g;'
    assert ops(src) == []
    assert ops("x = 'a == b'  # 3 < 4\n", py=True) == []
    assert ops('"""doc: 1 < 2\nmore"""\nx = 2', py=True) == [("const", "2", "3")]


def test_a_division_is_not_mistaken_for_a_regex():
    assert ops("const r = a / b / c;") == [("arith", "/", "*"), ("arith", "/", "*")]


def test_each_mutant_splices_into_text_of_the_same_line_count():
    src = "function f(a, b){ return a < b ? 1 : 2; }\n"
    muts = ops_mod.mutants_of(src, False)
    assert len(muts) >= 4
    for m in muts:
        out = src[:m["start"]] + m["new"] + src[m["end"]:]
        assert out != src and out.count("\n") == src.count("\n")


# ---------------------------------------------------------------- the changed-line restriction


def test_mutants_are_limited_to_the_given_lines():
    src = "a = b + 1;\nc = d - 2;\ne = f * 3;\n"
    assert {m["line"] for m in ops_mod.mutants_of(src, False)} == {1, 2, 3}
    assert {m["line"] for m in ops_mod.mutants_of(src, False, {2})} == {2}
    assert ops_mod.mutants_of(src, False, set()) == []


# ---------------------------------------------------------------- the nomutate pragma


def test_a_python_line_with_a_reasoned_pragma_gets_no_mutants():
    src = "a = b + 1  # nomutate: x * 1 and x / 1 are the same here\nc = d - 2\n"
    assert [m["line"] for m in ops_mod.mutants_of(src, True)] == [2, 2]


def test_a_js_line_with_a_reasoned_pragma_gets_no_mutants():
    src = "const a = b + 1; // nomutate: logging only\nconst c = d - 2;\n"
    assert {m["line"] for m in ops_mod.mutants_of(src, False)} == {2}


def test_a_pragma_with_no_reason_does_not_exempt_the_line_and_is_reported():
    src = "a = b + 1  # nomutate:\nc = d - 2  # nomutate:   \ne = f * 3  # nomutate: ok\n"
    assert {m["line"] for m in ops_mod.mutants_of(src, True)} == {1, 2}
    assert ops_mod.pragmas(src) == ({3}, [1, 2])


def test_a_pragma_only_exempts_its_own_line():
    src = "a = 1  # nomutate: sentinel\nb = 2\n"
    assert ops_mod.pragmas(src) == ({1}, [])
    assert [m["line"] for m in ops_mod.mutants_of(src, True)] == [2]


def test_pragma_text_inside_a_python_string_exempts_nothing():
    src = 's = "# nomutate: x"; n = a + 1\nt = "# nomutate:"\n'
    assert ops_mod.pragmas(src) == (set(), [])
    assert {m["line"] for m in ops_mod.mutants_of(src, True)} == {1}


def test_pragma_text_inside_a_js_string_or_template_exempts_nothing():
    src = 'const s = "// nomutate: x"; const n = a + 1;\nconst t = `// nomutate:`;\n'
    assert {m["line"] for m in ops_mod.mutants_of(src, False)} == {1}
    assert ops_mod.pragmas(src, False) == (set(), [])


def test_pragma_text_inside_a_docstring_exempts_nothing():
    src = 'def f():\n    """# nomutate: documented here\n    # nomutate:\n    """\n    return a + 1\n'
    assert ops_mod.pragmas(src) == (set(), [])


def test_a_real_comment_after_a_string_that_looks_like_a_pragma_still_counts():
    src = 's = "# nomutate: no"  # nomutate: yes, this one is real\n'
    assert ops_mod.pragmas(src) == ({1}, [])


def test_python_floor_division_is_not_a_comment_marker():
    assert ops_mod.pragmas("x = a // b  # nomutate: same either way\n") == ({1}, [])


def test_text_without_a_comment_marker_is_not_a_pragma():
    assert ops_mod.pragmas("x = 'nomutate: no'\nnomutate: nothing\n") == (set(), [])


# ---------------------------------------------------------------- language and sampling


@pytest.mark.parametrize("path,lang", [
    ("a.py", "py"), ("src/a.js", "js"), ("a.mjs", "js"), ("a.cjs", "js"), ("a.ts", "js"),
    ("a.PY", "py"), ("a.java", None), ("a.md", None), ("Makefile", None),
])
def test_language_is_chosen_by_extension(path, lang):
    assert ops_mod.lang_of(path) == lang


def test_sampling_is_deterministic_and_capped():
    muts = [{"start": i} for i in range(100)]
    a, b = ops_mod.sample(muts, 10, "f.js"), ops_mod.sample(muts, 10, "f.js")
    assert a == b and len(a) == 10
    assert [m["start"] for m in a] == sorted(m["start"] for m in a)
    assert ops_mod.sample(muts, 10, "g.js") != a
    assert ops_mod.sample(muts[:5], 10, "f.js") == muts[:5]
