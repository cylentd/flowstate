import pytest

import mutate_trials
from test_mutate_gate import mutate, write

TEST_FILE = "tests/test_calc.py"
TEST_ID = f"{TEST_FILE}::test_values"


def patch_coverage(monkeypatch, contexts):
    monkeypatch.setattr(mutate_trials, "collect", lambda *args: (0, "", contexts))


@pytest.fixture
def covered_first_line_only(monkeypatch):
    # coverage.py reports a multi-line statement on its first line only
    patch_coverage(monkeypatch, {1: [TEST_ID]})


def score(tmp_path, source, lines, run=lambda files: 0):
    write(tmp_path, {"calc.py": source})
    return mutate.mutate_file("calc.py", tmp_path, lines, None, run, ([TEST_FILE], False), coverage_context=True)


def test_a_continuation_line_is_scored_with_the_tests_of_the_statement_first_line(tmp_path, covered_first_line_only):
    tried = []

    def kill(files):
        tried.append(files)
        return 1

    report = score(tmp_path, "VALUES = [\n    1,\n    2,\n]\n", {2, 3}, kill)
    assert (report["mutants"], report["killed"], tried[-1]) == (2, 2, [TEST_ID])


def test_a_continuation_mutant_no_test_catches_survives(tmp_path, covered_first_line_only):
    report = score(tmp_path, "VALUES = [\n    1,\n    2,\n]\n", {2, 3})
    assert (report["mutants"], len(report["survived"])) == (2, 2)


def test_a_continuation_line_whose_statement_has_no_tests_survives(tmp_path, monkeypatch):
    patch_coverage(monkeypatch, {4: [TEST_ID]})
    report = score(tmp_path, "VALUES = [\n    1,\n]\nOTHER = 1\n", {2}, lambda files: 1)
    assert (report["mutants"], len(report["survived"])) == (1, 1)


def test_the_report_counts_the_continuation_mutants_scored_by_their_statement(tmp_path, covered_first_line_only):
    report = score(tmp_path, "VALUES = [\n    1,\n    2,\n]\n", {2, 3})
    assert report["continuation_scored"] == 2


def test_the_first_line_of_the_literal_is_not_counted_as_a_continuation(tmp_path, covered_first_line_only):
    report = score(tmp_path, "VALUES = [1,\n    x]\n", {1})
    assert (report["mutants"], report["continuation_scored"]) == (1, 0)


def test_a_literal_inside_a_multiline_call_anchors_to_the_statement_first_line(tmp_path):
    write(tmp_path, {"calc.py": "VALUES = dict(\n    a=[\n        1,\n    ],\n)\n"})
    anchors = mutate_trials.literal_continuations(tmp_path / "calc.py")
    assert anchors == {2: 1, 3: 1, 4: 1}
