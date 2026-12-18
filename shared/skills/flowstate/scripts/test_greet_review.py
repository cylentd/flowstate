import json
import os
import subprocess
from pathlib import Path

import pytest

import po_observe as po
from test_po_observe import NOW, turn


@pytest.fixture
def worktree(tmp_path):
    def git(*args):
        command = ['git', '-C', str(tmp_path), '-c', 'commit.gpgsign=false',
                   '-c', f'core.hooksPath={tmp_path / "no-hooks"}', *args]
        result = subprocess.run(command, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr

    git('init', '-q')
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
        'commit', '--allow-empty', '-qm', 'base')
    tree = tmp_path / 'review'
    git('worktree', 'add', '-qb', 'app-launch', str(tree))
    return tree


@pytest.fixture
def verdict_items(tmp_path, worktree, request):
    records = tmp_path / 'verdicts'
    records.mkdir()
    legacy = request.param == 'legacy'
    record = dict(repo=str(worktree), branch='app-launch', by='reviewer', verdict='pass',
                  time='2026-11-19T18:00:00Z')
    if not legacy:
        record['git_common_dir'] = str(tmp_path / '.git')
    (records / 'pass.json').write_text(json.dumps(record), encoding='utf-8')
    foreign = dict(record, repo=str(tmp_path / 'foreign'), git_common_dir=str(tmp_path / 'foreign' / '.git'),
                   verdict='fail', time='2026-11-19T17:00:00Z')
    (records / 'foreign.json').write_text(json.dumps(foreign), encoding='utf-8')
    item = dict(repo='app', state='landed', branch='app-launch',
                started='2026-11-19T17:00:00Z', updated='2026-11-19T19:00:00Z')
    return ([item], ['app: 0 reviewed']) if legacy else ([], [])


@pytest.mark.parametrize('verdict_items', ['legacy', 'common-dir'], indirect=True)
def test_removed_worktree_verdict_leaves_expected_app_review_count(tmp_path, monkeypatch, worktree, verdict_items):
    monkeypatch.setenv('AGENT_LAND_HOME', str(tmp_path))
    monkeypatch.setattr(po.time, 'time', lambda: NOW)
    subprocess.run(['git', '-C', str(tmp_path), 'worktree', 'remove', str(worktree)], check=True)

    items, expected = verdict_items
    lines = po.quality_lines(tmp_path, ['app', tmp_path.name], {'items': items})

    assert [line for line in lines if line.startswith('app: ')] == expected


@pytest.mark.parametrize('verdict_items', ['legacy'], indirect=True)
def test_registered_worktree_legacy_verdict_counts_for_its_repo(tmp_path, monkeypatch, verdict_items):
    monkeypatch.setenv('AGENT_LAND_HOME', str(tmp_path))
    monkeypatch.setattr(po, 'project_dir', lambda root: tmp_path)
    monkeypatch.setattr(po.time, 'time', lambda: NOW)
    items, _ = verdict_items

    lines = po.quality_lines(tmp_path, ['app', tmp_path.name], {'items': items})

    assert [line for line in lines if line.startswith('app: ')] == []


def test_quality_uses_newest_context_per_key(tmp_path, monkeypatch):
    monkeypatch.setenv('AGENT_LAND_HOME', str(tmp_path))
    monkeypatch.setattr(po, 'project_dir', lambda root: tmp_path)
    monkeypatch.setattr(po.time, 'time', lambda: NOW)
    for name, key, age, samples in [('old', 'app', 120, [180_000]), ('new', 'app', 60, [200_000, 12_000]),
                                    ('other', 'project', 30, [160_000])]:
        path = tmp_path / f'{name}.jsonl'
        tag = f'python flowstate.py brief --repo {key}'
        path.write_text('\n'.join(turn(size, tag) for size in samples), encoding='utf-8')
        os.utime(path, (NOW - age, NOW - age))

    lines = po.quality_lines(tmp_path, ['app', 'project'], {'items': []})

    assert [line for line in lines if ': context ' in line] == ['project: context 160k']


def test_cli_keeps_room_for_thin_dispatch():
    source = Path(po.__file__).with_name('flowstate.py').read_text(encoding='utf-8')

    assert len(source.splitlines()) <= 470
