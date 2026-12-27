import json
import os
import re
from pathlib import Path
import subprocess
import sys
import pytest

SCRIPT = Path(__file__).with_name('conductor-ledger.py')


def cmd(home, *args, ok=True, cwd=None):
    result = subprocess.run([sys.executable, SCRIPT, *args], cwd=cwd,
                            env=dict(os.environ, AGENT_CONDUCTOR_DIR=str(home)), capture_output=True, text=True)
    if ok:
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)
    assert result.returncode != 0
    return result.stderr


def brief(folder, attempt):
    """A worker brief the lint accepts: it names its own attempt and nothing else it rejects."""
    path = folder / f'{attempt}-brief.md'
    path.write_text(f'Attempt {attempt}: fixture brief.\n', encoding='utf-8')
    return str(path)


def start(home, attempt, provider):
    return cmd(home, 'attempt-start', attempt, '--task', 'job', '--stage', 'review', '--scope', 'alpha', '--provider', provider, '--model', 'fixture', '--checkout', str(SCRIPT.parent), '--brief', brief(home, attempt))


def test_failed_retry_and_unknown_cost(tmp_path):
    start(tmp_path, 'try1', 'claude')
    cmd(tmp_path, 'attempt-close', 'try1', 'failed', '--tokens', '40')
    start(tmp_path, 'try2', 'codex')
    cmd(tmp_path, 'attempt-check', 'try2', '--scope', 'alpha', '--checkout', str(SCRIPT.parent))
    cmd(tmp_path, 'attempt-close', 'try2', 'accepted', '--tokens', '60')
    report = cmd(tmp_path, 'attempt-report', 'job')
    assert report['tokens_per_accepted'] == 100
    assert report['known_by_provider'] == {'claude': 40, 'codex': 60}
    start(tmp_path, 'try3', 'codex')
    cmd(tmp_path, 'attempt-close', 'try3', 'cancelled')
    report = cmd(tmp_path, 'attempt-report', 'job')
    assert report['tokens_per_accepted'] is None and report['unknown_attempts'] == 1
    assert 'closed' in cmd(tmp_path, 'attempt-close', 'try2', 'accepted', ok=False)


def test_wrong_scope_blocks_acceptance(tmp_path):
    start(tmp_path, 'try1', 'codex')
    assert 'mismatch' in cmd(tmp_path, 'attempt-check', 'try1', '--scope', 'beta', '--checkout', str(SCRIPT.parent), ok=False)
    assert 'verified' in cmd(tmp_path, 'attempt-close', 'try1', 'accepted', ok=False)


def test_usage_imports_do_not_double_count_cached_codex_input(tmp_path):
    for provider, usage, total in [
        ('claude', dict(input_tokens=10, output_tokens=4, cache_read_input_tokens=60, cache_creation_input_tokens=5), 79),
        ('codex', dict(input_tokens=70, cached_input_tokens=60, output_tokens=4, total_tokens=74), 74),
    ]:
        start(tmp_path, provider, provider)
        path = tmp_path / (provider + '.json')
        path.write_text(json.dumps(usage))
        receipt = cmd(tmp_path, 'attempt-close', provider, 'failed', '--usage-file', str(path))
        assert receipt['tokens'] == total
        assert receipt['usage'] == usage


def git(*args):
    subprocess.run(['git', *args], check=True, capture_output=True)


@pytest.fixture
def isolated_assignment(tmp_path):
    base, sibling, assigned = (tmp_path / name for name in ('base', 'sibling', 'assigned'))
    ledger = tmp_path / 'ledger'
    git('clone', '--local', '--no-hardlinks', '--no-checkout', str(SCRIPT.parents[1]), str(base))
    for path in (sibling, assigned):
        git('-C', str(base), 'worktree', 'add', '--detach', str(path))
    cmd(ledger, 'attempt-start', 'worker', '--task', 'job', '--stage', 'build', '--model', 'fixture',
        '--provider', 'codex', '--scope', 'alpha', '--checkout', str(base), '--isolated',
        '--brief', brief(tmp_path, 'worker'))
    def check(path, ok):
        return cmd(ledger, 'attempt-check', 'worker', '--scope', 'alpha', '--checkout', str(path),
                   '--assigned-checkout', str(assigned), ok=ok, cwd=path)
    return sibling, assigned, check


