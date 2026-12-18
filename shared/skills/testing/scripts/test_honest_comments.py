import pytest

from honest_tests import check_text


def comment_codes(comment):
    text = f"def test_calc():\n    {comment}\n    assert x\n"
    return [item.code for item in check_text("test_calc.py", text, authoring=True) if item.code == "COMMENTED_CODE"]


def jsdoc_lines(body):
    text = f"/**\n * {body}\n */\ntest('x', () => {{\n  expect(x).toBe(2);\n}});"
    return [item.line for item in check_text("calc.spec.ts", text, authoring=True) if item.code == "COMMENTED_CODE"]


def test_a_prose_return_comment_is_not_commented_code():
    assert comment_codes("# return value") == []


@pytest.mark.parametrize("comment", ["# yield x", "# await foo()", "# yield from gen()", "# return foo(bar)"])
def test_commented_out_yield_await_and_return_calls_are_flagged(comment):
    assert comment_codes(comment) == ["COMMENTED_CODE"]


def test_a_jsdoc_prose_line_that_looks_like_a_call_is_not_commented_code():
    assert jsdoc_lines("parse(text)") == []


def test_a_jsdoc_line_holding_a_statement_is_flagged():
    assert jsdoc_lines("parse(text);") == [2]
