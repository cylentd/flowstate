"""The generic skill names no project, machine path, process id, commit or issue; a project keeps those outside this repo."""
import importlib.util
import json
import re
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parents[1]
LEAK_SCAN = SKILL.parents[2] / 'scripts' / 'leak_scan.py'
THIS_FILE = Path(__file__).resolve()
SUFFIXES = {'.py', '.md', '.js', '.json', '.txt'}
CONFIG = Path.home() / '.flowstate' / 'config.json'
LEAKS = {
    'machine path': r'/Users/|/home/|(?<![\w.])~/|\.t3/worktrees|\.agent-land|C:\\Users',
    'process id': r'\bPID\b\W{0,3}\d+',
    'commit sha': r'\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b',
    'issue or pull number': r'(?<![\w&:;"\'=#])#\d+\b|(?i:\bissues?\W{1,3}\d{2,})',
}


def private_names_pattern(names):
    return '(?i:' + '|'.join(re.escape(name) for name in names) + ')'


def configured_private_names():
    if not CONFIG.exists():
        return []
    return json.loads(CONFIG.read_text()).get('private_names', [])


def generic_files():
    return [path for path in SKILL.rglob('*')
            if path.is_file() and path.suffix in SUFFIXES
            and path.resolve() != THIS_FILE and '__pycache__' not in path.parts and '.pytest_cache' not in path.parts]


@pytest.mark.parametrize('kind', LEAKS)
def test_the_generic_skill_has_no_project_specific_text(kind):
    found = [f'{path.relative_to(SKILL)}:{number}' for path in generic_files()
             for number, line in enumerate(path.read_text().splitlines(), 1) if re.search(LEAKS[kind], line)]
    assert found == []


def test_no_configured_private_name_appears_in_the_skill():
    names = configured_private_names()
    if not names:
        pytest.skip('no private_names list in ~/.flowstate/config.json')
    pattern = private_names_pattern(names)
    found = [f'{path.relative_to(SKILL)}:{number}' for path in generic_files()
             for number, line in enumerate(path.read_text().splitlines(), 1) if re.search(pattern, line)]
    assert found == []


def test_the_private_name_pattern_matches_a_synthetic_name():
    assert re.search(private_names_pattern(['Acme.Corp']), 'the acme.corp café')


def test_the_scan_sees_the_skill_files():
    names = {path.name for path in generic_files()}
    assert {'SKILL.md', 'bounty.py', 'crew.md'} <= names


def test_the_generic_tree_carries_no_project_material():
    assert [(SKILL / name).exists() for name in ('examples', 'receipts')] == [False, False]


def test_the_repo_leak_scan_finds_nothing_in_the_skill_tree():
    spec = importlib.util.spec_from_file_location('repo_leak_scan', LEAK_SCAN)
    scanner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scanner)
    assert scanner.scan_for_leaks(SKILL) == []


def test_the_crew_has_a_monkey_tester():
    assert '`monkey`' in (SKILL / 'references' / 'crew.md').read_text()


@pytest.mark.parametrize('kind,sample', [
    ('machine path', '/Users/someone/x'), ('machine path', '/home/someone/x'), ('machine path', 'see ~/notes'),
    ('process id', 'PID 4242'),
    ('commit sha', 'rev deadbee1'), ('issue or pull number', 'see #1234'),
])
def test_each_leak_pattern_matches_a_sample(kind, sample):
    assert re.search(LEAKS[kind], sample)
