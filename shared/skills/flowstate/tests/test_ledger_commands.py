"""Successor startup and post-land bookkeeping in an isolated checkout."""
import json
import subprocess
import sys
from contextlib import contextmanager
from importlib.util import module_from_spec, spec_from_file_location
from types import ModuleType
from unittest.mock import Mock, patch

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env


@pytest.fixture
def snapshot(repo):
    path = repo / '.flowstate' / 'ledger.json'
    path.parent.mkdir()
    items = [dict(id=1, repo='app', state='running', title='Wire adapter', branch='feature/wire',
                  owner='thread:delegated-task:build task:node:delegated-task:review', updated='today'),
             dict(id=2, repo='app', state='needs-david', title='Deploy', question='Which region?'),
             dict(id=3, repo='other', state='running', title='Foreign item')]
    for index in range(4, 44):
        items.append(dict(id=index, repo='app', state='queued', title=f'Check contract {index}',
                          note='Verify input and output. ' * 12))
    for item in items:
        item['from'] = None
    data = dict(items=items, conductors={'app': dict(session='t3:new', seen='old', path='project', rotate=True,
                predecessor='t3:old', handoff_note='notes/handoff.md')}, settled={'t3:old': {'root': "--david"[2:]}})
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


def takeover(installed_home, repo, token, *args):
    env = sandbox_env(installed_home)
    env['T3CODE_THREAD_ID'] = token
    script = installed_home / '.claude/skills/flowstate/scripts/flowstate.py'
    return run([script, 'takeover', '--repo', 'app', *args], env, repo)


def test_takeover_compact(snapshot, installed_home, repo):
    result = takeover(installed_home, repo, 'new', '--session', 'Lead Two')
    assert result.returncode == 0, result.stderr
    text = result.stdout
    for detail in ('t3:old', 'notes/handoff.md', 'Which region?', 'feature/wire', 'thread:delegated-task:build',
                   'Check contract', 'more'):
        assert detail in text
    assert 'Foreign item' not in text
    print(f'takeover sample: {len(text.splitlines())} lines, {len(text)} characters')
    assert len(text.splitlines()) <= 25 and len(text) <= 2000
    entry = json.loads(snapshot.read_text())['conductors']['app']
    assert entry['session'] == 'Lead Two t3:new' and entry['seen'] != 'old'
    assert (entry['rotate'], entry['path'], entry['predecessor']) == (True, 'project', 't3:old')


def test_takeover_points_to_startup_reference_and_caps_brief_rows(snapshot, installed_home, repo):
    result = takeover(installed_home, repo, 'new')
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert max(len(line) for line in lines if line.startswith('brief: ')) == 200
    assert lines[-1] == 'See flowstate/reference/startup-reads.md'


def test_takeover_without_open_asks_prints_no_ask_content(snapshot, installed_home, repo):
    data = json.loads(snapshot.read_text())
    data['items'] = [item for item in data['items'] if item['id'] != 2]
    snapshot.write_text(json.dumps(data), encoding='utf-8')
    lines = takeover(installed_home, repo, 'new').stdout.splitlines()
    assert [line for line in lines if line.startswith('asks:')] == ['asks: none']


def test_takeover_brief_overflow_line_counts_the_hidden_rows(snapshot, installed_home, repo):
    lines = takeover(installed_home, repo, 'new').stdout.splitlines()
    overflow = [line for line in lines if line.startswith('brief: ...')]
    assert overflow == ['brief: ... 32 more']


ASK_IDS, RUNNING_IDS = range(1, 5), range(11, 17)


@pytest.fixture
def crowded(repo):
    """Four long asks, six running items and a long queued brief for one repo."""
    asks = [dict(id=i, state='needs-david', title='Decide', question=f'Which option for case {i}? ' * 7) for i in ASK_IDS]
    running = [dict(id=i, state='running', title='Build', branch=f'feature/branch-{i}', owner='x') for i in RUNNING_IDS]
    queued = [dict(id=i, state='queued', title=f'Check {i}', note='Verify input. ' * 12) for i in range(21, 61)]
    items = [dict(item, repo='app', **{'from': None}) for item in asks + running + queued]
    data = dict(items=items, conductors={'app': dict(session='t3:new', seen='old', predecessor='t3:old')},
                settled={'t3:old': {'root': "--david"[2:]}})
    (repo / '.flowstate').mkdir()
    (repo / '.flowstate' / 'ledger.json').write_text(json.dumps(data), encoding='utf-8')


