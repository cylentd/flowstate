"""Offline receipt and pre-execution checks against disposable Git worktrees."""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys

import pytest

from test_attempt_receipts import SCRIPT, brief, git

SKILLS = SCRIPT.parents[1] / 'shared' / 'skills'
ATTEMPT = 'worker'
SECRET = 'fixture-canary-private-metadata'
DIAGNOSTIC = 'Git metadata changed'
INVALID_CONFIG = 'cannot verify Git metadata: common config'


def cli(*args, cwd=None):
    return subprocess.run([sys.executable, *args], cwd=cwd, capture_output=True, text=True, encoding='utf-8')


@pytest.fixture
def base_repo(tmp_path, monkeypatch):
    monkeypatch.setenv('AGENT_CONDUCTOR_DIR', str(tmp_path / 'ledger'))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', os.devnull)
    monkeypatch.delenv('T3CODE_THREAD_ID', raising=False)
    base = tmp_path / 'base'
    base.mkdir()
    git('-C', base, 'init')
    git('-C', base, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
        '-c', 'commit.gpgsign=false', 'commit', '--allow-empty', '-m', 'fixture')
    (base / '.git/info/attributes').write_text('# initial\n', encoding='utf-8')
    return base


@pytest.fixture
def reservation(base_repo, tmp_path, request):
    isolated = getattr(request, 'param', True)
    result = cli(SCRIPT, 'attempt-start', ATTEMPT, '--task', 'job', '--stage', 'build', '--scope', 'alpha',
                 '--provider', 'codex', '--model', 'gpt-6.2-sol', '--checkout', base_repo,
                 '--brief', brief(tmp_path, ATTEMPT), *(['--isolated'] if isolated else []))
    assert result.returncode == 0, result.stderr
    common = base_repo / '.git'
    tree = tmp_path / 'worker' if isolated else base_repo
    if isolated:
        git('-C', base_repo, 'worktree', 'add', '--detach', tree)
    local = common / 'worktrees/worker' if isolated else common
    return common, local, tree


def check_in(tree, *, isolated=True):
    return cli(SCRIPT, 'attempt-check', ATTEMPT, '--scope', 'alpha', '--checkout', tree,
               *(['--assigned-checkout', tree] if isolated else []), cwd=tree if isolated else None)


def verify(tree, attempt=ATTEMPT):
    return cli(SCRIPT, 'attempt-verify', '--checkout', tree, '--builder-attempt', attempt)


def strict_verify(tree, attempt=ATTEMPT):
    return cli(SCRIPT, 'attempt-verify', '--checkout', tree, '--builder-attempt', attempt, '--strict')


def test_strict_requires_existing_builder_receipt(base_repo):
    diagnostic = verify(base_repo, 'missing')
    assert diagnostic.returncode == 0 and 'Git metadata unverified' in diagnostic.stdout
    result = strict_verify(base_repo, 'missing')
    assert result.returncode == 2
    assert 'no builder Git metadata baseline' in result.stderr


@pytest.mark.parametrize('reservation', [True, False], indirect=True)
def test_strict_requires_worker_check_in(reservation):
    result = strict_verify(reservation[-1])
    assert result.returncode == 2
    assert 'check-in' in result.stderr


def test_strict_accepts_delivered_local_descendant(reservation, delivery_report):
    tree = reservation[-1]
    assert check_in(tree).returncode == 0
    git('-C', tree, '-c', 'user.name=t', '-c', 'user.email=t@example.invalid',
        'commit', '--allow-empty', '-m', 'work')
    delivered = cli(SCRIPT, 'attempt-deliver', ATTEMPT, '--checkout', tree, '--report', delivery_report)
    assert delivered.returncode == 0, delivered.stderr
    result = strict_verify(tree)
    assert result.returncode == 0, result.stderr
    assert 'Git metadata verified against the builder receipt' in result.stdout
    assert 'HEAD contains the starting revision' in result.stdout


def test_strict_rejects_unrelated_head_despite_matching_metadata(reservation):
    tree = reservation[-1]
    assert check_in(tree).returncode == 0
    other = subprocess.check_output(['git', '-C', tree, '-c', 'user.name=t', '-c', 'user.email=t@example.invalid',
                                     'commit-tree', 'HEAD^{tree}', '-m', 'unrelated'], text=True).strip()
    git('-C', tree, 'update-ref', 'HEAD', other)
    assert 'Git metadata verified' in verify(tree).stdout
    result = strict_verify(tree)
    assert result.returncode == 2
    assert 'starting revision' in result.stderr


