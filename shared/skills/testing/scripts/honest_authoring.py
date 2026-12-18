"""Mechanical URL and test-body length checks from framework/rulebook.md §4.11."""
import ast
import re

from honest_core import Finding, Source, match_close
from honest_code import COMMENTED_CODE, RAW_LOCATOR, python_code_findings, text_code_findings
from honest_python import function_spans
from honest_text import JAVA_TEST, JS_BLOCK, PLAIN_CHAIN, java_annotation_args, java_method_body

MAX_BODY_LINES = 30  # Rulebook 4.7.1's default before approved exemplars set a repository limit.
LITERAL_URL = "LITERAL_URL"
OVER_BUDGET = "OVER_BUDGET"
AUTHORING_CODES = {LITERAL_URL, OVER_BUDGET, COMMENTED_CODE, RAW_LOCATOR}
WEB_URL = re.compile(r"\b(?:https?|wss?|ftp)://[^\s/'\"<>]+", re.I)
PY_TEST = re.compile(r"^test(_|[A-Z])")
JS_CALLBACK = re.compile(r"(?:=>\s*|\bfunction\s*\w*\s*\([^)]*\)\s*)\{")


def url_finding(path, line, value, owner=""):
    if WEB_URL.search(value):
        return Finding(path, line, LITERAL_URL, "literal URL; read it from configuration or a fixture", owner)
    return None


def length_finding(path, line, count, owner=""):
    if count > MAX_BODY_LINES:
        return Finding(path, line, OVER_BUDGET, f"test body exceeds {MAX_BODY_LINES} lines", owner)
    return None


def python_findings(path, text):
    tree = ast.parse(text)
    yield from python_code_findings(path, text, tree)
    spans = function_spans(tree)
    docstrings = {node.body[0].value for node in ast.walk(tree)
                  if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                  and ast.get_docstring(node, clean=False) is not None}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in docstrings:
            owner = next((name for first, last, name in spans if first <= node.lineno <= last), None)
            if owner:
                yield url_finding(path, node.lineno, node.value, owner)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and PY_TEST.match(node.name):
            first = node.body[0].lineno
            yield length_finding(path, node.lineno, node.end_lineno - first + 1, node.name)


def js_bodies(src):
    for match in JS_BLOCK.finditer(src.masked):
        name, chain = match.groups()
        if name not in {"it", "test", "specify"} or not set(chain.split(".")) <= PLAIN_CHAIN:
            continue
        close = match_close(src.masked, match.end() - 1)
        callback = JS_CALLBACK.search(src.masked, match.end(), close) if close != -1 else None
        if callback:
            start = callback.end() - 1
            end = match_close(src.masked, start)
            if end != -1:
                yield match.start(), start, end


def java_bodies(src):
    for match in JAVA_TEST.finditer(src.masked):
        close, _ = java_annotation_args(src, match)
        body = java_method_body(src.masked, close + 1 if close else match.end())
        if body:
            start, end = body
            yield start, start, end


def text_findings(path, text, lang):
    strings = []
    comments = []
    src = Source(text, lang, lambda index, value: strings.append((index, value)),
                 lambda index, value: comments.append((index, value)))
    yield from text_code_findings(path, src, strings, comments)
    for idx, value in strings:
        yield url_finding(path, src.line(idx), value)
    bodies = js_bodies(src) if lang == "js" else java_bodies(src)
    for declaration, start, end in bodies:
        body = text[start + 1:end].strip()
        yield length_finding(path, src.line(declaration), len(body.splitlines()))


def authoring_findings(path, text, lang):
    candidates = python_findings(path, text) if lang == "py" else text_findings(path, text, lang)
    return [finding for finding in candidates if finding is not None]
