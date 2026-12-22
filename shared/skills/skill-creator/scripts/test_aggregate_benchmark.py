"""Contract tests for reliability in generated skill benchmark reports."""

import json

import pytest

from .aggregate_benchmark import generate_benchmark, generate_markdown


@pytest.fixture
def receipt(tmp_path):
    def write(case, config, attempt, passed, total=2):
        run = tmp_path / f"eval-{case}" / config / f"run-{attempt}"
        run.mkdir(parents=True)
        summary = dict(passed=passed, failed=total - passed, total=total,
                       pass_rate=passed / total if total else 1)
        (run / "grading.json").write_text(json.dumps({"summary": summary}), encoding="utf-8")
    return write


def test_grouped_metrics_distinguish_equal_assertion_averages(tmp_path, receipt):
    for config, outcomes in {"stable": ((2, 2, 2), (1, 1, 1)),
                             "mixed": ((2, 2, 1), (1, 1, 2))}.items():
        for case, trials in enumerate(outcomes):
            for attempt, passed in enumerate(trials, 1):
                receipt(case, config, attempt, passed)
    report = generate_benchmark(tmp_path)
    stable, mixed = (report["reliability"]["configurations"][name] for name in ("stable", "mixed"))
    assert report["run_summary"]["stable"]["pass_rate"] == report["run_summary"]["mixed"]["pass_rate"]
    assert (stable["pass_at_1"], stable["pass_at_k"], stable["pass_all_k"]) == (1, 1, 1)
    assert (mixed["pass_at_1"], mixed["pass_at_k"], mixed["pass_all_k"]) == (1, 2, 0)
    assert "| Stable | 6/6 | 1/2 | 1/2 | 1/2 |" in generate_markdown(report)


def test_missing_and_empty_grades_withhold_grouped_metrics(tmp_path, receipt):
    receipt(0, "baseline", 1, 2)
    receipt(0, "baseline", 2, 2)
    receipt(0, "baseline", 3, 0, total=0)
    (tmp_path / "eval-1").mkdir()
    report = generate_benchmark(tmp_path)
    reliability = report["reliability"]["configurations"]["baseline"]
    assert report["run_summary"]["baseline"]["pass_rate"]["mean"] == 1
    assert (reliability["graded"], reliability["expected"]) == (2, 6)
    assert (reliability["pass_at_1"], reliability["pass_at_k"], reliability["pass_all_k"]) == (None, None, None)
    assert "| Baseline | 2/6 | Incomplete | Incomplete | Incomplete |" in generate_markdown(report)


def test_one_planned_attempt_uses_only_first_receipt(tmp_path, receipt):
    receipt(0, "baseline", 1, 2)
    receipt(0, "baseline", 2, 0)
    report = generate_benchmark(tmp_path, attempts=1)
    reliability = report["reliability"]["configurations"]["baseline"]
    assert report["metadata"]["runs_per_configuration"] == 1
    assert (reliability["graded"], reliability["expected"]) == (1, 1)
    assert (reliability["pass_at_1"], reliability["pass_at_k"], reliability["pass_all_k"]) == (1, 1, 1)


def test_grade_missing_failure_count_does_not_certify_pass(tmp_path, receipt):
    receipt(0, "baseline", 1, 2)
    path = tmp_path / "eval-0/baseline/run-1/grading.json"
    path.write_text(json.dumps({"summary": {"passed": 2, "total": 2, "pass_rate": 1}}), encoding="utf-8")
    report = generate_benchmark(tmp_path, attempts=1)
    reliability = report["reliability"]["configurations"]["baseline"]
    assert reliability["graded"] == 0
    assert reliability["pass_all_k"] is None
