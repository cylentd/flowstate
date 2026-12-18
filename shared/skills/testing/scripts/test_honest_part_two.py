import pytest

from honest_tests import check_text


@pytest.mark.parametrize("path,text,line", [
    ("test_calc.py", "def test_calc():\n    # import this module before setup\n    # assert x == 1\n    assert x\n", 3),
    ("calc.spec.ts", "test('x', () => {\n  // A prose comment.\n  // expect(x).toBe(1);\n  expect(x).toBe(2);\n});", 3),
    ("CalcTest.java", "@Test\nvoid calc() {\n  /* assertEquals(1, calc()); */\n  assertEquals(2, calc());\n}", 3),
])
def test_authoring_flags_commented_code_not_prose(path, text, line):
    assert [(item.code, item.line) for item in check_text(path, text, authoring=True)
            if item.code == "COMMENTED_CODE"] == [("COMMENTED_CODE", line)]


def comment_codes(comment):
    text = f"def test_calc():\n    {comment}\n    assert x\n"
    return [item.code for item in check_text("test_calc.py", text, authoring=True) if item.code == "COMMENTED_CODE"]


@pytest.mark.parametrize("comment", [
    "# noqa: E402", "# type: ignore", "# TODO: fix", "# fmt: off", "# Note: x", "# return", "# pass",
    "# FIXME: later", "# pylint: disable=unused-import", "# mypy: ignore-errors", "# pragma: no cover",
    "# type: ignore[attr-defined]", "# break", "# continue",
])
def test_authoring_treats_tool_directives_and_lone_keywords_as_prose(comment):
    assert comment_codes(comment) == []


@pytest.mark.parametrize("comment", [
    "# x = compute(y)", "# return foo(bar)", "# value: int = 5", "# if ready:", "# retry(call)", "# raise Error()",
])
def test_authoring_still_flags_real_commented_out_python(comment):
    assert comment_codes(comment) == ["COMMENTED_CODE"]


@pytest.mark.parametrize("path,text,line", [
    ("test_ui.py", "from selenium.webdriver.common.by import By\n"
     "def test_ui():\n    assert driver.find_element(By.XPATH, '//button')\n", 3),
    ("ui.spec.ts", "import { test } from '@playwright/test';\n"
     "test('ui', () => { expect(page.locator('.button')).toBeVisible(); });", 2),
])
def test_authoring_flags_literal_css_and_xpath_in_ui_tests(path, text, line):
    assert [(item.code, item.line) for item in check_text(path, text, authoring=True)
            if item.code == "RAW_LOCATOR"] == [("RAW_LOCATOR", line)]


@pytest.mark.parametrize("path,text,authoring", [
    ("other.spec.ts", "test('x', () => expect(page.locator('.button')).toBeVisible());", True),
    ("ui.spec.ts", "import { test } from '@playwright/test';\npage.locator(selectors.submit);", True),
    ("ui.spec.ts", "import { test } from '@playwright/test';\npage.locator('.button');", False),
])
def test_raw_locator_ignores_non_ui_shared_or_disabled_checks(path, text, authoring):
    assert not any(item.code == "RAW_LOCATOR" for item in check_text(path, text, authoring=authoring))
