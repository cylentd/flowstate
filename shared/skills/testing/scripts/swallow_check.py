#!/usr/bin/env python3
"""Flag silent error swallowing: the land gate's `swallow` check, on Python source a branch adds or changes.

A review rollup of 217 design_deviation FAILs (2026-11-29 to 2026-12-10) shows silent fallbacks recurring: an
error is caught and dropped, so the caller sees a wrong default instead of a failure. This finds the mechanical
form: an `except` handler whose whole body is `pass` or `...`, on a line the branch adds. A deliberate drop ends
the handler with `# swallow-ok: <reason>`. Before FAIL_AFTER it warns and passes; code on the base is never judged.
Tests are not judged; a test may drop an error on purpose.
"""
import ast
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import land_gate as gate  # noqa: E402
import magic_numbers  # noqa: E402

# Warn-only window for a new lint: the same shape as magic's fail_after, one month after it landed (2026-12-10).
FAIL_AFTER = datetime.date(2027, 1, 10)
ALLOW = re.compile(r"#\s*swallow-ok:\s*\S")
MESSAGE = "silent except: the handler only passes; log it, re-raise, or add '# swallow-ok: <reason>'"


def _silent(handler):
    return all(isinstance(n, ast.Pass) or (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                                           and n.value.value is Ellipsis) for n in handler.body)


def find(root, base, config):
    """(findings, source files judged) for handlers the branch adds."""
    cfg = gate.parse_config(config)
    added = magic_numbers.added_lines(root, base)
    found, judged = [], 0
    for rel, wanted in sorted(added.items()):
        path = os.path.join(root, rel)
        if not (rel.endswith(".py") and gate.classify(rel, cfg) == "source" and os.path.isfile(path)):
            continue
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):  # the lint check reports it
            continue
        judged += 1
        lines = text.splitlines()
        for node in ast.walk(tree):
            span = range(node.lineno, node.end_lineno + 1) if isinstance(node, ast.ExceptHandler) else ()
            if not (span and wanted.intersection(span) and _silent(node)):
                continue
            if not any(ALLOW.search(lines[n - 1]) for n in span):
                found.append(f"{rel}:{node.lineno}: {MESSAGE}")
    return sorted(found), judged


def gate_check(root, base, config, today=None):
    """land_gate interface: (code, lines). Findings fail on or after FAIL_AFTER, warn before it."""
    today = today or datetime.date.today()
    try:
        found, judged = find(str(root), base, config)
        gate.changed_paths(str(root), base)  # an unknown base must be an error, not an empty diff
    except gate.GitError as exc:
        return 2, [f"git error: {exc}"]
    except ValueError as exc:
        return 2, [str(exc)]
    if not found:
        return 0, [f"ok: no silent except handlers in {judged} changed source files"]
    return (1 if today >= FAIL_AFTER else 0), found