def test_takeover_long_brief_keeps_every_ask_and_running_item(crowded, installed_home, repo):
    text = takeover(installed_home, repo, 'new').stdout
    assert all(f'asks: {i} app' in text for i in ASK_IDS)
    assert all(f'branch=feature/branch-{i}' in text for i in RUNNING_IDS)
    assert 'asks: ...' not in text and 'running: ...' not in text and 'brief:' in text
    assert len(text.splitlines()) <= 25 and len(text) <= 2000


@pytest.mark.parametrize('token,reason', [('unknown', 'not a known registration'), ('old', 'live registration')])
def test_takeover_rejection_never_writes(snapshot, installed_home, repo, token, reason):
    before = snapshot.read_bytes()
    result = takeover(installed_home, repo, token)
    assert result.returncode and reason in result.stderr
    assert not result.stdout and snapshot.read_bytes() == before


def commit(repo, message):
    subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.org',
                    '-c', 'commit.gpgsign=false', 'commit', '--allow-empty', '-qm', message], cwd=repo, check=True)
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo, text=True).strip()


@pytest.fixture
def landed(repo):
    subprocess.run(['git', 'checkout', '-qb', 'local'], cwd=repo, check=True)
    ancestor = commit(repo, 'landed')
    tip = commit(repo, 'later landing')
    subprocess.run(['git', 'update-ref', 'refs/remotes/origin/main', tip], cwd=repo, check=True)
    return ancestor


def test_unlanded_hash_changes_nothing(snapshot, ledger, repo, tmp_path, landed):
    ahead = commit(repo, 'only local')
    tree = tmp_path / 'child checkout'
    subprocess.run(['git', 'worktree', 'add', '--detach', str(tree)], cwd=repo, check=True)
    before = snapshot.read_bytes()
    result = ledger('land-record', '1', '--hash', ahead, '--note', 'wired', '--worktree', str(tree))
    assert result.returncode != 0
    assert ahead in result.stderr and 'origin/main' in result.stderr
    assert snapshot.read_bytes() == before and (tree / '.git').is_file()


def test_land_record_removes_checkout_and_returns_only_child_ids(snapshot, ledger, repo, tmp_path, landed):
    tree = tmp_path / 'child checkout'
    subprocess.run(['git', 'worktree', 'add', '--orphan', '-b', 'child', str(tree)], cwd=repo, check=True)
    result = ledger('land-record', '1', '--hash', landed, '--note', 'wired', '--worktree', str(tree))
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ['thread:delegated-task:build', 'thread:delegated-task:review']
    item = json.loads(snapshot.read_text())['items'][0]
    assert (item['state'], item['note']) == ('landed', f'{landed}: wired')
    assert not tree.exists()


def test_land_record_keeps_a_dirty_linked_checkout_and_ledger(snapshot, ledger, repo, tmp_path, landed):
    tree = tmp_path / 'dirty child'
    subprocess.run(['git', 'worktree', 'add', '--detach', str(tree)], cwd=repo, check=True)
    scratch = tree / 'scratch.txt'
    scratch.write_text('unsaved\n', encoding='utf-8')
    before = snapshot.read_bytes()

    result = ledger('land-record', '1', '--hash', landed, '--note', 'wired', '--worktree', str(tree))

    assert result.returncode == 1 and 'ledger unchanged, re-run is safe' in result.stderr
    assert (snapshot.read_bytes(), scratch.read_text(encoding='utf-8')) == (before, 'unsaved\n')
    registered = subprocess.check_output(['git', 'worktree', 'list', '--porcelain'], cwd=repo, text=True)
    assert f'worktree {tree.resolve().as_posix()}' in registered.splitlines()


def test_rerun_after_removal_finishes_the_record(snapshot, ledger, repo, tmp_path, landed):
    tree = tmp_path / 'child checkout'
    subprocess.run(['git', 'worktree', 'add', '--orphan', '-b', 'child', str(tree)], cwd=repo, check=True)
    subprocess.run(['git', 'worktree', 'remove', str(tree)], cwd=repo, check=True)
    result = ledger('land-record', '1', '--hash', landed, '--note', 'wired', '--worktree', str(tree))
    assert result.returncode == 0, result.stderr
    item = json.loads(snapshot.read_text())['items'][0]
    assert (item['state'], item['note']) == ('landed', f'{landed}: wired; worktree already removed')


