#!/usr/bin/env python3
"""The land gate's `diff-assertions` check: a test file may not lose an assertion or gain a skip.

    diff_assertions.py [--repo PATH] [--base origin/main]

Compares each changed test file at HEAD with the merge base of the base ref and HEAD. Exit 0 pass,
1 a finding, 2 a git error or a test file that does not parse.

  REMOVED_ASSERT  a test has fewer assertions than at the merge base (a deleted test counts as 0).
                  A commit line `Assertion-Removed: <reason>` in base..HEAD states why and passes it.
  NEW_SKIP        a skip, xfail or todo marker the merge base did not have. No trailer excuses it.
                  Skips are counted per file, so removing one skip and adding another nets zero
                  (accepted for a count gate).

Counted per test: Python `assert`, `pytest.raises`/`warns` and `assert*` calls; JS/TS `assert(...)`,
`assert.x(...)` and `assertNear*(...)`. A test file is one the land gate's `tests` globs match.
"""
import argparse
import ast
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import land_gate as gate  # noqa: E402

PY_EXT = {".py"}
JS_EXT = {".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"}
TRAILER = re.compile(r"\s*Assertion-Removed:[ \t]*(\S.*)$", re.IGNORECASE)
PY_SKIPS = {"skip", "skipif", "skipIf", "skipUnless", "xfail", "importorskip"}
PY_SKIP_CALL = "skipTest"  # self.skipTest(...), whatever the owner
PY_SKIP_OWNERS = {"pytest", "mark", "unittest"}
RAISES = {"raises", "warns"}
JS_SKIP = re.compile(r"\.(?:skip|todo)\s*\(|\b(?:skip|todo)\s*:|(?<![\w.$])(?:xit|xtest|xdescribe)\s*\(")
JS_TEST = re.compile(r"(?<![\w.$])(?:test|it)(?:\.\w+)?\s*\(\s*(['\"`])(.*?)\1")
JS_ASSERT = re.compile(r"\bassert(?:\.\w+)?\s*\(|\bassertNear\w*\s*\(")


def _call_name(node):
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    if isinstance(node.func, ast.Name):
        return node.func.id
    return ""


def _py_count(func):
    n = 0
    for node in ast.walk(func):
        if isinstance(node, ast.Assert):
            n += 1
        elif isinstance(node, ast.Call):
            name = _call_name(node)
            n += name in RAISES or name.startswith("assert")
    return n


def _py_tests(tree, prefix=""):
    found = {}
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            found[prefix + node.name] = _py_count(node)
        elif isinstance(node, ast.ClassDef):
            found.update(_py_tests(node, prefix + node.name + "."))
    return found


def assertions_by_test(text, lang):
    """{test name: assertion count}; SyntaxError when Python text does not parse."""
    if lang == "py":
        return _py_tests(ast.parse(text))
    starts = list(JS_TEST.finditer(text))
    found = {}
    for i, m in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
        found[m.group(2)] = found.get(m.group(2), 0) + len(JS_ASSERT.findall(text[m.end():end]))
    return found


def removed_assertions(base, head, lang):
    """[(test, before, after)] for each test at `base` that has fewer assertions in `head`."""
    if base is None:
        return []
    before = assertions_by_test(base, lang)
    after = assertions_by_test(head, lang) if head is not None else {}
    return [(name, n, after.get(name, 0)) for name, n in before.items() if after.get(name, 0) < n]


def skip_count(text, lang):
    if lang == "js":
        return len(JS_SKIP.findall(text))
    n = 0
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Attribute) and node.attr == PY_SKIP_CALL:
            n += 1
        elif isinstance(node, ast.Attribute) and node.attr in PY_SKIPS:
            owner = node.value
            n += (isinstance(owner, ast.Name) and owner.id in PY_SKIP_OWNERS) or (
                isinstance(owner, ast.Attribute) and owner.attr in PY_SKIP_OWNERS)
    return n


def added_skips(base, head, lang):
    if head is None:
        return 0
    return max(0, skip_count(head, lang) - (skip_count(base, lang) if base else 0))


def language(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in PY_EXT:
        return "py"
    return "js" if ext in JS_EXT else None


def _blob(root, ref, path):
    try:
        return gate.git(root, "show", f"{ref}:{path}")
    except gate.GitError:
        return None


def gate_check(root, base, config):
    """land_gate interface: (code, lines)."""
    root = str(root)
    try:
        cfg = gate.parse_config(config)
        gate.git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}")
    except gate.GitError:
        return 2, [f"git error: unknown base ref '{base}' (fetch it, or pass --base)"]
    except ValueError as exc:
        return 2, [str(exc)]
    try:
        fork = gate.git(root, "merge-base", base, "HEAD").strip()
        names = gate.git(root, "diff", "--no-renames", "--name-only", "-z", fork, "HEAD")
        log = gate.git(root, "log", f"{fork}..HEAD", "--format=%B")
    except gate.GitError as exc:
        return 2, [f"git error: {exc}"]
    reasons = [m.group(1).strip() for m in map(TRAILER.match, log.splitlines()) if m]
    paths = [gate.normalise(p) for p in names.split("\0") if p]
    findings, removed_any = [], False
    for path in paths:
        lang = language(path)
        if lang is None or gate.classify(path, cfg) != "test":
            continue
        base_text, head_text = _blob(root, fork, path), _blob(root, "HEAD", path)
        try:
            removed = removed_assertions(base_text, head_text, lang)
            skips = added_skips(base_text, head_text, lang)
        except SyntaxError as exc:
            return 2, [f"{path} does not parse: {exc}"]
        for name, before, after in removed:
            removed_any = True
            if not reasons:
                findings.append(f"{path}: REMOVED_ASSERT {name} {before} -> {after}")
        if skips:
            findings.append(f"{path}: NEW_SKIP {skips} added")
    lines = []
    if removed_any and reasons:
        lines.append("removed assertions accepted, reason: " + "; ".join(reasons))
    if findings:
        fix = "Fix: restore the assertion or the test, enable the skipped test, or for a removal add"
        return 1, lines + findings + [fix, "  Assertion-Removed: <reason>  to a commit message"]
    return 0, lines + ["clean: no assertion removed, no skip added"]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Fail on a removed assertion or a new skip in a test file.")
    ap.add_argument("--repo", default=".", help="repository path (default: current directory)")
    ap.add_argument("--base", default="origin/main", help="base ref (default: origin/main)")
    args = ap.parse_args(argv)
    try:
        root = gate.toplevel(args.repo)
        config = gate.read_json(root)
    except (gate.GitError, ValueError) as exc:
        print(f"diff_assertions: {exc}", file=sys.stderr)
        return 2
    code, lines = gate_check(root, args.base, config)
    for line in lines:
        print(line, file=sys.stderr if code == 2 else sys.stdout)
    return code


if __name__ == "__main__":
    sys.exit(main())
