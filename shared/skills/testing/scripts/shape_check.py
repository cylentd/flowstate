#!/usr/bin/env python3
"""Keep test code simple: the land gate's `shape` check, on Python test functions a branch adds or changes.

Code already on the base is never judged, so frozen tests need no backlog. A real exception ends its `def` line
with `# shape: allow <reason>`. It judges size and use, not design, and reads no JavaScript or TypeScript test.
"""
import ast
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import land_gate as gate  # noqa: E402

# Each budget is the 99th percentile of agent-config's test code on 2026-10-30: 1,190 tests and 279 helpers.
# A test had a median of 4 lines, 1 assert and 0 patches, so these stop outliers and leave normal tests alone.
MAX_LINES = 15
MAX_ASSERTS = 6
MAX_PATCHES = 3
PATCHERS = {"patch", "setattr", "setenv", "Mock", "MagicMock"}
TEST_FILE = re.compile(r"(^|/)(test_[^/]*|[^/]*_test|conftest)\.py$")
ALLOW = re.compile(r"#\s*shape:\s*allow\s+\S")
TOO_LONG = f"over {MAX_LINES} lines; split the behavior or move setup to a fixture"
TOO_MANY_ASSERTS = f"over {MAX_ASSERTS} asserts; one behavior per test"
TOO_MANY_PATCHES = f"over {MAX_PATCHES} patches; inject the boundary instead of patching internals"
USED_ONCE = "helper used once; inline it, abstraction starts at the third use"


def _functions(tree):
    """Every top-level function and class method, nested ones counting as part of their parent."""
    found = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            found += [n for n in node.body if isinstance(n, ast.FunctionDef)]
        elif isinstance(node, ast.FunctionDef):
            found.append(node)
    return found


def _is_fixture(fn):
    return any("fixture" in ast.dump(d) for d in fn.decorator_list)


def _is_patch(node):
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    return (func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)) in PATCHERS


def _reasons(fn, top_level, uses):
    nodes = list(ast.walk(fn))
    reasons = []
    if fn.end_lineno - fn.body[0].lineno + 1 > MAX_LINES:
        reasons.append(TOO_LONG)
    if sum(isinstance(n, ast.Assert) for n in nodes) > MAX_ASSERTS:
        reasons.append(TOO_MANY_ASSERTS)
    if sum(_is_patch(n) for n in nodes) > MAX_PATCHES:
        reasons.append(TOO_MANY_PATCHES)
    is_helper = top_level and not fn.name.startswith("test") and not _is_fixture(fn)
    if is_helper and uses.get(fn.name, 0) < 2:
        reasons.append(USED_ONCE)
    return reasons


def _parse(text):
    try:
        return ast.parse(text)
    except (SyntaxError, ValueError):  # the lint check reports it
        return None


def _old_functions(root, base, rel):
    try:
        tree = _parse(gate.git(root, "show", f"{base}:{rel}"))
    except gate.GitError:  # a file the base does not have
        return set()
    return {ast.dump(fn) for fn in _functions(tree)} if tree else set()


def find(root, base, config):
    """(findings, functions judged) for the branch's added or changed test functions."""
    cfg = gate.parse_config(config)
    merge_base = gate.git(root, "merge-base", base, "HEAD").strip()
    found, judged = [], 0
    for rel in gate.changed_paths(root, base):
        path = os.path.join(root, rel)
        if not (TEST_FILE.search(rel) and gate.classify(rel, cfg) == "test" and os.path.isfile(path)):
            continue
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        tree = _parse(text)
        if tree is None:
            continue
        lines, old = text.splitlines(), _old_functions(root, merge_base, rel)
        names = [n.id for n in ast.walk(tree) if isinstance(n, ast.Name)]
        uses = {name: names.count(name) for name in set(names)}
        top_level = {id(n) for n in tree.body}
        for fn in _functions(tree):
            if ast.dump(fn) in old or ALLOW.search(lines[fn.lineno - 1]):
                continue
            judged += 1
            found += [f"{rel}:{fn.lineno}: {fn.name}: {r}" for r in _reasons(fn, id(fn) in top_level, uses)]
    return found, judged


def gate_check(root, base, config):
    """land_gate interface: (code, lines)."""
    try:
        found, judged = find(str(root), base, config)
    except gate.GitError as exc:
        return 2, [f"git error: {exc}"]
    except ValueError as exc:
        return 2, [str(exc)]
    return (1, found) if found else (0, [f"ok: {judged} new or changed test functions within budget"])
