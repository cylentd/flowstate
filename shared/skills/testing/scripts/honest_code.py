"""4.11 checks for disabled code and literal UI selectors."""
import ast
import io
import keyword
import re
import tokenize

from honest_core import Finding
from honest_python import function_spans

COMMENTED_CODE = "COMMENTED_CODE"
RAW_LOCATOR = "RAW_LOCATOR"
CODE_LINE = re.compile(r"^(?:(?:const|let|var)\s+\w+\s*=|[\w.]+\s*=\s*[^=]|[\w.]+\s*\(.*\)\s*;?\s*$)")
# Tool and marker comments (`# noqa: E402`, `# TODO: fix`) are prose even when they parse as Python.
TOOL_DIRECTIVE = re.compile(r"(?:noqa|type|fmt|pragma|pylint|mypy|pyright|isort|ruff|todo|fixme|note|xxx)\s*(?::|$)",
                            re.IGNORECASE)
BARE_CALL = re.compile(r"[\w.]+\s*\(.*\)\s*$")
CODE_EXPRESSIONS = (ast.Call, ast.Await, ast.Yield, ast.YieldFrom)
UI_PY ={"playwright", "selenium", "pytest_playwright"}
UI_PACKAGE = re.compile(r"^(?:@playwright/|playwright(?:-core)?(?:/|$)|selenium-webdriver(?:/|$))")
UI_IMPORT = re.compile(r"(?:\b(?:from|import)\s+|\brequire\s*\(\s*)$")
SELECTOR_CALL = re.compile(r"\.\s*(?:locator|click|fill|wait_for_selector|waitForSelector|"
                           r"query_selector(?:_all)?|querySelector(?:All)?|\$\$?)\s*\($")
SELENIUM_CALL = re.compile(r"\.\s*(?:css|cssSelector|xpath)\s*\($")
SELENIUM_BY = {"XPATH", "CSS_SELECTOR"}


def looks_like_code(text, *, python=False, doc_gutter=False):
    """True when a comment's text reads as disabled code. `doc_gutter`: the line sat behind a JSDoc `*`, where a
    bare call is prose (a signature or an example) unless it ends in `;`."""
    if not python:
        if doc_gutter and not text.rstrip().endswith(";") and BARE_CALL.match(text):
            return False
        return bool(CODE_LINE.match(text) or re.fullmatch(r"[\w.]+\s*\([^;]*\)(?:\.[\w.]+\([^;]*\))*\s*;", text))
    source = text
    if text.endswith(":"):
        source += "\n    pass"
        if text.startswith(("elif ", "else:")):
            source = "if True: pass\n" + source
        elif text.startswith(("except", "finally:")):
            source = "try: pass\n" + source
        elif text == "try:":
            source += "\nfinally: pass"
    if TOOL_DIRECTIVE.match(text) or text in keyword.kwlist:
        return False
    try:
        [statement] = ast.parse(source).body
    except (SyntaxError, ValueError):
        return False
    if isinstance(statement, ast.AnnAssign) and statement.value is None:
        return False  # `Word: word` is a prose label, not a declaration worth flagging
    if isinstance(statement, ast.Return):  # `# return value` is a noun phrase; `# return foo(bar)` is code
        return not isinstance(statement.value, (ast.Name, ast.Constant, ast.Attribute))
    return not isinstance(statement, ast.Expr) or isinstance(statement.value, CODE_EXPRESSIONS)


def comment_finding(path, line, owner=""):
    return Finding(path, line, COMMENTED_CODE, "commented-out code; delete it or restore it", owner)


def locator_finding(path, line, owner=""):
    return Finding(path, line, RAW_LOCATOR, "literal CSS or XPath selector; use a shared locator or test ID", owner)


def python_code_findings(path, text, tree):
    spans = function_spans(tree)

    def owner(line):
        return next((name for first, last, name in spans if first <= line <= last), "<module>")

    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.COMMENT and looks_like_code(token.string.removeprefix("#").strip(), python=True):
            line, _ = token.start
            yield comment_finding(path, line, owner(line))
    if any(python_ui_import(node) for node in ast.walk(tree)):
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and python_raw_selector(node):
                yield locator_finding(path, node.lineno, owner(node.lineno))


def python_ui_import(node):
    if isinstance(node, ast.ImportFrom):
        return (node.module or "").partition(".")[0] in UI_PY
    return isinstance(node, ast.Import) and any(alias.name.partition(".")[0] in UI_PY for alias in node.names)


def python_raw_selector(call):
    if not isinstance(call.func, ast.Attribute) or not call.args:
        return False
    first, *rest = call.args
    if call.func.attr in {"find_element", "find_elements"} and rest:
        by = first.attr if isinstance(first, ast.Attribute) else getattr(first, "value", None)
        return by in SELENIUM_BY | {"xpath", "css selector"} and literal(rest[0])
    return (call.func.attr in {"locator", "click", "fill", "wait_for_selector", "query_selector", "query_selector_all"}
            and literal(first))


def literal(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and css_or_xpath(node.value)


def css_or_xpath(selector):
    return "=" not in selector or not selector.partition("=")[0].strip().isidentifier() or selector.startswith(
        ("css=", "xpath="))


def text_code_findings(path, src, strings, comments):
    for index, comment in comments:
        for offset, text in enumerate(comment.splitlines()):
            gutter = text.strip().startswith("*")
            if looks_like_code(text.strip().removeprefix("*").strip(), doc_gutter=gutter):
                yield comment_finding(path, src.line(index) + offset)
    ui = any(UI_PACKAGE.search(value) and UI_IMPORT.search(src.masked[:index]) for index, value in strings)
    selenium_java = src.lang == "java" and bool(re.search(r"\bimport\s+org\.openqa\.selenium\.", src.masked))
    if ui or selenium_java:
        for index, value in strings:
            prefix = src.masked[:index].rstrip()
            if (SELECTOR_CALL.search(prefix) or SELENIUM_CALL.search(prefix)) and css_or_xpath(value):
                yield locator_finding(path, src.line(index))
