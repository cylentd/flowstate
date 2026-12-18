"""Regression cases for the 4.11 authoring checks."""
import pytest

from honest_authoring import authoring_findings
from honest_tests import check_text


@pytest.mark.parametrize("name, head, body, tail", [
    ("test_case.py", "def test_a(value):\n", "    assert value\n", ""),
    ("case.test.js", 'test("a", () => {\n', "  expect(value).toBe(1);\n", "});\n"),
    ("CaseTest.java", "class CaseTest {\n  @Test\n  void trial() {\n", "    assertTrue(value);\n", "  }\n}\n"),
])
def test_only_bodies_over_thirty_lines_are_flagged(name, head, body, tail):
    assert not [f for f in check_text(name, head + body * 30 + tail, authoring=True) if f.code == "OVER_BUDGET"]
    assert [f.code for f in check_text(name, head + body * 31 + tail, authoring=True)] == ["OVER_BUDGET"]


@pytest.mark.parametrize("name, source", [
    ("case.test.js", 'test("a", () => { expect(fetch("https://service.invalid")).toBe(result); });'),
    ("CaseTest.java", 'class CaseTest { @Test void trial() { assertTrue(open("http://localhost")); } }'),
])
def test_detects_url_literals_in_js_and_java(name, source):
    assert [f.code for f in check_text(name, source, authoring=True)] == ["LITERAL_URL"]


def test_python_urls_in_docstrings_and_module_constants_are_not_findings():
    source = '''"""See https://docs.invalid."""
BASE_URL = "https://fixture.invalid"
def test_a(client):
    """See https://docs.invalid/checks."""
    assert client.get("https://service.invalid").ok
'''
    assert [(f.line, f.code) for f in authoring_findings("test_a.py", source, "py")] == [(5, "LITERAL_URL")]
