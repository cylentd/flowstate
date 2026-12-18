"""Only committed Git vendor markings exempt dependencies from numeric-literal checks."""
import pytest

import land_gate
from test_magic_numbers import BARE, build, commit, gate, git


@pytest.mark.parametrize('attribute', ['linguist-vendored', 'linguist-vendored=true'])
def test_committed_vendor_markings_exempt_only_the_dependency(build, attribute):
    repo = build()
    commit(repo, {'.gitattributes': f'vendor/library.js {attribute}\n',
                  'vendor/library.js': 'function library(x) { return x * 42; }\n', 'src/app.py': BARE})
    code, lines = gate(repo)
    assert code == 1
    assert lines[0] == 'src/app.py:2: 42 in "return x * 42"'
    assert len(lines) == 2


@pytest.mark.parametrize('attribute', ['-linguist-vendored', 'linguist-vendored=false', '!linguist-vendored'])
def test_false_unset_and_unspecified_vendor_markings_are_checked(build, attribute):
    repo = build()
    commit(repo, {'.gitattributes': f'vendor/library.py {attribute}\n', 'vendor/library.py': BARE})
    code, lines = gate(repo)
    assert code == 1
    assert lines[0] == 'vendor/library.py:2: 42 in "return x * 42"'


def test_a_vendor_directory_name_alone_does_not_grant_an_exemption(build):
    repo = build()
    commit(repo, {'vendor/library.py': BARE})
    code, lines = gate(repo)
    assert code == 1
    assert lines[0] == 'vendor/library.py:2: 42 in "return x * 42"'


@pytest.mark.parametrize('staged', [False, True])
def test_uncommitted_vendor_markings_cannot_change_the_head_audit(build, staged):
    repo = build()
    commit(repo, {'vendor/library.py': BARE})
    (repo / '.gitattributes').write_text('vendor/library.py linguist-vendored\n', encoding='utf-8')
    if staged:
        git(repo, 'add', '.gitattributes')
    code, lines = gate(repo)
    assert code == 1
    assert lines[0] == 'vendor/library.py:2: 42 in "return x * 42"'


def test_nested_attributes_and_paths_with_spaces_are_resolved_by_git(build):
    repo = build()
    commit(repo, {'vendor/.gitattributes': '*.py linguist-vendored\n', 'vendor/a library.py': BARE})
    code, lines = gate(repo)
    assert code == 0, lines
    assert lines == ['ok: no magic numbers in 0 added lines']


def test_vendor_classification_does_not_exempt_any_other_source_gate():
    assert land_gate.classify('vendor/library.js', land_gate.parse_config({})) == 'source'


@pytest.mark.parametrize('attribute_source', ['repository-info', 'configured-file'])
def test_uncommitted_local_attributes_cannot_grant_an_exemption(build, attribute_source):
    repo = build()
    commit(repo, {'vendor/library.py': BARE})
    attributes = repo / '.git' / 'info' / 'attributes' if attribute_source == 'repository-info' else repo / 'local-attributes'
    attributes.parent.mkdir(parents=True, exist_ok=True)
    attributes.write_text('vendor/library.py linguist-vendored\n', encoding='utf-8')
    git(repo, 'config', 'core.attributesFile', str(repo / 'local-attributes'))
    code, lines = gate(repo)
    assert code == 1
    assert lines[0] == 'vendor/library.py:2: 42 in "return x * 42"'