def test_missing_worktree_path_is_named_in_a_warning(snapshot, ledger, tmp_path, landed):
    missing = tmp_path / 'never created'
    result = ledger('land-record', '1', '--hash', landed, '--note', 'wired', '--worktree', str(missing))
    assert result.returncode == 0, result.stderr
    assert f'warning: worktree path does not exist, treated as already removed: {missing}' in result.stderr
    assert json.loads(snapshot.read_text())['items'][0]['state'] == 'landed'


def test_existing_non_worktree_directory_is_still_refused(snapshot, ledger, repo, tmp_path, landed):
    folder = tmp_path / 'plain folder'
    folder.mkdir()
    before = snapshot.read_bytes()
    result = ledger('land-record', '1', '--hash', landed, '--note', 'wired', '--worktree', str(folder))
    assert result.returncode != 0 and 'not a linked worktree' in result.stderr
    assert snapshot.read_bytes() == before and folder.exists()


@contextmanager
def open_ledger_cli(monkeypatch):
    scripts = FLOWSTATE / 'scripts'
    # Load the flat CLI without occupying the hook's flowstate namespace.
    spec = spec_from_file_location('_ledger_commands_test_cli', scripts / 'flowstate.py')
    flowstate = module_from_spec(spec)
    flat_names = {path.stem for path in scripts.glob('*.py')} - {'flowstate'}
    flat_names.add('flowstate_core')
    with patch.dict(sys.modules), monkeypatch.context() as imports:
        for name in tuple(sys.modules):
            if name.partition('.')[0] in flat_names:
                del sys.modules[name]
        imports.syspath_prepend(str(scripts))
        spec.loader.exec_module(flowstate)
        yield flowstate


@pytest.fixture
def ledger_cli(monkeypatch):
    with open_ledger_cli(monkeypatch) as cli:
        yield cli


@pytest.mark.parametrize('preloaded', [None, ModuleType('ticket')], ids=['cold', 'preloaded'])
def test_flat_cli_restores_ticket_binding(monkeypatch, preloaded):
    monkeypatch.delitem(sys.modules, 'ticket', raising=False)
    if preloaded is not None:
        monkeypatch.setitem(sys.modules, 'ticket', preloaded)
    with open_ledger_cli(monkeypatch) as cli:
        assert cli.ticket.__file__ == str(FLOWSTATE / 'scripts' / 'ticket.py')
    assert sys.modules.get('ticket') is preloaded


@pytest.fixture(params=[True, False], ids=['still-registered', 'dropped'])
def denied_removal(snapshot, repo, tmp_path, monkeypatch, request, ledger_cli):
    monkeypatch.setenv('FLOWSTATE_DIR', str(snapshot.parent))
    tree = tmp_path / 'locked child'
    main = f'worktree {repo}\0\0'
    both = main + f'worktree {tree}\0\0'
    responses = [subprocess.CompletedProcess([], 0, both, ''),
                 subprocess.CompletedProcess([], 1, '', 'Permission denied'),
                 subprocess.CompletedProcess([], 0, both if request.param else main, '')]
    monkeypatch.chdir(repo)
    monkeypatch.setattr(ledger_cli.ledger_commands, 'git', Mock(side_effect=responses))
    return ledger_cli, tree, request.param


def test_land_record_permission_denied(snapshot, denied_removal, capsys, landed):
    flowstate, tree, registered = denied_removal
    before = snapshot.read_bytes()
    code = flowstate.main(['land-record', '1', '--hash', landed, '--note', 'wired', '--worktree', str(tree)])
    if registered:
        output = capsys.readouterr()
        assert code and 'Permission denied' in output.err and 're-run is safe' in output.err
        assert snapshot.read_bytes() == before
        assert output.out.splitlines() == ['thread:delegated-task:build', 'thread:delegated-task:review']
    else:
        assert code == 0
        assert json.loads(snapshot.read_text())['items'][0]['state'] == 'landed'
        assert f'delete later: {tree}' in json.loads(snapshot.read_text())['items'][0]['note']
