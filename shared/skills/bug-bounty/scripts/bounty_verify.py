"""Closure verification: an issue closes only when the receipt, the replay files and git history back the retro.

The retro's own strings (`broken_result`, `fixed_result`) are never trusted. The verdicts are recomputed from the
replay runs, the replay files are checked against the hashes in the receipt, and the revisions are resolved in the
repository.
"""
import hashlib
import json
import re
import subprocess
from pathlib import Path

import bounty_constants as K
from bounty_replay_check import replay_errors
from bounty_retro import can_close
from bounty_triage import replay_verdict

SIDES = (('broken', K.REPRODUCED), ('fixed', K.NOT_REPRODUCED))


def read_json(path):
    return json.loads(Path(path).read_text())


def repo_sha(repo, rev):
    """The commit `rev` names in `repo`, or None when git does not know it."""
    done = subprocess.run(['git', '-C', str(repo), 'rev-parse', '--verify', '--quiet', f'{rev}^{{commit}}'],
                          capture_output=True, text=True)
    return done.stdout.strip() or None


def fixes_commit_exists(repo, issue, broken, fixed):
    done = subprocess.run(['git', '-C', str(repo), 'log', '--format=%B', f'{broken}..{fixed}'],
                          capture_output=True, text=True, check=True)
    return re.search(K.FIXES_PATTERN.replace('{n}', str(issue)), done.stdout) is not None


def receipt_errors(receipt, prevention):
    return [f"receipt {field} {receipt.get(field)!r} differs from the retro {prevention[field]!r}"
            for field in ('broken_rev', 'fixed_rev') if receipt.get(field) != prevention[field]]


def load_replay(receipt, rev, receipt_dir):
    """The replay record for `rev` and the reasons it cannot be trusted."""
    entry = (receipt.get('revisions') or {}).get(rev)
    if not entry:
        return None, [f'receipt has no revision entry for {rev}']
    path = receipt_dir / entry['replay_file']
    if not path.exists():
        return None, [f"replay file not found: {entry['replay_file']}"]
    if hashlib.sha256(path.read_bytes()).hexdigest() != entry['replay_sha256']:
        return None, [f"replay file hash differs from the receipt: {entry['replay_file']}"]
    return read_json(path), []


def side_errors(side, want, record, entry, repo, rev):
    errors = [f'{side} replay: {reason}' for reason in replay_errors(record)]
    if errors:
        return errors
    verdict = replay_verdict(record.get('runs'))
    if verdict != want:
        errors.append(f'{side} replay verdict is {verdict}; expected {want}')
    if entry['resolved_sha'] != repo_sha(repo, rev):
        errors.append(f'{side} resolved_sha does not match {rev} in the repository')
    return errors


def context_ids(record):
    return {item['provenance']['context_id'] for item in record['per_run']}


def git_errors(issue, prevention, repo):
    broken, fixed = prevention['broken_rev'], prevention['fixed_rev']
    shas = {rev: repo_sha(repo, rev) for rev in (broken, fixed)}
    missing = [f'revision {rev} is not in the repository' for rev, sha in shas.items() if not sha]
    if missing:
        return missing
    if shas[broken] == shas[fixed]:
        return ['the broken and fixed revisions are the same commit']
    if not fixes_commit_exists(repo, issue, broken, fixed):
        return [f'no commit between {broken} and {fixed} says Fixes #{issue}']
    return []


def replay_errors_for(receipt, prevention, receipt_dir, repo):
    errors, records = [], {}
    for side, want in SIDES:
        rev = prevention[f'{side}_rev']
        record, problems = load_replay(receipt, rev, receipt_dir)
        errors += problems
        if record is not None:
            records[side] = record
            errors += side_errors(side, want, record, receipt['revisions'][rev], repo, rev)
    if len(records) == len(SIDES) and context_ids(records['broken']) & context_ids(records['fixed']):
        errors.append('the broken and fixed replays share a browser context')
    return errors


def closure_errors(issue, retro, base_dir, repo):
    """Why `issue` cannot close on `retro`. `base_dir` holds the receipt the retro names; `repo` is the git checkout."""
    errors = can_close(issue, retro)
    if errors:
        return errors
    prevention = retro['prevention']
    if not prevention.get('receipt'):
        return ['the prevention names no receipt: a closure needs the prevention receipt']
    path = Path(base_dir) / prevention['receipt']
    if not path.exists():
        return [f"receipt file not found: {prevention['receipt']}"]
    receipt = read_json(path)
    errors = receipt_errors(receipt, prevention)
    if errors:
        return errors
    return replay_errors_for(receipt, prevention, path.parent, repo) + git_errors(issue, prevention, repo)
