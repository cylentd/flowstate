import pytest

import mutate_trials
from test_mutate_gate import fresh_state, mutate, repo, write


@pytest.mark.parametrize("known", [True, False])
def test_no_baseline_only_skips_known_selection(repo, known):
    calls = []
    if not known:
        (repo / "tests/test_calc.py").unlink()
        write(repo, {"tests/test_other.py": "def test_other(): pass\n"})
    config = {"mutate": {"c6": True, "no_baseline": True, "max_total": 1}}
    code, _ = mutate.gate_check(repo, "base", config, run=lambda files: calls.append(files) or 0)
    assert code == 1
    assert calls == ([["tests/test_calc.py"]] if known else [[], []])


def test_coverage_scores_only_tests_touching_mutated_line(tmp_path, monkeypatch):
    write(tmp_path, {"calc.py": "def calc():\n    return 1\n"})
    test_file = "tests/test_calc.py"
    killer, other = f"{test_file}::test_kill", f"{test_file}::test_other"
    monkeypatch.setattr(mutate_trials, "collect", lambda *args: (0, "", {1: [other], 2: [killer]}))
    calls = []
    report = mutate.mutate_file("calc.py", tmp_path, {2}, 1, lambda files: calls.append(files) or 1,
                                ([test_file], False), coverage_context=True)
    assert calls == [[killer]]
    assert report["per_test"] == {killer: {"killed": 1, "mutants": 1, "survived": []}}


def test_missing_coverage_reports_unavailable_and_falls_back(repo):
    config = {"mutate": {"coverage_context": True, "max_total": 1}}
    calls = []
    code, lines = mutate.gate_check(repo, "base", config, run=lambda files: calls.append(files) or 0)
    assert code == 1
    assert "  coverage source unavailable" in lines
    assert calls == [["tests/test_calc.py"], ["tests/test_calc.py"]]


def test_mutant_timeout_is_three_times_selected_baseline(tmp_path):
    write(tmp_path, {"calc.py": "value = 1\n"})
    tests = ["test_calc.py::test_calc"]
    timed = []
    ticks = iter([10, 12])

    def run(files):
        return 0

    run.with_timeout = lambda files, seconds: timed.append((files, seconds)) or 1
    mutate.mutate_file("calc.py", tmp_path, None, 1, run, (tests, False), clock=lambda: next(ticks),
                       c6=True, scaled_timeout=True)
    assert timed == [(tests, 6)]