def test_isolated_worker_must_match_assignment_repo_and_starting_revision(isolated_assignment):
    sibling, assigned, check = isolated_assignment
    assert 'mismatch' in check(sibling, False)
    git('-C', str(assigned), 'checkout', '--detach', 'HEAD^')
    assert 'mismatch' in check(assigned, False)
    git('-C', str(assigned), 'checkout', '--detach', '-')
    assert check(assigned, True)['observed']['scope'] == 'alpha'


@pytest.mark.parametrize('stage, args, expected', [
    ('build', (), 'build'), ('review', (), 'review'), ('dispatch', (), 'other'),
    ('review', ('--kind', 'build'), 'build'), ('dispatch', ('--kind', 'qa'), 'qa'),
    ('dispatch', ('--kind', 'lookup'), 'lookup'), ('dispatch', ('--kind', 'summary'), 'summary'),
    ('dispatch', ('--kind', 'design'), 'design'), ('dispatch', ('--kind', 'review'), 'review'),
    ('dispatch', ('--kind', 'validate'), 'validate'), ('dispatch', ('--kind', 'other'), 'other'),
])
def test_start_persists_explicit_or_stage_derived_kind(tmp_path, stage, args, expected):
    model = 'gpt-6.3-astra' if expected == 'design' else 'gpt-6.2-sol'
    cmd(tmp_path, 'attempt-start', 'worker', '--task', 'job', '--stage', stage, '--scope', 'alpha',
        '--provider', 'codex', '--model', model, '--checkout', str(SCRIPT.parents[1]), *args,
        '--brief', brief(tmp_path, 'worker'))
    assert json.loads((tmp_path / 'ledger.json').read_bytes())['attempts']['worker']['kind'] == expected


def test_start_rejects_unknown_kind_without_writing(tmp_path):
    args = ('attempt-start', 'worker', '--task', 'job', '--stage', 'build', '--scope', 'alpha',
            '--provider', 'codex', '--model', 'gpt-6.2-sol', '--checkout', str(SCRIPT.parents[1]))
    cmd(tmp_path, 'attempt-start', 'existing', *args[2:], '--kind', 'qa', '--brief', brief(tmp_path, 'existing'))
    cmd(tmp_path, 'attempt-close', 'existing', 'failed')
    ledger = tmp_path / 'ledger.json'
    before = ledger.read_bytes()
    cmd(tmp_path, *args, '--kind', 'invented', '--brief', brief(tmp_path, 'worker'), ok=False)
    assert ledger.read_bytes() == before


def test_start_and_close_persist_distinct_utc_timestamps(tmp_path, monkeypatch):
    import attempt_receipts
    from runpy import run_path

    monkeypatch.setenv('AGENT_CONDUCTOR_DIR', str(tmp_path))
    started, closed = '2026-11-25T12:00:00Z', '2026-11-25T12:04:32Z'
    main = run_path(str(SCRIPT))['main']
    monkeypatch.setattr(attempt_receipts, 'now', lambda: started, raising=False)
    assert main(['attempt-start', 'worker', '--task', 'job', '--stage', 'build', '--scope', 'alpha',
                 '--provider', 'codex', '--model', 'gpt-6.2-sol', '--checkout', str(SCRIPT.parents[1]),
                 '--brief', brief(tmp_path, 'worker')]) == 0
    monkeypatch.setattr(attempt_receipts, 'now', lambda: closed, raising=False)
    assert main(['attempt-close', 'worker', 'failed']) == 0
    row = json.loads((tmp_path / 'ledger.json').read_bytes())['attempts']['worker']
    assert (row['started'], row['closed']) == (started, closed)


