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
PRIVATE_NAMES = json.loads(CONFIG.read_text(encoding='utf-8')).get('private_names', []) if CONFIG.exists() else []
PRIVATE_NAME_KIND = 'configured private name'
LEAKS = {
    'machine path': r'/Users/|/home/|(?<![\w.])~/|\.t3/worktrees|\.agent-land|C:\\Users',
    'process id': r'\bPID\b\W{0,3}\d+',
    'commit sha': r'\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b',
    'issue or pull number': r'(?<![\w&:;"\'=#])#\d+\b|(?i:\bissues?\W{1,3}\d{2,})',
}


def private_names_pattern(names):
    return '(?i:' + '|'.join(re.escape(name) for name in names) + ')'


def generic_files():
    return [path for path in SKILL.rglob('*')
            if path.is_file() and path.suffix in SUFFIXES
            and path.resolve() != THIS_FILE and '__pycache__' not in path.parts and '.pytest_cache' not in path.parts]


def scan_source(paths, pattern, *, root, redact=False):
    return [PRIVATE_NAME_KIND if redact else f'{path.relative_to(root)}:{number}'
            for path in paths
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1)
            if re.search(pattern, line)]


@pytest.mark.parametrize('kind', LEAKS)
def test_the_generic_skill_has_no_project_specific_text(kind):
    found = scan_source(generic_files(), LEAKS[kind], root=SKILL)
    assert found == []


def test_no_configured_private_name_appears_in_the_skill():
    found = (scan_source(generic_files(), private_names_pattern(PRIVATE_NAMES), root=SKILL, redact=True)
             if PRIVATE_NAMES else [])
    assert found == []


def test_the_private_name_pattern_matches_a_synthetic_name(tmp_path):
    path = tmp_path / 'sample.txt'
    path.write_text('the acmeXcorp café\nthe acme.corp café\n', encoding='utf-8')

    assert scan_source([path], private_names_pattern(['Acme.Corp']), root=tmp_path) == ['sample.txt:2']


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
def test_each_leak_pattern_matches_a_sample(kind, sample, tmp_path):
    path = tmp_path / 'sample.txt'
    path.write_text(f'generic text\n{sample}\n', encoding='utf-8')

    assert scan_source([path], LEAKS[kind], root=tmp_path) == ['sample.txt:2']
