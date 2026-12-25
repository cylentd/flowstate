"""Exercise the public pre-review CLI against disposable, offline git branches."""
import os
import runpy
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

SKILLS = Path(__file__).resolve().parents[2]
SCRIPT = SKILLS / 'review-panel/scripts/precheck.py'
GATE = Path('shared/skills/testing/scripts/land_gate.py')
ACS = '- [ ] AC-817.1: Handle a clean branch\n2. Preserve the scope boundary\n'
REPORT = 'AC-817.1 and preserve the scope boundary.\n## Self-check\n- Gate: PASS\n- Docs: none: no public contract changed.\n'


def git(repo, *args):
    return subprocess.run(['git', '-C', repo, *args], check=True, capture_output=True)


def put(root, name, content):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8')


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', os.devnull)
    monkeypatch.setenv('AGENT_LAND_HOME', str(tmp_path / 'logs'))
    tree = tmp_path / 'work'
    tree.mkdir()
    git(tree, 'init', '-b', 'base')
    git(tree, 'config', 'user.name', 'Fixture')
    git(tree, 'config', 'user.email', 'fixture@example.invalid')
    put(tree, 'README.md', 'base\n')
    put(tree, '.testing.json', '{"verdict":{"required":true},"magic":{"fail_after":"2000-01-01"}}')
    git(tree, 'add', '.')
    git(tree, 'commit', '-m', 'base')
    git(tree, 'switch', '-c', 'worker')
    put(tree, GATE, 'import sys\nsys.exit(0)\n')
    return tree


def check(repo, acs=ACS, report=REPORT, scopes=('src/**',), base='base'):
    if isinstance(acs, bytes):
        (repo.parent / 'acs').write_bytes(acs)
    elif acs is not None:
        put(repo.parent, 'acs', acs)
    put(repo.parent, 'report', report)
    args = [sys.executable, SCRIPT, '--repo', repo, '--base', base,
            '--acs', repo.parent / 'acs', '--report', repo.parent / 'report']
    for scope in scopes:
        args.extend(['--scope', scope])
    return subprocess.run(args, capture_output=True, text=True, encoding='utf-8')


def actual_branch(repo, bad):
    shutil.copytree(SKILLS / 'testing/scripts', (repo / GATE).parent, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns('test_*.py', '__pycache__'))
    put(repo, 'src/calc.py', 'def scale(n):\n    return n * ' + ('37' if bad else '2') + '\n')
    put(repo, 'tests/test_calc.py', 'from src.calc import scale\ndef test_scale():\n    assert scale(1) == 2\n')
    git(repo, 'add', 'src', 'tests')
    if bad:
        put(repo, 'other file.md', 'outside\n')
        git(repo, 'add', 'other file.md')
    git(repo, 'commit', '-m', 'fixture change')
    return check(repo, scopes=('src/*.py', 'tests/**'))


def test_actual_gate_and_scope_together(repo):
    result = actual_branch(repo, bad=True)
    assert result.returncode == 1, result.stderr
    assert 'magic' in result.stdout and '37' in result.stdout
    assert 'other file.md' in result.stdout


