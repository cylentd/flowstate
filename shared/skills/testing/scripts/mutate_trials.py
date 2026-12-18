"""Plan and time the test selections for one source file before writing mutants."""
import ast
from pathlib import Path

from mutate_coverage import collect
from mutate_select import MUTATE_DEFAULTS, runner_lang

TIMEOUT_FACTOR = 3  # Owner 2026-11-26, #790 a
MIN_TIMEOUT_S = 1  # #790: allow at least a second for process startup


LITERALS = (ast.List, ast.Tuple, ast.Dict, ast.Set)


def _anchor_literals(node, statement, anchors):
    for child in ast.iter_child_nodes(node):
        inner = child if isinstance(child, ast.stmt) else statement
        if isinstance(child, LITERALS) and inner is not None:
            first = max(child.lineno, inner.lineno + 1)
            anchors.update(dict.fromkeys(range(first, child.end_lineno + 1), inner.lineno))
        _anchor_literals(child, inner, anchors)


def literal_continuations(path):
    """{line: first line of its statement} for every line of a multi-line list, tuple, dict or set literal in a
    Python file that is not that statement's first line. Coverage names tests on a statement's first line only."""
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return {}
    anchors = {}
    _anchor_literals(tree, None, anchors)
    return anchors


class TrialPlan:
    def __init__(self, run, path, files, c6):
        self.run, self.files = run, files
        self.measured = bool(c6 and files and runner_lang(path, files) == "py"
                             and all("::" in item for item in files))
        self.contexts = None
        self.anchors = {}
        self.seconds = {}

    def anchored(self, line):
        """True when coverage names no test for the line itself but its statement's first line is the one to use."""
        return self.contexts is not None and line not in self.contexts and line in self.anchors

    def _covered_line(self, line):
        return self.anchors[line] if self.anchored(line) else line

    def import_only(self, line):
        """True when coverage saw the line run only at import time, so it names no test."""
        return self.contexts is not None and self.contexts.get(self._covered_line(line)) == []

    def per_test(self, line):
        return self.measured or (self.contexts is not None and not self.import_only(line))

    def selections(self, line):
        if self.contexts is not None:
            if self.import_only(line):
                return [self.files]
            return [[item] for item in self.contexts.get(self._covered_line(line), [])]
        return [[item] for item in dict.fromkeys(self.files)] if self.measured else [self.files]

    def timed_run(self, files):
        seconds = self.seconds.get(tuple(files))
        return self.run(files) if seconds is None else self.run.with_timeout(files, seconds)

    def prepare(self, root, path, mutants, report, late, clock, *, skip_known, coverage_context, scaled_timeout):
        original = self.read_coverage(root, path, report) if coverage_context and not self.measured else None
        if original and original[0]:
            return original
        if skip_known and self.files:
            if scaled_timeout:
                report["timeout_notice"] = "baseline timing unavailable; using configured timeout"
            return 0, ""
        if not scaled_timeout or not hasattr(self.run, "with_timeout"):
            return original or self.baseline(self.files)
        return self.time_selections(mutants, original, report, late, clock)

    def baseline(self, files):
        return self.run.baseline(files) if hasattr(self.run, "baseline") else (self.run(files), "")

    def time_selections(self, mutants, original, report, late, clock):
        selections = dict.fromkeys(tuple(files) for mutant in mutants for files in self.selections(mutant["line"]))
        if tuple(self.files) not in selections and original is None:
            original = self.baseline(self.files)
            if original[0]:
                return original
        for selected in selections:
            if late():
                report["budget_hit"] = True
                break
            started = clock()
            code, tail = self.baseline(list(selected))
            elapsed = clock() - started
            if code:
                return code, tail
            cap = getattr(self.run, "timeout_s", MUTATE_DEFAULTS["timeout_s"])
            self.seconds[selected] = max(MIN_TIMEOUT_S, min(TIMEOUT_FACTOR * elapsed, cap))
        return 0, ""

    def read_coverage(self, root, path, report):
        coverage = collect(self.run, self.files, root, path)
        if coverage is None or (not coverage[0] and coverage[2] is None):
            report["coverage_notice"] = "coverage source unavailable"
        if coverage is None:
            return None
        code, tail, self.contexts = coverage
        self.anchors = literal_continuations(path)
        if not code and self.contexts == {}:
            report["coverage_notice"] = "mutated file not measured by coverage"
        return code, tail
