"""A throwaway git repo, a prevention receipt and two replay files: what closure verification reads. Not runtime."""
import hashlib
import json
import subprocess

import bounty_constants as K
from bounty_verify import closure_errors
from testkit import replay_record

ISSUE = 7
CHECK = 'drag-on-handle-moves-slider'
CLEAN = [False] * K.REPLAY_RUNS
BROKEN = [True] * K.REPLAY_RUNS
FIXED_START = 100  # context ids for the fixed replay, clear of any broken replay's
RECEIPT_NAME = 'prevention.json'


def git(path, *args):
    done = subprocess.run(['git', '-C', str(path), '-c', 'core.hooksPath=/dev/null', '-c', 'user.name=t',
                           '-c', 'user.email=t@t', *args], capture_output=True, text=True, check=True)
    return done.stdout.strip()


def commit(path, message):
    git(path, 'commit', '-q', '--allow-empty', '-m', message)
    return git(path, 'rev-parse', 'HEAD')


def build_repo(path):
    """A repo with a broken commit, a commit that says Fixes #ISSUE, and a tag `alias` on the broken one."""
    git(path, 'init', '-q')
    broken = commit(path, 'Add the prompt')
    fixed = commit(path, f'Keep the handle clear\n\nFixes #{ISSUE}')
    git(path, 'tag', 'alias', broken)
    return {'path': path, 'broken': broken, 'fixed': fixed}


class Case:
    """A retro, its receipt and the two replay files, written under one folder."""

    def __init__(self, base, repo, issue=ISSUE, fixed='fixed', fixed_start=FIXED_START):
        self.base, self.repo = base, repo
        self.broken_rev = repo['broken']
        self.fixed_rev = repo['fixed'] if fixed == 'fixed' else fixed
        self.write_replay(self.broken_rev, replay_record(BROKEN))
        self.write_replay(self.fixed_rev, replay_record(CLEAN, start=fixed_start))
        revisions = {rev: {'resolved_sha': git(repo['path'], 'rev-parse', f'{rev}^{{commit}}'),
                           'replay_file': self.replay_path(rev), 'replay_sha256': self.digest(rev)}
                     for rev in (self.broken_rev, self.fixed_rev)}
        self.save_receipt({'check': CHECK, 'broken_rev': self.broken_rev, 'fixed_rev': self.fixed_rev,
                           'broken_result': K.CHECK_FAILS, 'fixed_result': K.CHECK_PASSES, 'revisions': revisions})
        self.retro = {'issue': issue, 'fingerprint': 'fingerprint-one', 'escape_reason': 'no-check-existed',
                      'why': 'nothing dragged from the handle', 'link': 'docs/retro/7.md',
                      'prevention': {'check': CHECK, 'broken_rev': self.broken_rev, 'fixed_rev': self.fixed_rev,
                                     'broken_result': K.CHECK_FAILS, 'fixed_result': K.CHECK_PASSES, 'receipt': RECEIPT_NAME}}

    def replay_path(self, rev):
        return f'{rev[:K.FINGERPRINT_LEN]}/{CHECK}{K.RECEIPT_SUFFIX}'

    def digest(self, rev):
        return hashlib.sha256((self.base / self.replay_path(rev)).read_bytes()).hexdigest()

    def write_replay(self, rev, record):
        target = self.base / self.replay_path(rev)
        target.parent.mkdir(exist_ok=True)
        target.write_text(json.dumps(record))

    def receipt(self):
        return json.loads((self.base / RECEIPT_NAME).read_text())

    def save_receipt(self, receipt):
        (self.base / RECEIPT_NAME).write_text(json.dumps(receipt))

    def save_retro(self, path):
        path.write_text(json.dumps(self.retro))
        return str(path)

    def rehash(self, rev):
        receipt = self.receipt()
        receipt['revisions'][rev]['replay_sha256'] = self.digest(rev)
        self.save_receipt(receipt)

    def errors(self, issue=ISSUE):
        return closure_errors(issue, self.retro, self.base, self.repo['path'])