def test_clean_branch_without_verdict_passes(repo):
    result = actual_branch(repo, bad=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'pass' in result.stdout.lower()


def test_scope_uses_both_sides_of_rename_and_segment_globs(repo):
    put(repo, 'src/deep/name.md', 'base\n')
    git(repo, 'rm', 'README.md')
    git(repo, 'add', 'src')
    git(repo, 'commit', '-m', 'rename')
    result = check(repo, scopes=('src/*.md',))
    assert result.returncode == 1
    assert 'README.md' in result.stdout and 'src/deep/name.md' in result.stdout


def test_missing_acs_are_reported_without_prefix_matches(repo):
    result = check(repo, report=REPORT.replace('AC-817.1', 'AC-817.10').replace('scope boundary', 'branch'))
    assert result.returncode == 1
    assert 'AC-817.1' in result.stdout and 'Preserve the scope boundary' in result.stdout


@pytest.mark.parametrize('block,reason', [('', 'missing self-check block'), ('## Self-check\n## Notes\ngreen', 'empty self-check block'),
    ('**Self-check:**\n- magic: FAIL', 'magic'), ('Self-check:\n- ❌ freeze', 'freeze'),
    ('## Self-check\n- Docs: **none**.', 'none')])
def test_rejects_incomplete_self_check(repo, block, reason):
    result = check(repo, report=REPORT.split('##')[0] + block)
    assert result.returncode == 1
    assert reason in result.stdout.lower()


@pytest.mark.parametrize('kwargs,reason', [({'base': 'bad-ref'}, 'bad-ref'), ({'acs': '\n'}, 'ac'),
                                          ({'acs': None}, 'acs'), ({'acs': b'\xff'}, 'decode')])
def test_bad_inputs_are_setup_errors(repo, kwargs, reason):
    result = check(repo, **kwargs)
    assert result.returncode == 2
    assert reason in result.stderr.lower()


def test_gate_setup_failure_is_not_a_review_failure(repo):
    put(repo, GATE, 'import sys\nprint("broken configuration", file=sys.stderr)\nsys.exit(2)\n')
    result = check(repo)
    assert result.returncode == 2
    assert 'broken configuration' in result.stderr


@pytest.mark.parametrize('row', ['TDD: red then green', 'Gate: PASS except missing verdict (expected)',
                                  'TDD: 12 tests failed before implementation; all 12 now pass'])
def test_expected_history_is_not_a_red_check(repo, row):
    result = check(repo, report=REPORT + row + '\n')
    assert result.returncode == 0, result.stdout


def test_ac_can_be_cited_by_text_instead_of_id(repo):
    result = check(repo, report=REPORT.replace('AC-817.1', 'Handle a clean branch'))
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize('row', ['2 errors', '3 fails', '1 failing', 'FAILS', 'not run', 'skipped',
                                 '0 errors, 10 failures'])
def test_red_row_reports_its_reason(repo, row):
    result = check(repo, report=REPORT + row)
    assert result.returncode == 1
    assert '[self-check] FAIL: ' + row in result.stdout


def test_zero_failures_are_green(repo):
    result = check(repo, report=REPORT + '16 passed, 0 failed')
    assert result.returncode == 0, result.stdout


def test_directory_scope_is_recursive_but_not_a_string_prefix(repo):
    for path in ('src/a/b/file', 'src-old/file'):
        put(repo, path, 'change')
    git(repo, 'add', 'src', 'src-old')
    git(repo, 'commit', '-m', 'two trees')
    result = check(repo, scopes=('src',))
    assert result.returncode == 1
    assert result.stdout.splitlines()[0] == "[scope] FAIL: 'src-old/file'"


@pytest.mark.parametrize('path,scope,matched', [
    ('src', 'src/**', False), ('src/a', 'src/*/**', False), ('src/a', 'src/**/**', True),
    ('src/a', 'src/**', True), ('src/a/b', 'src/*/**', True), ('src/a', 'src/**/a', True),
])
def test_double_star_needs_a_segment_only_at_the_end(path, scope, matched):
    glob_match = runpy.run_path(str(SCRIPT))['glob_match']
    assert glob_match(tuple(path.split('/')), tuple(scope.split('/'))) is matched


def test_unexpected_exception_is_a_setup_error(repo, monkeypatch, capsys):
    main = runpy.run_path(str(SCRIPT))['main']

    def broken_gate(*args):
        raise RuntimeError('unexpected gate exception')

    monkeypatch.setitem(main.__globals__, 'land_gate', broken_gate)
    put(repo.parent, 'acs', ACS)
    put(repo.parent, 'report', REPORT)
    monkeypatch.setattr(sys, 'argv', [str(SCRIPT), '--repo', str(repo), '--base', 'base', '--scope', 'src',
                                      '--acs', str(repo.parent / 'acs'), '--report', str(repo.parent / 'report')])
    assert main() == 2
    assert 'unexpected gate exception' in capsys.readouterr().err
