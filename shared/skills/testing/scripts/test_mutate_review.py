import json
import pathlib
import sys
import types

import pytest

import mutate_coverage
import mutate_trials
from honest_tests import check_text
from test_mutate_gate import fresh_state, mutate, repo, write


@pytest.mark.parametrize('path,comments', [
    ('test_calc.py', '# if the cache is cold:\n# for each row we check:\n# if cache.is_cold():'),
    ('calc.spec.ts', '// for example:\n// with a cold cache:\n// expect(cache).toBeCold();'),
])
def test_comment_headers_need_code_syntax(path, comments):
    assert [item.line for item in check_text(path, comments, authoring=True) if item.code == 'COMMENTED_CODE'] == [3]


def test_ordinary_c6_fails_below_floor_without_writing(repo):
    config = json.dumps({'mutate': {'c6': True, 'floor': 80}})
    write(repo, {'.testing.json': config})
    assert mutate.main(['--repo', str(repo), '--base', 'base', '--floor', '0'], run=lambda files: 0) == 1
    assert (repo / '.testing.json').read_text() == config


@pytest.mark.parametrize('elapsed,expected', [(0.1, 1), (10, 4)])
def test_scaled_timeout_bounds(tmp_path, elapsed, expected):
    write(tmp_path, {'calc.py': 'value = 1\n'})
    def run(files):
        return 0
    timed = []
    run.timeout_s = 4
    run.with_timeout = lambda files, seconds: timed.append(seconds) or 1
    ticks = iter([0, elapsed])
    mutate.mutate_file('calc.py', tmp_path, None, 1, run, (['test_calc.py'], False), clock=lambda: next(ticks),
                       scaled_timeout=True)
    assert timed == [expected]


CONTEXTS = ['a::one|setup', 'a::one|run', 'a::two|teardown', 'ignored|other', '']


class FakeCoverageData:
    """The slice of coverage.CoverageData that read_contexts uses, so the tests need no coverage install."""
    def __init__(self, basename):
        self.basename = basename

    def read(self):
        pass

    def measured_files(self):
        return ['src/calc.py', 'else/calc.py']

    def contexts_by_lineno(self, name):
        return {1: CONTEXTS}


@pytest.fixture
def coverage_runner(monkeypatch):
    package = types.ModuleType('coverage')
    package.CoverageData = FakeCoverageData
    errors = types.ModuleType('coverage.exceptions')
    errors.CoverageException = Exception
    monkeypatch.setitem(sys.modules, 'coverage', package)
    monkeypatch.setitem(sys.modules, 'coverage.exceptions', errors)
    monkeypatch.setattr(mutate_coverage, 'find_spec', lambda name: True)
    def run(files):
        return 0
    def baseline(files, *, extra, environment):
        pathlib.Path(environment['COVERAGE_FILE']).write_text('')
        return 0, ''
    run.coverage_baseline = baseline
    return run


def test_coverage_contexts_match_path_and_pytest_phases(tmp_path, coverage_runner):
    result = mutate_coverage.collect(coverage_runner, [], tmp_path, tmp_path / 'src/calc.py')
    assert result == (0, '', {1: ['a::one', 'a::two']})


def test_coverage_warns_when_file_not_measured(tmp_path, coverage_runner):
    write(tmp_path, {'calc.py': 'value = 1\n'})
    result = mutate.mutate_file('calc.py', tmp_path, None, 1, coverage_runner, (['test_calc.py'], False), coverage_context=True)
    assert 'not measured' in result.get('coverage_notice', '')
    assert result['killed'] == 0


def test_import_time_lines_keep_an_empty_context_entry(tmp_path, coverage_runner, monkeypatch):
    monkeypatch.setattr(FakeCoverageData, 'contexts_by_lineno', lambda self, name: {1: CONTEXTS, 2: ['']})
    result = mutate_coverage.collect(coverage_runner, [], tmp_path, tmp_path / 'src/calc.py')
    assert result == (0, '', {1: ['a::one', 'a::two'], 2: []})


def test_line_with_only_import_time_context_uses_the_original_selection(tmp_path, monkeypatch):
    write(tmp_path, {'calc.py': 'LIMIT = 1\n'})
    monkeypatch.setattr(mutate_trials, 'collect', lambda *args: (0, '', {1: []}))
    calls = []
    tests = ['tests/test_a.py', 'tests/test_b.py']
    report = mutate.mutate_file('calc.py', tmp_path, {1}, 1, lambda files: calls.append(files) or 1,
                                (tests, False), coverage_context=True)
    assert calls == [tests]
    assert report['killed'] == 1
    assert 'per_test' not in report


def test_line_missing_from_coverage_still_gets_no_tests(tmp_path, monkeypatch):
    write(tmp_path, {'calc.py': 'LIMIT = 1\n'})
    monkeypatch.setattr(mutate_trials, 'collect', lambda *args: (0, '', {7: ['tests/test_calc.py::test_a']}))
    calls = []
    mutate.mutate_file('calc.py', tmp_path, {1}, 1, lambda files: calls.append(files) or 1,
                       (['tests/test_calc.py'], False), coverage_context=True)
    assert calls == []


def test_unrecognized_coverage_context_flag_falls_back(monkeypatch, tmp_path):
    monkeypatch.setattr(mutate_coverage, 'find_spec', lambda name: True)
    def run(files):
        return 0
    run.coverage_baseline = lambda *args, **kwargs: (4, 'unrecognized arguments: --cov-context=test')
    assert mutate_coverage.collect(run, [], tmp_path, tmp_path / 'src.py') is None