def test_real_clock_writes_second_precision_utc_timestamps(tmp_path):
    start(tmp_path, 'worker', 'codex')
    cmd(tmp_path, 'attempt-close', 'worker', 'failed')
    row = json.loads((tmp_path / 'ledger.json').read_bytes())['attempts']['worker']
    utc = re.compile(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ')
    assert [bool(utc.fullmatch(row[field])) for field in ('started', 'closed')] == [True, True]


def test_close_accepts_limit_without_an_accepted_checkout(tmp_path):
    start(tmp_path, 'worker', 'claude')
    assert cmd(tmp_path, 'attempt-close', 'worker', 'limit')['outcome'] == 'limit'
    assert json.loads((tmp_path / 'ledger.json').read_bytes())['attempts']['worker']['outcome'] == 'limit'


@pytest.fixture
def review_attempt(tmp_path):
    ledger = tmp_path / 'ledger.json'
    ledger.write_text(json.dumps({'items': [dict(id=744, repo='alpha', note='before',
                                               updated='2026-11-24T00:00:00Z')]}), encoding='utf-8')
    opts = ('--task', '744', '--stage', 'review', '--scope', 'alpha', '--checkout', str(SCRIPT.parents[1]))
    cmd(tmp_path, 'attempt-start', 'first', *opts, '--provider', 'claude', '--model', 'claude-opus-5-5',
        '--brief', brief(tmp_path, 'first'))
    return ledger, opts


def test_simulated_review_limit_switches_once_and_keeps_item_note(tmp_path, review_attempt):
    from test_model_fallback import decision_has_label
    ledger, opts = review_attempt
    target = dict(provider='codex', providerInstanceId='codex', model='gpt-6.3-astra')
    decision = cmd(tmp_path, 'attempt-fallback', 'first', '--error', 'rate_limit_error', '--builder-provider', 'anthropic', '--item', '744')
    assert decision_has_label(decision, 'switch') and decision['same_family_review'] is False
    assert {field: decision[field] for field in target} == target
    cmd(tmp_path, 'attempt-start', 'retry', *opts, '--provider', 'codex', '--model', 'gpt-6.3-astra',
        '--brief', brief(tmp_path, 'retry'))
    before = ledger.read_bytes()
    data = json.loads(before)
    assert [(key, row['outcome'], row['switched_to'], row['switch_reason']) for key, row in data['attempts'].items() if 'switched_to' in row] == [('first', 'limit', target, 'rate_limit_error')]
    assert data['items'][0]['note'] == 'fallback: review claude-opus-5-5 -> gpt-6.3-astra (limit), once'
    result = run_fallback(tmp_path, 'retry', 'usage limit reached', '--item', '744')
    assert (result.returncode, len(result.stdout.splitlines())) == (3, 1), result.stderr
    assert decision_has_label(json.loads(result.stdout), 'already-switched') and ledger.read_bytes() == before


def run_fallback(home, attempt, error, *args):
    return subprocess.run([sys.executable, SCRIPT, 'attempt-fallback', attempt, '--error', error, *args],
                          capture_output=True, text=True, env=dict(os.environ, AGENT_CONDUCTOR_DIR=str(home)))


@pytest.mark.parametrize('attempt, error, code, expected', [
    ('missing', 'quota exceeded', 2, 'unknown'), ('worker', 'overloaded_error', 2, 'not-limit'),
    ('worker', 'quota exceeded', 4, 'no-target'),
])
def test_fallback_refusal_prints_json_without_writing(tmp_path, attempt, error, code, expected):
    from test_model_fallback import decision_has_label

    start(tmp_path, 'worker', 'claude')
    ledger = tmp_path / 'ledger.json'
    before = ledger.read_bytes()
    result = run_fallback(tmp_path, attempt, error)
    assert result.returncode == code, result.stderr
    assert len(result.stdout.splitlines()) == 1, result.stderr
    assert decision_has_label(json.loads(result.stdout), expected)
    assert ledger.read_bytes() == before


@pytest.fixture
def fixed_attempt_cli(tmp_path, monkeypatch):
    import attempt_receipts
    from datetime import datetime
    from runpy import run_path

    stamp = '2026-11-25T12:00:00Z'
    monkeypatch.setenv('AGENT_CONDUCTOR_DIR', str(tmp_path))
    monkeypatch.setattr(attempt_receipts, 'now', lambda: stamp, raising=False)
    monkeypatch.setattr('time.time', datetime.fromisoformat(stamp).timestamp)
    return run_path(str(SCRIPT))['main'], stamp


def test_fallback_records_truncated_single_line_reason_and_refreshes_item(review_attempt, fixed_attempt_cli, capsys):
    ledger, _ = review_attempt
    main, stamp = fixed_attempt_cli
    assert main(['attempt-fallback', 'first', '--error', 'quota\n' + 'x' * 114 + 'tail',
                 '--item', '744', '--builder-provider', 'claude']) == 0
    assert len(capsys.readouterr().out.splitlines()) == 1
    data = json.loads(ledger.read_bytes())
    assert data['attempts']['first']['switch_reason'] == 'quota ' + 'x' * 114
    assert data['attempts']['first']['closed'] == stamp
    assert data['items'][0]['updated'] == stamp


@pytest.mark.parametrize('args, expected', [
    ([], {'alpha': dict(claude=0, codex=1, other=0, flagged=[])}), (['--hours', '1'], {}),
])
def test_attempt_split_prints_json_for_selected_window(tmp_path, fixed_attempt_cli, capsys, args, expected):
    main, _ = fixed_attempt_cli
    row = dict(provider='codex', model='gpt-6.2-sol', stage='build', kind='build', outcome='failed',
               closed='2026-11-24T12:00:00Z', expected=dict(scope='alpha'))
    ledger = tmp_path / 'ledger.json'
    ledger.write_text(json.dumps(dict(items=[], attempts={'worker': row})), encoding='utf-8')
    before = ledger.read_bytes()
    assert main(['attempt-split', *args]) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1
    assert json.loads(out[0]) == expected
    assert ledger.read_bytes() == before


def test_review_fallback_to_builders_provider_leaves_ledger_unchanged(tmp_path, review_attempt):
    ledger, _ = review_attempt
    before = ledger.read_bytes()
    result = run_fallback(tmp_path, 'first', 'rate limit', '--builder-provider', 'openai')
    assert (result.returncode, json.loads(result.stdout)) == (4, {'action': 'no-target'})
    assert ledger.read_bytes() == before


@pytest.fixture
def trial_reviews(tmp_path):
    review = dict(task='job', kind='review', model='claude-sonnet-5-5', provider='claude',
                  outcome='accepted', tokens=None, closed='2026-12-03T00:00:00Z')
    opus = dict(review, model='claude-opus-5-5', closed='2026-12-17T23:59:59Z')
    rows = {'missed': review, 'clean': review, 'opus': opus,
            'late': dict(opus, closed='2026-12-18T00:00:00Z'),
            'early': dict(review, closed='2026-12-02T23:59:59Z'),
            'failed': dict(review, outcome='failed'), 'build': dict(review, kind='build')}
    ledger = tmp_path / 'ledger.json'
    ledger.write_text(json.dumps(dict(items=[], attempts=rows)), encoding='utf-8')
    return ledger


def test_trial_report_links_a_repeat_miss_once_and_counts_passed_reviews_by_model(tmp_path, trial_reviews):
    evidence = 'fix commit abc123'
    cmd(tmp_path, 'attempt-review-miss', 'missed', '--evidence', evidence)
    cmd(tmp_path, 'attempt-review-miss', 'missed', '--evidence', evidence)
    before = trial_reviews.read_bytes()
    assert json.loads(before)['attempts']['missed']['review_miss'] == evidence
    assert cmd(tmp_path, 'attempt-split', '--review-misses') == {
        'claude-sonnet-5-5': dict(passed=2, misses=1, miss_rate=0.5),
        'claude-opus-5-5': dict(passed=1, misses=0, miss_rate=0),
    }
    assert trial_reviews.read_bytes() == before


@pytest.mark.parametrize('attempt', ['failed', 'build', 'unknown'])
def test_only_passed_review_attempts_accept_miss_evidence(tmp_path, trial_reviews, attempt):
    before = trial_reviews.read_bytes()
    error = cmd(tmp_path, 'attempt-review-miss', attempt, '--evidence', 'fix abc123', ok=False)
    assert 'expected an accepted review attempt' in error
    assert trial_reviews.read_bytes() == before


@pytest.mark.parametrize('evidence, message', [('', 'review miss evidence is required'),
                                              ('later fix', 'review miss already recorded')])
def test_miss_keeps_existing_evidence_when_new_evidence_is_empty_or_different(tmp_path, trial_reviews,
                                                                            evidence, message):
    cmd(tmp_path, 'attempt-review-miss', 'missed', '--evidence', 'fix abc123')
    before = trial_reviews.read_bytes()
    assert message in cmd(tmp_path, 'attempt-review-miss', 'missed', '--evidence', evidence, ok=False)
    assert trial_reviews.read_bytes() == before


@pytest.fixture
def expiry_ledger(tmp_path, monkeypatch, fixed_attempt_cli, capsys):
    main, _ = fixed_attempt_cli
    monkeypatch.setenv('FLOWSTATE_DIR', str(tmp_path))
    monkeypatch.setenv('T3CODE_THREAD_ID', 'new')
    path = tmp_path / 'ledger.json'
    def call(*args):
        result = main(list(args))
        captured = capsys.readouterr()
        assert result == 0, captured.err
        return captured.out.splitlines()
    return path, call


OLD_START = '2026-11-24T11:00:00Z'
YOUNG_START = '2026-11-25T11:00:00Z'
EXPIRY_STAMP = '2026-11-25T12:00:00Z'
SUCCESSOR = dict(session='t3:new', seen='old', predecessor='t3:old')


def expiry_receipt(started=OLD_START, outcome='open', **fields):
    return dict(task='job', item=7, stage='build', provider='codex', tokens=None,
                expected=dict(scope='alpha'), started=started, outcome=outcome, **fields)


def test_attempt_report_bounds_worker_text_and_preserves_totals(expiry_ledger):
    path, call = expiry_ledger
    report = 'x' * 500 + '\nlast line'
    row = dict(expiry_receipt(outcome='accepted', model='fixture', closed=EXPIRY_STAMP, report=report), tokens=75)
    path.write_text(json.dumps(dict(attempts={'worker': row})), encoding='utf-8')

    result = json.loads(call('attempt-report', 'job')[0])

    assert result['attempts'] == [dict(attempt='worker', provider='codex', model='fixture',
        stage='build', outcome='accepted', started=OLD_START, closed=EXPIRY_STAMP, tokens=75,
        report='x' * 237 + '...')]
    assert result['known_by_provider'] == {'codex': 75} and result['tokens_per_accepted'] == 75
    assert result['report_hint'] == 'Rerun attempt-report with --full for full receipts and reports.'
    assert json.loads(call('attempt-report', 'job', '--full')[0])['attempts'] == [dict(attempt='worker', **row)]


def test_write_expires_only_undelivered_attempts_over_the_age_limit(expiry_ledger):
    path, call = expiry_ledger
    rows = dict(stale=expiry_receipt(), young=expiry_receipt(YOUNG_START),
                boundary=expiry_receipt('2026-11-24T12:00:00Z'),
                delivered=expiry_receipt(delivered=YOUNG_START, report='Done'))
    path.write_text(json.dumps(dict(attempts=rows)), encoding='utf-8')

    call('add', '--repo', 'alpha', '--title', 'New item')

    expected = dict(rows, stale=dict(rows['stale'], outcome='expired', closed=EXPIRY_STAMP))
    assert json.loads(path.read_bytes())['attempts'] == expected
    assert json.loads(call('attempt-report', 'job', '--full')[0])['attempts'][0] == dict(attempt='stale', **expected['stale'])


@pytest.mark.parametrize('attempts, detail', [
    ({'stale': expiry_receipt()}, 'no live attempt (expired stale)'),
    ({'stale': expiry_receipt(), 'fresh': expiry_receipt(YOUNG_START)}, 'owner=worker'),
    ({'stale': expiry_receipt(), 'live': expiry_receipt('2026-11-24T10:00:00Z',
                                                       delivered=YOUNG_START, report='Done')}, 'owner=worker'),
    ({'fresh': expiry_receipt(YOUNG_START, 'failed'), 'stale': expiry_receipt()}, 'owner=worker'),
    ({}, 'owner=worker'),
])
def test_takeover_and_running_list_show_receipt_status_and_keep_item(expiry_ledger, attempts, detail):
    path, call = expiry_ledger
    item = dict(id=7, repo='alpha', title='Build', state='running', branch='plan', owner='worker', note='keep')
    item['from'] = None
    path.write_text(json.dumps(dict(items=[item], attempts=attempts, conductors={'alpha': SUCCESSOR},
                                    settled={'t3:old': {'root': "--david"[2:]}})), encoding='utf-8')

    takeover = call('takeover', '--repo', 'alpha')
    running = call('list', '--running', '--repo', 'alpha')

    assert [line for line in takeover if line.startswith('running:')] == [f'running: #7 branch=plan {detail}']
    assert running == [f'#7 [running] branch=plan {detail} note=keep']
    stored = json.loads(path.read_bytes())
    assert stored['items'] == [item]
    expected = dict(attempts, stale=dict(attempts['stale'], outcome='expired', closed=EXPIRY_STAMP)) if attempts else {}
    assert stored['attempts'] == expected


def test_expired_attempt_accepts_a_late_report(expiry_ledger, monkeypatch):
    from flowstate_core import attempt_delivery
    from attempt_receipts import snapshot

    path, call = expiry_ledger
    checkout = str(SCRIPT.parent)
    row = expiry_receipt(outcome='expired', closed=YOUNG_START, observed=snapshot(checkout, 'alpha'))
    path.write_text(json.dumps(dict(attempts={'stale': row})), encoding='utf-8')
    report = path.with_name('report.txt')
    report.write_text('Done', encoding='utf-8')
    monkeypatch.setattr(attempt_delivery, 'now', lambda: EXPIRY_STAMP)
    call('attempt-deliver', 'stale', '--checkout', checkout, '--report', str(report))

    assert json.loads(path.read_bytes())['attempts']['stale'] == dict(
        row, report='Done', delivered=EXPIRY_STAMP, delivered_thread='new')


def test_expired_attempt_accepts_a_late_close(expiry_ledger):
    path, call = expiry_ledger
    row = expiry_receipt(outcome='expired', closed='2026-11-25T11:30:00Z')
    path.write_text(json.dumps(dict(attempts={'stale': row})), encoding='utf-8')

    result = call('attempt-close', 'stale', 'failed', '--tokens', '17')

    expected = dict(row, outcome='failed', tokens=17, closed=EXPIRY_STAMP, expired_at=row['closed'])
    assert json.loads(result[0]) == expected
    assert json.loads(path.read_bytes())['attempts']['stale'] == json.loads(result[0])


def test_attempt_start_releases_a_stale_slot_without_another_write(expiry_ledger):
    from attempt_receipts import snapshot

    path, call = expiry_ledger
    row = dict(expiry_receipt(), expected=snapshot(str(SCRIPT.parent), 'alpha'))
    path.write_text(json.dumps(dict(attempts={'stale': row})), encoding='utf-8')

    call('attempt-start', 'retry', '--task', 'job', '--stage', 'build', '--scope', 'alpha',
         '--provider', 'codex', '--model', 'fixture', '--checkout', str(SCRIPT.parent),
         '--brief', brief(path.parent, 'retry'))

    rows = json.loads(path.read_bytes())['attempts']
    assert rows['stale'] == dict(row, outcome='expired', closed=EXPIRY_STAMP)
    assert rows['retry']['outcome'] == 'open'


def commit(repo, message):
    git('-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@example.com', '-c', 'core.hooksPath=',
        'commit', '--allow-empty', '-m', message)


@pytest.fixture
def parent_checkout(tmp_path):
    """A parent checkout one commit behind origin/main, already fetched, with a local edit."""
    origin, parent, other = (tmp_path / name for name in ('origin.git', 'parent', 'other'))
    git('init', '--bare', '-b', 'main', str(origin))
    git('init', '-b', 'main', str(parent))
    commit(parent, 'base')
    git('-C', str(parent), 'remote', 'add', 'origin', str(origin))
    git('-C', str(parent), 'push', 'origin', 'main')
    git('clone', str(origin), str(other))
    commit(other, 'landed elsewhere')
    git('-C', str(other), 'push', 'origin', 'main')
    git('-C', str(parent), 'fetch', 'origin')
    (parent / 'wip.txt').write_text('uncommitted\n', encoding='utf-8')
    return parent


def isolated_start(tmp_path, parent, ok, *extra):
    return cmd(tmp_path / 'ledger', 'attempt-start', 'worker', '--task', 'job', '--stage', 'build', '--scope', 'alpha',
               '--provider', 'codex', '--model', 'fixture', '--checkout', str(parent), *extra,
               '--brief', brief(tmp_path, 'worker'), ok=ok)


def head(repo):
    return subprocess.run(['git', '-C', str(repo), 'rev-parse', 'HEAD'], check=True, capture_output=True,
                          text=True).stdout.strip()


def test_isolated_dispatch_from_a_stale_parent_is_refused_and_names_the_fix(tmp_path, parent_checkout):
    parent = parent_checkout
    before = head(parent)
    error = isolated_start(tmp_path, parent, False, '--isolated')
    assert 'behind origin/main' in error and 'merge --ff-only origin/main' in error
    ledger = tmp_path / 'ledger' / 'ledger.json'
    assert not ledger.exists() or not json.loads(ledger.read_bytes()).get('attempts')
    assert head(parent) == before and (parent / 'wip.txt').read_text(encoding='utf-8') == 'uncommitted\n'


def test_isolated_dispatch_pinned_to_an_older_base_ref_starts(tmp_path, parent_checkout):
    pinned = head(parent_checkout)
    row = isolated_start(tmp_path, parent_checkout, True, '--isolated', '--base-ref', pinned)
    assert row['expected']['revision'] == pinned


def test_isolated_dispatch_on_an_unknown_base_ref_is_refused(tmp_path, parent_checkout):
    error = isolated_start(tmp_path, parent_checkout, False, '--isolated', '--base-ref', 'origin/missing')
    assert "cannot resolve base ref 'origin/missing'" in error


@pytest.mark.parametrize('case', ['current', 'own-commits', 'shared'])
def test_dispatch_that_is_not_a_stale_isolated_parent_starts(tmp_path, parent_checkout, case):
    parent = parent_checkout
    if case == 'current':
        git('-C', str(parent), 'merge', '--ff-only', 'origin/main')
    elif case == 'own-commits':
        commit(parent, 'candidate under review')
    extra = () if case == 'shared' else ('--isolated',)
    assert isolated_start(tmp_path, parent, True, *extra)['expected']['revision'] == head(parent)