def test_strict_rejects_tampering_before_git(reservation):
    common, _, tree = reservation
    assert check_in(tree).returncode == 0
    (common / 'config').write_text(f'malformed {SECRET}', encoding='utf-8')
    result = strict_verify(tree)
    assert result.returncode == 2
    assert INVALID_CONFIG in result.stderr
    assert SECRET not in result.stderr + result.stdout


@pytest.fixture
def branch_reservation(base_repo, request):
    git('-C', base_repo, 'config', '--local', 'branch.worker.v1.merge', 'refs/heads/main')
    git('-C', base_repo, 'config', '--local', 'branch.worker.v1.remote', 'origin')
    git('-C', base_repo, 'config', '--local', 'branch.worker.v1.sibling.merge', 'refs/heads/main')
    common, local, tree = request.getfixturevalue('reservation')
    git('-C', tree, 'switch', '-c', 'worker.v1')
    return common, local, tree


@pytest.fixture
def qa_worktree(base_repo, tmp_path):
    tree = tmp_path / 'qa'
    git('-C', base_repo, 'remote', 'add', 'origin', '.')
    git('-C', base_repo, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    git('-C', base_repo, 'worktree', 'add', '--track', '-b', 'finished', tmp_path / 'finished', 'origin/main')
    git('-C', base_repo, 'worktree', 'add', '-b', 'worker.qa', tree)
    started = cli(SCRIPT, 'attempt-start', ATTEMPT, '--task', 'job', '--stage', 'test', '--kind', 'qa',
                  '--scope', 'alpha', '--provider', 'codex', '--model', 'gpt-6.2-sol', '--checkout', tree,
                  '--brief', brief(tmp_path, ATTEMPT))
    assert started.returncode == 0, started.stderr
    checked = check_in(tree, isolated=False)
    assert checked.returncode == 0, checked.stderr
    return tree


@pytest.fixture
def delivery_report(tmp_path):
    report = tmp_path / 'report.txt'
    report.write_text('fixture report\n', encoding='utf-8')
    return report


def test_qa_delivery_survives_tracking_setup_in_sibling_worktree(base_repo, qa_worktree, delivery_report, tmp_path):
    git('-C', base_repo, 'worktree', 'add', '--track', '-b', 'sibling', tmp_path / 'sibling', 'origin/main')
    result = cli(SCRIPT, 'attempt-deliver', ATTEMPT, '--checkout', qa_worktree, '--report', delivery_report)
    assert result.returncode == 0, result.stderr


def test_qa_delivery_survives_landed_sibling_branch_cleanup(base_repo, qa_worktree, delivery_report, tmp_path):
    git('-C', base_repo, 'worktree', 'remove', tmp_path / 'finished')
    git('-C', base_repo, 'branch', '-d', 'finished')
    result = cli(SCRIPT, 'attempt-deliver', ATTEMPT, '--checkout', qa_worktree, '--report', delivery_report)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('key', ['branch.worker.qa.merge', 'core.hooksPath'])
def test_qa_delivery_refuses_candidate_or_shared_drift(qa_worktree, delivery_report, key):
    git('-C', qa_worktree, 'config', '--local', key, 'other')
    result = cli(SCRIPT, 'attempt-deliver', ATTEMPT, '--checkout', qa_worktree, '--report', delivery_report)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: common config' in result.stderr


@pytest.mark.parametrize(('key', 'code', 'diagnostic'), [
    ('branch.finished.remote', 0, ''),
    ('branch.sibling.remote', 2, f'{DIAGNOSTIC}: common config'),
])
def test_existing_qa_receipts_keep_full_config_comparison(qa_worktree, delivery_report, tmp_path, key, code, diagnostic):
    ledger = tmp_path / 'ledger/ledger.json'
    data = json.loads(ledger.read_text(encoding='utf-8'))
    metadata = data['attempts'][ATTEMPT]['git_metadata']
    config = metadata['common']['common config']
    metadata['common']['common config'] = {'without T3 merge-base entries': config['without T3 merge-base entries']}
    del metadata['local']['worktree branch']
    ledger.write_text(json.dumps(data), encoding='utf-8')
    git('-C', qa_worktree, 'config', '--local', key, 'origin')
    result = cli(SCRIPT, 'attempt-deliver', ATTEMPT, '--checkout', qa_worktree, '--report', delivery_report)
    assert result.returncode == code, result.stderr
    assert diagnostic == result.stderr.removeprefix('conductor-ledger: ').partition(';')[0]


def test_unrelated_tracking_changes_pass_check_delivery_and_land_gate(branch_reservation, tmp_path):
    _, _, tree = branch_reservation
    git('-C', tree, 'config', '--local', 'branch.worker.v1.sibling.remote', 'origin')
    git('-C', tree, 'config', '--local', 'branch.worker.v1.sibling.merge', 'refs/heads/release')
    assert check_in(tree).returncode == 0
    git('-C', tree, 'config', '--local', '--remove-section', 'branch.worker.v1.sibling')
    report = tmp_path / 'report.txt'
    report.write_text('fixture report\n', encoding='utf-8')
    assert cli(SCRIPT, 'attempt-deliver', ATTEMPT, '--checkout', tree, '--report', report).returncode == 0
    result = cli(SKILLS / 'testing/scripts/land_gate.py', '--repo', tree,
                 '--base', 'HEAD', '--only', 'evidence', '--builder-attempt', ATTEMPT)
    assert result.returncode == 0, result.stderr
    assert 'Git metadata verified against the builder receipt' in result.stdout


def test_unrelated_t3_ref_changes_pass_check_in_and_verification(branch_reservation):
    _, _, tree = branch_reservation
    key = 'branch.worker.v1.sibling.t3-merge-base-ref'
    git('-C', tree, 'config', '--local', '--add', key, 'refs/remotes/origin/main')
    checked = check_in(tree)
    assert checked.returncode == 0, checked.stderr
    git('-C', tree, 'config', '--local', '--add', key, 'refs/remotes/origin/release')
    verified = verify(tree)
    assert verified.returncode == 0, verified.stderr
    git('-C', tree, 'config', '--local', '--unset-all', key)
    verified = verify(tree)
    assert verified.returncode == 0, verified.stderr


@pytest.mark.parametrize('key', ['branch.worker.v1.t3-merge-base-ref',
                                 'branch.worker.v1.t3-merge-base-ref-other',
                                 'remote.origin.t3-merge-base-ref'])
def test_branch_scoped_t3_refs_keep_candidate_and_other_keys_protected(branch_reservation, key):
    _, _, tree = branch_reservation
    assert check_in(tree).returncode == 0
    git('-C', tree, 'config', '--local', key, 'refs/remotes/origin/main')
    result = verify(tree)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: common config' in result.stderr


@pytest.mark.parametrize('key', ['branch.worker.v1.remote', 'branch.worker.v1.merge', 'branch.worker.v1.description',
                                 'branch.worker.v1.pushRemote', 'remote.origin.url', 'branch.sort'])
def test_attached_receipt_protects_assigned_tracking_and_shared_config(branch_reservation, key):
    _, _, tree = branch_reservation
    git('-C', tree, 'config', '--local', key, 'other')
    result = check_in(tree)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: common config' in result.stderr


@pytest.mark.parametrize('suffix', ['pushRemote', 'description', 'rebase', 't3-merge-base-ref-other'])
def test_unrelated_branch_settings_pass_check_in_and_verification(branch_reservation, suffix):
    _, _, tree = branch_reservation
    key = f'branch.worker.v1.sibling.{suffix}'
    git('-C', tree, 'config', '--local', '--add', key, 'first')
    checked = check_in(tree)
    assert checked.returncode == 0, checked.stderr
    git('-C', tree, 'config', '--local', '--replace-all', key, 'second')
    updated = verify(tree)
    assert updated.returncode == 0, updated.stderr
    git('-C', tree, 'config', '--local', '--unset-all', key)
    removed = verify(tree)
    assert removed.returncode == 0, removed.stderr


def test_t3_can_initialize_merge_bases_for_an_assigned_branch(branch_reservation):
    _, _, tree = branch_reservation
    git('-C', tree, 'config', '--local', 'branch.worker.v1.t3-merge-base', 'main')
    git('-C', tree, 'config', '--local', 'branch.worker.v1.gh-merge-base', 'main')
    checked = check_in(tree)
    assert checked.returncode == 0, checked.stderr


def test_assigned_settings_cannot_move_across_an_include(base_repo, request):
    git('-C', base_repo, 'config', '--local', 'include.path', 'other.cfg')
    git('-C', base_repo, 'config', '--local', 'branch.worker.v1.description', 'fixture')
    _, _, tree = request.getfixturevalue('branch_reservation')
    assert check_in(tree).returncode == 0
    git('-C', tree, 'config', '--local', '--remove-section', 'include')
    git('-C', tree, 'config', '--local', '--add', 'include.path', 'other.cfg')
    result = verify(tree)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: common config' in result.stderr


@pytest.mark.parametrize('action', [('switch', '--detach'), ('branch', '-m', 'renamed')])
def test_bound_branch_cannot_change_identity_at_same_commit(branch_reservation, action):
    _, _, tree = branch_reservation
    assert check_in(tree).returncode == 0
    git('-C', tree, *action)
    result = verify(tree)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: worktree branch' in result.stderr


def test_detached_binding_cannot_be_replaced_with_an_attached_branch(reservation):
    _, _, tree = reservation
    assert check_in(tree).returncode == 0
    git('-C', tree, 'switch', '-c', 'new')
    result = verify(tree)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: worktree branch' in result.stderr


def test_reftable_placeholder_cannot_bind_worker_branch(tmp_path, monkeypatch):
    monkeypatch.setenv('AGENT_CONDUCTOR_DIR', str(tmp_path / 'ledger'))
    monkeypatch.delenv('T3CODE_THREAD_ID', raising=False)
    tree = tmp_path / 'reftable'
    git('init', '--ref-format=reftable', tree)
    git('-C', tree, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
        '-c', 'commit.gpgsign=false', 'commit', '--allow-empty', '-m', 'fixture')
    result = cli(SCRIPT, 'attempt-start', ATTEMPT, '--task', 'job', '--stage', 'build', '--scope', 'alpha',
                 '--provider', 'codex', '--model', 'gpt-6.2-sol', '--checkout', tree,
                 '--brief', brief(tmp_path, ATTEMPT))
    assert result.returncode == 2
    assert 'cannot verify Git metadata: worktree branch' in result.stderr


def test_worker_worktree_cannot_move_after_check_in(branch_reservation, tmp_path):
    common, _, tree = branch_reservation
    assert check_in(tree).returncode == 0
    moved = tmp_path / 'renamed'
    git('-C', common.parent, 'worktree', 'move', tree, moved)
    result = verify(moved)
    assert result.returncode == 2
    assert 'worker checkout mismatch' in result.stderr


@pytest.mark.parametrize('reservation', [False], indirect=True)
def test_shared_reservation_tolerates_unrelated_tracking_before_check_in(reservation):
    _, _, tree = reservation
    git('-C', tree, 'config', '--local', 'branch.sibling.remote', 'origin')
    assert 'Git metadata verified against the builder receipt' in verify(tree).stdout


def test_delivery_refuses_removal_of_assigned_tracking_after_check_in(branch_reservation, tmp_path):
    _, _, tree = branch_reservation
    assert check_in(tree).returncode == 0
    git('-C', tree, 'config', '--local', '--unset', 'branch.worker.v1.merge')
    report = tmp_path / 'report.txt'
    report.write_text('fixture report\n', encoding='utf-8')
    result = cli(SCRIPT, 'attempt-deliver', ATTEMPT, '--checkout', tree, '--report', report)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: common config' in result.stderr


def test_unchanged_linked_checkout_verifies(reservation):
    tree = reservation[-1]
    assert check_in(tree).returncode == 0
    result = verify(tree)
    assert result.returncode == 0, result.stderr
    assert 'Git metadata verified' in result.stdout


def test_t3_creates_merge_base_only_section_after_reservation(reservation):
    _, _, tree = reservation
    git('-C', tree, 'config', '--local', 'branch.t3/topic.t3-merge-base', 'main')
    git('-C', tree, 'config', '--local', 'branch.t3/topic.gh-merge-base', 'main')
    result = check_in(tree)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('key', ['t3-merge-base', 'gh-merge-base'])
@pytest.mark.parametrize('value', ['topic#release', 'topic"release'])
def test_t3_accepts_git_written_quoted_merge_base(reservation, key, value):
    _, _, tree = reservation
    git('-C', tree, 'config', '--local', f'branch.topic.{key}', value)
    result = check_in(tree)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('entry, diagnostic', [
    (b'merge = "topic#release"', DIAGNOSTIC),
    (rb't3-merge-base = "bad\q"', 'cannot verify Git metadata'),
])
def test_t3_rejects_unapproved_or_malformed_quoted_entry(reservation, entry, diagnostic):
    common, _, tree = reservation
    with (common / 'config').open('ab') as config:
        config.write(b'[branch "topic"]\n\t' + entry + b'\n')
    result = check_in(tree)
    assert result.returncode == 2
    assert f'{diagnostic}: common config' in result.stderr


@pytest.mark.parametrize('original', [b'[branch "topic"]\n', b'[alias]\n\tcustom = one\\\ntwo\n',
                                     b'[branch "topic"] # retained comment\n'])
def test_t3_merge_base_preserves_receipts_for_valid_config(base_repo, request, original):
    with (base_repo / '.git' / 'config').open('ab') as config:
        config.write(original)
    _, _, tree = request.getfixturevalue('reservation')
    git('-C', tree, 'config', '--local', 'branch.topic.t3-merge-base', 'main')
    result = check_in(tree)
    assert result.returncode == 0, result.stderr


def test_continued_bracket_preserves_protected_branch_ownership(base_repo, request):
    config = base_repo / '.git' / 'config'
    with config.open('ab') as stream:
        stream.write(b'[branch "topic"]\n\tmerge = refs/heads/\\\n[main]\n')
    _, _, tree = request.getfixturevalue('reservation')
    config.write_bytes(config.read_bytes().replace(b'[branch "topic"]', b'[branch "other"]'))
    result = check_in(tree)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: common config' in result.stderr


def test_t3_updates_merge_bases_in_existing_branch_section(base_repo, request, tmp_path):
    git('-C', base_repo, 'config', '--local', 'branch.t3/topic.merge', 'refs/heads/main')
    _, _, tree = request.getfixturevalue('reservation')
    git('-C', tree, 'config', '--local', 'branch.t3/topic.t3-merge-base', 'main')
    assert check_in(tree).returncode == 0
    git('-C', tree, 'config', '--local', 'branch.t3/topic.t3-merge-base', 'origin/main')
    git('-C', tree, 'config', '--local', 'branch.t3/topic.gh-merge-base', 'main')
    assert verify(tree).returncode == 0
    report = tmp_path / 'report.txt'
    report.write_text('fixture report\n', encoding='utf-8')
    result = cli(SCRIPT, 'attempt-deliver', ATTEMPT, '--checkout', tree, '--report', report)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('key', ['branch.t3/topic.merge', 'branch.t3/topic.t3-merge-base-ref',
                                 'remote.t3/topic.t3-merge-base', 'remote.t3/topic.gh-merge-base',
                                 'include.path', 'core.hooksPath'])
def test_t3_merge_base_does_not_exempt_other_config_keys(reservation, key):
    _, _, tree = reservation
    git('-C', tree, 'config', '--local', 'branch.t3/topic.t3-merge-base', 'main')
    git('-C', tree, 'config', '--local', key, 'main')
    result = check_in(tree)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: common config' in result.stderr


def test_verifier_does_not_follow_config_includes(base_repo, request, tmp_path):
    included = tmp_path / 'included.cfg'
    git('-C', base_repo, 'config', '--local', 'include.path', included)
    _, _, tree = request.getfixturevalue('reservation')
    included.write_bytes(b'[malformed\n')
    assert verify(tree).returncode == 0


def test_verifier_does_not_execute_git_from_candidate_path(reservation, monkeypatch):
    _, _, tree = reservation
    filename = 'git.exe' if os.name == 'nt' else 'git'
    shutil.copy2(sys.executable, tree / filename)
    monkeypatch.setenv('PATH', os.pathsep.join((str(tree), os.environ['PATH'])))
    result = cli(SCRIPT, 'attempt-verify', '--checkout', tree, '--builder-attempt', ATTEMPT, cwd=tree)
    assert result.returncode == 0, result.stderr


def test_continued_t3_merge_base_cannot_absorb_a_protected_entry(base_repo, request):
    git('-C', base_repo, 'config', '--local', 'branch.t3/topic.merge', 'refs/heads/main')
    common, _, tree = request.getfixturevalue('reservation')
    config = common / 'config'
    anchor = b'\tmerge = refs/heads/main'
    config.write_bytes(config.read_bytes().replace(anchor, b'\tt3-merge-base = main' + b'\\\n' + anchor))
    result = check_in(tree)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: common config' in result.stderr


@pytest.fixture
def legacy_reservation(base_repo, request, tmp_path):
    git('-C', base_repo, 'config', '--local', 'branch.previous.t3-merge-base', 'main')
    reservation = request.getfixturevalue('reservation')
    common = reservation[0]
    config = common / 'config'
    node = ['file', stat.S_IMODE(config.stat().st_mode), hashlib.sha256(config.read_bytes()).hexdigest()]
    ledger = tmp_path / 'ledger/ledger.json'
    data = json.loads(ledger.read_bytes())
    data['attempts'][ATTEMPT]['git_metadata']['common']['common config'] = hashlib.sha256(
        json.dumps(node).encode('ascii')).hexdigest()
    ledger.write_text(json.dumps(data), encoding='utf-8')
    return reservation


def test_legacy_receipt_recovers_only_authenticated_prefix(legacy_reservation, tmp_path):
    _, _, tree = legacy_reservation
    assert check_in(tree).returncode == 0
    git('-C', tree, 'config', '--local', 'branch.t3/topic.t3-merge-base', 'main')
    git('-C', tree, 'config', '--local', 'branch.t3/topic.gh-merge-base', 'main')
    assert verify(tree).returncode == 0
    report = tmp_path / 'report.txt'
    report.write_text('fixture report\n', encoding='utf-8')
    result = cli(SCRIPT, 'attempt-deliver', ATTEMPT, '--checkout', tree, '--report', report)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize('key', ['branch.previous.t3-merge-base', 'branch.t3/topic.merge',
                                 'remote.t3/topic.gh-merge-base'])
def test_legacy_receipt_refuses_edits_outside_t3_only_suffix(legacy_reservation, key):
    _, _, tree = legacy_reservation
    assert check_in(tree).returncode == 0
    git('-C', tree, 'config', '--local', 'branch.t3/topic.t3-merge-base', 'main')
    git('-C', tree, 'config', '--local', key, 'other')
    result = verify(tree)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: common config' in result.stderr


def test_normalized_legacy_receipt_keeps_strict_tracking_comparison(branch_reservation, tmp_path):
    common, _, tree = branch_reservation
    entries = subprocess.check_output(['git', 'config', '--file', common / 'config', '--no-includes', '--null', '--list'])
    config = ['file', stat.S_IMODE((common / 'config').stat().st_mode), hashlib.sha256(entries).hexdigest()]
    ledger = tmp_path / 'ledger/ledger.json'
    data = json.loads(ledger.read_bytes())
    data['attempts'][ATTEMPT]['git_metadata']['common']['common config'] = {
        'without T3 merge-base entries': hashlib.sha256(json.dumps(config).encode('ascii')).hexdigest()}
    ledger.write_text(json.dumps(data), encoding='utf-8')
    assert check_in(tree).returncode == 0
    git('-C', tree, 'config', '--local', 'branch.other.remote', 'origin')
    result = verify(tree)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: common config' in result.stderr


@pytest.fixture
def old_scoped_receipt(branch_reservation, tmp_path):
    ledger = tmp_path / 'ledger/ledger.json'
    data = json.loads(ledger.read_bytes())
    config = data['attempts'][ATTEMPT]['git_metadata']['common']['common config']
    keys = ('without T3 merge-base entries', 'without branch tracking entries', 'branch tracking digests')
    data['attempts'][ATTEMPT]['git_metadata']['common']['common config'] = {key: config[key] for key in keys}
    ledger.write_text(json.dumps(data), encoding='utf-8')
    return branch_reservation


def test_old_scoped_receipt_authenticates_appended_unrelated_t3_refs(old_scoped_receipt):
    _, _, tree = old_scoped_receipt
    assert check_in(tree).returncode == 0
    git('-C', tree, 'config', '--local', 'branch.t3/other.t3-merge-base-ref', 'refs/remotes/origin/main')
    git('-C', tree, 'config', '--local', 'branch.t3/another.remote', 'origin')
    git('-C', tree, 'config', '--local', 'branch.t3/another.t3-merge-base-ref', 'refs/remotes/origin/main')
    result = verify(tree)
    assert result.returncode == 0, result.stderr
    assert 'Git metadata verified against the builder receipt' in result.stdout


@pytest.mark.parametrize('key', ['branch.worker.v1.t3-merge-base-ref', 'branch.worker.v1.merge', 'core.hooksPath'])
def test_old_scoped_receipt_recovery_refuses_protected_drift(old_scoped_receipt, key):
    _, _, tree = old_scoped_receipt
    assert check_in(tree).returncode == 0
    git('-C', tree, 'config', '--local', key, 'other')
    git('-C', tree, 'config', '--local', 'branch.t3/other.t3-merge-base-ref', 'refs/remotes/origin/main')
    result = verify(tree)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: common config' in result.stderr


def test_t3_scoped_receipt_still_requires_authenticated_shared_settings(branch_reservation, tmp_path):
    _, _, tree = branch_reservation
    ledger = tmp_path / 'ledger/ledger.json'
    data = json.loads(ledger.read_bytes())
    config = data['attempts'][ATTEMPT]['git_metadata']['common']['common config']
    config.pop('with branch-scoped config', None)
    ledger.write_text(json.dumps(data), encoding='utf-8')
    assert check_in(tree).returncode == 0
    git('-C', tree, 'config', '--local', 'branch.worker.v1.sibling.description', 'other')
    result = verify(tree)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: common config' in result.stderr


@pytest.mark.parametrize('path, category, change', [
    ('config', 'common config', 'write'),
    ('hooks/pre-commit', 'common hooks', 'write'),
    ('info/attributes', 'common info/attributes', 'delete'),
    ('info/exclude', 'common info/exclude', 'write'),
])
def test_check_in_compares_reservation_common_metadata(reservation, path, category, change):
    common, _, tree = reservation
    if change == 'delete':
        (common / path).unlink()
    else:
        (common / path).write_text(f'# {SECRET}\n', encoding='utf-8')
    result = check_in(tree)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: {category}' in result.stderr
    assert SECRET not in result.stderr


@pytest.mark.parametrize('reservation', [False], indirect=True)
def test_shared_worktree_local_config_is_pinned_at_reservation(reservation):
    _, local, tree = reservation
    (local / 'config.worktree').write_text(f'# {SECRET}\n', encoding='utf-8')
    assert f'{DIAGNOSTIC}: worktree config' in check_in(tree, isolated=False).stderr


@pytest.mark.parametrize('reservation', [False], indirect=True)
def test_shared_reservation_verifies_before_check_in(reservation):
    result = verify(reservation[-1])
    assert result.returncode == 0, result.stderr
    assert 'Git metadata verified against the builder receipt' in result.stdout


@pytest.mark.parametrize('reservation', [False], indirect=True)
def test_shared_reservation_refuses_local_drift_before_check_in(reservation):
    _, local, tree = reservation
    (local / 'config.worktree').write_text('# fixture update\n', encoding='utf-8')
    result = cli(SKILLS / 'testing/scripts/land_gate.py', '--repo', tree,
                 '--base', 'HEAD', '--only', 'evidence', '--builder-attempt', ATTEMPT)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: worktree config' in result.stderr


def test_direct_evidence_reports_when_metadata_is_unverified(base_repo):
    result = cli(SKILLS / 'testing/scripts/land_gate.py', '--repo', base_repo,
                 '--base', 'HEAD', '--only', 'evidence')
    assert result.returncode == 0, result.stderr
    assert 'Git metadata unverified: no builder attempt supplied' in result.stdout


def test_delivery_compares_isolated_worktree_config(reservation, tmp_path):
    _, local, tree = reservation
    (local / 'config.worktree').write_text('# host setup\n', encoding='utf-8')
    assert check_in(tree).returncode == 0
    (local / 'config.worktree').unlink()
    report = tmp_path / 'report.txt'
    report.write_text('fixture report\n', encoding='utf-8')
    result = cli(SCRIPT, 'attempt-deliver', ATTEMPT, '--checkout', tree, '--report', report)
    assert result.returncode == 2
    assert f'{DIAGNOSTIC}: worktree config' in result.stderr


def test_check_in_does_not_refresh_a_bound_baseline(reservation):
    _, local, tree = reservation
    assert check_in(tree).returncode == 0
    (local / 'config.worktree').write_text('# changed after check-in\n', encoding='utf-8')
    assert f'{DIAGNOSTIC}: worktree config' in check_in(tree).stderr


def test_verify_rejects_another_checkout_of_the_same_repo(reservation):
    common, _, tree = reservation
    assert check_in(tree).returncode == 0
    result = verify(common.parent)
    assert result.returncode == 2
    assert 'worker checkout mismatch' in result.stderr


def test_repo_store_checks_common_metadata_before_git(reservation, tmp_path, monkeypatch):
    common, _, tree = reservation
    (tmp_path / 'ledger').rename(common.parent / '.flowstate')
    monkeypatch.delenv('AGENT_CONDUCTOR_DIR')
    config = tmp_path / '.flowstate'
    config.mkdir()
    (config / 'config.json').write_text('{"store":"repo"}', encoding='utf-8')
    (common / 'config').write_text(f'malformed {SECRET}', encoding='utf-8')
    result = cli(SCRIPT, 'attempt-check', ATTEMPT, '--scope', 'alpha', '--checkout', tree,
                 '--assigned-checkout', tree, cwd=tree)
    assert result.returncode == 2
    assert INVALID_CONFIG in result.stderr


@pytest.mark.parametrize('script, args, code', [
    ('review-panel/scripts/precheck.py', ('--base', 'HEAD', '--scope', 'src', '--acs', 'absent', '--report', 'absent'), 2),
    ('testing/scripts/land_gate.py', ('--only', 'evidence'), 2),
    ('testing/scripts/bounded_land.py', ('preflight',), 1),
    ('testing/scripts/bounded_land.py', ('run',), 1),
])
def test_gate_refuses_before_touching_candidate(reservation, script, args, code):
    common, _, tree = reservation
    assert check_in(tree).returncode == 0
    (common / 'config').write_text(f'malformed {SECRET}', encoding='utf-8')
    result = cli(SKILLS / script, *args, '--repo', tree, '--builder-attempt', ATTEMPT)
    assert result.returncode == code
    assert INVALID_CONFIG in result.stderr
    assert SECRET not in result.stderr + result.stdout


def test_review_guard_prevents_candidate_code(reservation, tmp_path):
    common, _, tree = reservation
    assert check_in(tree).returncode == 0
    acs, report = tmp_path / 'acs', tmp_path / 'report'
    acs.write_text('AC-1248.1\n', encoding='utf-8')
    report.write_text('AC-1248.1\nSelf-check\nPASS\n', encoding='utf-8')
    gate = tree / 'shared/skills/testing/scripts/land_gate.py'
    gate.parent.mkdir(parents=True)
    marker = tmp_path / 'executed'
    gate.write_text(f'from pathlib import Path\nPath({str(marker)!r}).touch()\n', encoding='utf-8')
    (common / 'info/exclude').write_text('# drift\n', encoding='utf-8')
    result = cli(SKILLS / 'review-panel/scripts/precheck.py', '--repo', tree, '--base', 'HEAD',
                 '--scope', 'src', '--acs', acs, '--report', report, '--builder-attempt', ATTEMPT)
    assert f'{DIAGNOSTIC}: common info/exclude' in result.stderr
    assert not marker.exists()


def test_legacy_receipt_is_explicitly_unverified(reservation, tmp_path):
    tree = reservation[-1]
    assert check_in(tree).returncode == 0
    ledger = tmp_path / 'ledger/ledger.json'
    data = json.loads(ledger.read_bytes())
    data['attempts'][ATTEMPT].pop('git_metadata', None)
    ledger.write_text(json.dumps(data), encoding='utf-8')
    result = verify(tree)
    assert result.returncode == 0, result.stderr
    assert 'Git metadata unverified' in result.stdout
