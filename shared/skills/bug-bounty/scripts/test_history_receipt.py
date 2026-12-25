"""A history receipt names the commit each replay ran on, the replay file it came from, and the server that answered."""
import hashlib
import json
import subprocess
from pathlib import Path

import bounty_constants as K
from bounty_fixtures import repo  # noqa: F401
from history import head_sha, run_history

VERDICTS = {'aaa': K.REPRODUCED, 'bbb': K.NOT_REPRODUCED}
SHAS = {'aaa': 'a' * 40, 'bbb': 'b' * 40}


def replay_that_writes(spec, url, out_dir):
    rev = url.removeprefix('url-')
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    (Path(out_dir) / f"{spec['id']}.json").write_text(json.dumps({'verdict': VERDICTS[rev], 'runs': [True, True]}))
    return {'verdict': VERDICTS[rev], 'runs': [True, True]}


def run(tmp_path, **options):
    return run_history({'id': 'card'}, {'broken': 'aaa', 'fixed': 'bbb'}, urls={'aaa': 'url-aaa', 'bbb': 'url-bbb'},
                       replay_fn=replay_that_writes, checkout_fn=lambda rev: None, out_dir=tmp_path, **options)


def test_each_revision_records_the_commit_it_resolved_to(tmp_path):
    got = run(tmp_path, resolve_fn=lambda rev: SHAS[rev])
    assert {rev: item['resolved_sha'] for rev, item in got['revisions'].items()} == SHAS


def test_each_revision_names_its_replay_file_and_that_files_hash(tmp_path):
    got = run(tmp_path, resolve_fn=lambda rev: SHAS[rev])
    entry = got['revisions']['aaa']
    assert entry['replay_file'] == 'aaa/card.json'
    assert entry['replay_sha256'] == hashlib.sha256((tmp_path / 'aaa' / 'card.json').read_bytes()).hexdigest()


def test_each_revision_records_which_server_answered(tmp_path):
    identity = {'aaa': {'url': 'http://127.0.0.1:1/', 'pid': 11}, 'bbb': {'url': 'http://127.0.0.1:2/', 'pid': 12}}
    got = run(tmp_path, identity_fn=lambda rev: identity[rev])
    assert {rev: item['server'] for rev, item in got['revisions'].items()} == identity


def test_without_a_resolver_the_commit_is_unknown_not_invented(tmp_path):
    assert run(tmp_path)['revisions']['aaa']['resolved_sha'] is None


def test_a_history_receipt_passes_the_closure_check_with_an_integer_issue(tmp_path, repo):
    from bounty_verify import closure_errors
    from closure_kit import CHECK, ISSUE, RECEIPT_NAME, git
    from testkit import replay_record
    records = {repo['broken']: replay_record([True] * K.REPLAY_RUNS), repo['fixed']: replay_record([False] * K.REPLAY_RUNS, start=100)}

    def write_replay(spec, url, out_dir):
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        (Path(out_dir) / f"{spec['id']}{K.RECEIPT_SUFFIX}").write_text(json.dumps(records[url]))
        return {'verdict': K.REPRODUCED if url == repo['broken'] else K.NOT_REPRODUCED}

    got = run_history({'id': CHECK}, {'broken': repo['broken'], 'fixed': repo['fixed']}, urls={rev: rev for rev in records},
                      replay_fn=write_replay, checkout_fn=lambda rev: None, out_dir=tmp_path,
                      resolve_fn=lambda rev: git(repo['path'], 'rev-parse', f'{rev}^{{commit}}'))
    (tmp_path / RECEIPT_NAME).write_text(json.dumps(got))
    retro = {'issue': ISSUE, 'fingerprint': 'fingerprint-one', 'escape_reason': 'no-check-existed', 'why': 'nothing dragged from the handle',
             'link': 'docs/retro/7.md', 'prevention': {**{key: got[key] for key in K.PREVENTION_FIELDS}, 'receipt': RECEIPT_NAME}}
    assert closure_errors(ISSUE, retro, tmp_path, repo['path']) == []


def test_head_sha_is_the_commit_a_worktree_is_actually_on(tmp_path):
    for args in (['init', '-q'], ['-c', 'core.hooksPath=/dev/null', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'one']):
        subprocess.run(['git', '-C', str(tmp_path), *args], check=True)
    expected = subprocess.run(['git', '-C', str(tmp_path), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True)
    assert head_sha(tmp_path) == expected.stdout.strip()
