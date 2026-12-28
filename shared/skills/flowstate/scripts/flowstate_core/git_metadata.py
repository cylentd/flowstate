"""Compare receipt-bound Git metadata without running candidate Git commands."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

from .conductor_registry import Fail

COMMON_CONFIG = 'common config'
COMMON_FILES = {
    COMMON_CONFIG: 'config',
    'common hooks': 'hooks',
    'common info/attributes': 'info/attributes',
    'common info/exclude': 'info/exclude',
}
LOCAL_CONFIG = 'worktree config'
UNVERIFIED = 'Git metadata unverified'
VERIFIED = 'Git metadata verified against the builder receipt'
T3_CONFIG_DIGEST = 'without T3 merge-base entries'
T3_CONFIG_KEYS = (b't3-merge-base', b'gh-merge-base')
SHARED_CONFIG_DIGEST = 'without branch tracking entries'
BRANCH_TRACKING = 'branch tracking digests'
BRANCH_CONFIG_PREFIX = b'branch.'
BRANCH_TRACKING_KEYS = (b'remote', b'merge')
T3_MERGE_BASE_REF = b't3-merge-base-ref'
SCOPED_T3_REFS = 'with branch-scoped T3 merge-base refs'
SCOPED_BRANCH_CONFIG = 'with branch-scoped config'
SHARED_PREFIXES = 'authenticated shared config prefix candidates'
WORKTREE_BRANCH = 'worktree branch'
BRANCH_HEAD_PREFIX = b'ref: refs/heads/'
REFTABLE_HEAD = BRANCH_HEAD_PREFIX + b'.invalid'  # The actual HEAD lives in the reftable.
DETACHED_HEAD = re.compile(rb'(?:[0-9a-f]{40}|[0-9a-f]{64})')  # Git SHA-1 and SHA-256 object IDs.
INVALID_REF_BYTES = re.compile(rb'[\x00-\x20\x7f~^:?*\[\\]')
CONFIG_PARSE_TIMEOUT = 10  # Parsing a local config requires no discovery or I/O beyond stdin.


def canonical(path):
    return os.path.normcase(str(Path(path).resolve()))


def read_pointer(file, prefix=''):
    value = os.fsdecode(file.read_bytes().rstrip(b'\r\n'))
    if not value.startswith(prefix) or not value.removeprefix(prefix):
        raise ValueError
    return (file.parent / value.removeprefix(prefix)).resolve()


def git_dir_at(tree):
    dotgit = tree / '.git'
    if dotgit.is_dir():
        return dotgit.resolve()
    return read_pointer(dotgit, 'gitdir: ')


def common_dir_at(gitdir):
    try:
        return read_pointer(gitdir / 'commondir')
    except FileNotFoundError:
        return gitdir


def discover_tree(start):
    for parent in (start, *start.parents):
        if mode_at(parent / '.git') is not None:
            return parent
        if (parent / 'HEAD').is_file() and (parent / 'objects').is_dir() and (parent / 'refs').is_dir():
            return parent
    raise ValueError


def bound_tree(checkout, expected):
    found = checkout
    try:
        start = Path(checkout).resolve(strict=True)
        found = canonical(start)
        if start.is_dir():
            found = canonical(discover_tree(start))
            if found == expected:
                return Path(expected)
    except (OSError, RuntimeError, ValueError):
        pass
    raise Fail('worker checkout mismatch; use the checkout verified for this attempt\n'
               f'tree: assigned {expected}, got {found}', 2)


def discover_common_dir(cwd):
    """Locate a repo-local ledger before any receipt check can start Git."""
    start = Path(cwd or Path.cwd()).resolve()
    explicit = os.environ.get('GIT_DIR')
    if explicit:
        gitdir = (start / explicit).resolve()
    else:
        tree = discover_tree(start)
        gitdir = git_dir_at(tree) if mode_at(tree / '.git') is not None else tree
    if not (gitdir / 'HEAD').is_file():
        raise ValueError
    override = os.environ.get('GIT_COMMON_DIR')
    return (start / override).resolve() if override else common_dir_at(gitdir)


def local_dir(tree, common):
    """Require the filesystem Git layout to agree with the trusted common directory."""
    try:
        tree, common = Path(tree).resolve(), Path(common).resolve()
        gitdir = git_dir_at(tree)
        if common_dir_at(gitdir) != common:
            raise ValueError
        if gitdir != common and (gitdir.parent != common / 'worktrees'
                                 or read_pointer(gitdir / 'gitdir') != tree / '.git'):
            raise ValueError
        return gitdir
    except (OSError, RuntimeError, ValueError):
        raise Fail('worker checkout mismatch: Git metadata layout; check the assigned checkout', 2) from None


def mode_at(path):
    try:
        return path.lstat().st_mode
    except FileNotFoundError:
        return None


def system_git_locations():
    """Identify supported installations independently of the caller's PATH."""
    if os.name != 'nt':
        return [(Path(root), Path(directory) / 'git') for root, directory in (
            ('/usr/bin', '/usr/bin'), ('/usr/bin', '/bin'),
            ('/usr/local', '/usr/local/bin'), ('/opt/homebrew', '/opt/homebrew/bin'),
        )]
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows\CurrentVersion',
                        access=winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
        roots = []
        for name in ('ProgramFilesDir', 'ProgramFilesDir (x86)'):
            try:
                value, _ = winreg.QueryValueEx(key, name)
                roots.append(Path(value))
            except FileNotFoundError:
                continue
    return [(root, root / 'Git/cmd/git.exe') for root in roots]


def trusted_git():
    for root, candidate in system_git_locations():
        git = candidate.resolve()
        if not git.is_relative_to(root) or not git.is_file() or not os.access(git, os.X_OK):
            continue
        if git.parent == Path.cwd().resolve():
            continue
        try:
            discover_tree(git.parent)
        except ValueError:
            return git
    raise ValueError


def config_entries(data):
    """Parse the exact bytes hashed by the receipt, outside the candidate checkout."""
    if b'\x00' in data:
        raise ValueError
    git = trusted_git()
    env = {key: os.environ[key] for key in ('SYSTEMROOT', 'WINDIR') if key in os.environ}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
    result = subprocess.run([git, 'config', '--file', '-', '--no-includes', '--list', '--null'],
                            cwd=git.anchor, env=env, input=data, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=CONFIG_PARSE_TIMEOUT,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode or (result.stdout and not result.stdout.endswith(b'\x00')):
        raise ValueError
    return result.stdout.split(b'\x00')[:-1]


def branch_entry(entry):
    key = entry.partition(b'\n')[0]
    section, _, suffix = key.rpartition(b'.')
    branch = section.removeprefix(BRANCH_CONFIG_PREFIX) if section.startswith(BRANCH_CONFIG_PREFIX) else b''
    return branch, suffix


def t3_entry(entry):
    branch, suffix = branch_entry(entry)
    return bool(branch) and suffix in T3_CONFIG_KEYS


def entries_digest(entries):
    return hashlib.sha256(b''.join(entry + b'\x00' for entry in entries)).hexdigest()


def branch_config_entries(entries, branch_keys=None):
    shared, owned = [], {}
    for entry in entries:
        branch, suffix = branch_entry(entry)
        if branch and (branch_keys is None or suffix in branch_keys):
            # Keep each branch's entries in order relative to shared entries, including includes.
            owned.setdefault(hashlib.sha256(branch).hexdigest(), []).append((len(shared), entry.hex()))
        else:
            shared.append(entry)
    return shared, owned


def branch_config_digests(shared, tracking, mode):
    return {
        SHARED_CONFIG_DIGEST: node_digest(['file', mode, entries_digest(shared)]),
        BRANCH_TRACKING: {branch: node_digest(values) for branch, values in tracking.items()},
    }


def shared_prefixes(shared, candidate_tracking, mode, branch):
    """Try only an unrelated T3 ref suffix appended after the candidate tracking entries."""
    last_candidate_position = max((position for position, _ in candidate_tracking), default=0)
    digest = hashlib.sha256()
    prefixes = []
    for position, entry in enumerate(shared):
        owner, suffix = branch_entry(entry)
        if (position >= last_candidate_position and owner and suffix == T3_MERGE_BASE_REF
                and hashlib.sha256(owner).hexdigest() != branch):
            prefixes.append(node_digest(['file', mode, digest.hexdigest()]))
        else:
            prefixes.clear()
        digest.update(entry + b'\x00')
    return prefixes


def scoped_config_digests(entries, mode, *, recover_for=None):
    """Keep reservation evidence for all branches until the worktree is assigned."""
    shared, tracking = branch_config_entries(entries, BRANCH_TRACKING_KEYS)
    digests = branch_config_digests(shared, tracking, mode)
    digests[T3_CONFIG_DIGEST] = node_digest(['file', mode, entries_digest(entries)])
    if recover_for is not None:
        digests[SHARED_PREFIXES] = shared_prefixes(shared, tracking.get(recover_for, ()), mode, recover_for)
    branch_shared, branch_tracking = branch_config_entries(entries, (*BRANCH_TRACKING_KEYS, T3_MERGE_BASE_REF))
    digests[SCOPED_T3_REFS] = branch_config_digests(branch_shared, branch_tracking, mode)
    digests[SCOPED_BRANCH_CONFIG] = branch_config_digests(*branch_config_entries(entries), mode)
    return digests


def node_digest(node):
    return hashlib.sha256(json.dumps(node).encode('ascii')).hexdigest()


def legacy_prefix(data, mode, legacy):
    """Find an exact, authenticated original prefix at a physical line boundary."""
    digest = hashlib.sha256()
    offset = 0
    for line in data.splitlines(keepends=True):
        if node_digest(['file', mode, digest.hexdigest()]) == legacy:
            return offset
        digest.update(line)
        offset += len(line)
    return None


def config_content_digest(data, mode, legacy, *, scoped=False, recover_for=None):
    entries = config_entries(data)
    if legacy is None:
        protected = [entry for entry in entries if not t3_entry(entry)]
        return scoped_config_digests(protected, mode, recover_for=recover_for) if scoped else entries_digest(protected)
    raw = hashlib.sha256(data).hexdigest()
    if node_digest(['file', mode, raw]) == legacy:
        return raw
    offset = legacy_prefix(data, mode, legacy)
    if offset is not None:
        added = config_entries(data[offset:])
        original = data[:offset]
        if added and all(t3_entry(entry) for entry in added) and entries == config_entries(original) + added:
            return hashlib.sha256(original).hexdigest()
    return raw


def fingerprint_node(path, directory=False, *, config=False, legacy=None, scoped=False, recover_for=None):
    mode = mode_at(path)
    if mode is None:
        return None
    if stat.S_ISREG(mode):
        permissions = stat.S_IMODE(mode)
        with path.open('rb') as stream:
            digest = (config_content_digest(stream.read(), permissions, legacy, scoped=scoped, recover_for=recover_for)
                      if config
                      else hashlib.file_digest(stream, 'sha256').hexdigest())
            return ['file', permissions, digest]
    if directory and stat.S_ISDIR(mode) and path.resolve() == path:
        children = sorted(path.iterdir(), key=lambda entry: entry.name)
        return ['dir', stat.S_IMODE(mode), [(child.name, fingerprint_node(child, directory=True))
                                           for child in children]]
    raise ValueError


def fingerprint(root, path, category, *, legacy=None, scoped=False, recover_for=None):
    try:
        target = root / path
        if target.parent.resolve() != target.parent:
            raise ValueError
        config = category == COMMON_CONFIG
        node = fingerprint_node(target, directory=category == 'common hooks', config=config, legacy=legacy,
                                scoped=scoped, recover_for=recover_for)
        if config and scoped:
            if node is None:
                absent = node_digest(None)
                branch_digests = {SHARED_CONFIG_DIGEST: absent, BRANCH_TRACKING: {}}
                return {T3_CONFIG_DIGEST: absent, **branch_digests, SCOPED_T3_REFS: branch_digests,
                        SCOPED_BRANCH_CONFIG: branch_digests}
            return node[-1]
        digest = node_digest(node)
        return {T3_CONFIG_DIGEST: digest} if config and legacy is None else digest
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
        raise Fail(f'cannot verify Git metadata: {category}; inspect the repository metadata', 2) from None


def common_snapshot(common, *, legacy_config=None, scoped=False, recover_for=None):
    root = Path(common).resolve()
    return {category: fingerprint(root, path, category, legacy=legacy_config, scoped=scoped, recover_for=recover_for)
            for category, path in COMMON_FILES.items()}


def worktree_branch(gitdir):
    """Read the checkout's symbolic branch without consulting candidate Git or guessing from refs."""
    try:
        head = gitdir / 'HEAD'
        if not stat.S_ISREG(head.lstat().st_mode):
            raise ValueError
        value = head.read_bytes().rstrip(b'\r\n')
        if DETACHED_HEAD.fullmatch(value):
            return None
        branch = value.removeprefix(BRANCH_HEAD_PREFIX)
        if (value == REFTABLE_HEAD or not value.startswith(BRANCH_HEAD_PREFIX)
                or not branch or INVALID_REF_BYTES.search(branch)):
            raise ValueError
        return hashlib.sha256(branch).hexdigest()
    except (OSError, ValueError):
        raise Fail('cannot verify Git metadata: worktree branch; inspect the checkout HEAD', 2) from None


def local_snapshot(gitdir, *, scoped=False):
    candidate = {'gitdir': canonical(gitdir), LOCAL_CONFIG: fingerprint(gitdir, 'config.worktree', LOCAL_CONFIG)}
    if scoped:
        candidate[WORKTREE_BRANCH] = worktree_branch(gitdir)
    return candidate


def compare(expected, actual, category):
    if expected != actual:
        raise Fail(f'Git metadata changed: {category}; restore the trusted metadata or contact the Lead', 2)


def scoped_baseline(baseline):
    config = baseline['common'].get(COMMON_CONFIG)
    return isinstance(config, dict) and SHARED_CONFIG_DIGEST in config


def compare_scoped_config(expected, actual, branch):
    if branch is None:
        # Without an assigned branch, compare the full normalized config.
        compare(expected[T3_CONFIG_DIGEST], actual[T3_CONFIG_DIGEST], COMMON_CONFIG)
        return
    if SCOPED_BRANCH_CONFIG in expected:
        expected, actual = expected[SCOPED_BRANCH_CONFIG], actual[SCOPED_BRANCH_CONFIG]
    elif SCOPED_T3_REFS in expected:
        expected, actual = expected[SCOPED_T3_REFS], actual[SCOPED_T3_REFS]
    if expected[SHARED_CONFIG_DIGEST] not in actual.get(SHARED_PREFIXES, ()):
        compare(expected[SHARED_CONFIG_DIGEST], actual[SHARED_CONFIG_DIGEST], COMMON_CONFIG)
    compare(expected[BRANCH_TRACKING].get(branch), actual[BRANCH_TRACKING].get(branch), COMMON_CONFIG)


def verify_common(baseline, common, branch=None):
    compare(common, canonical(common), 'common Git directory')
    expected = baseline['common'].get(COMMON_CONFIG)
    legacy_config = expected if isinstance(expected, str) else None
    scoped = scoped_baseline(baseline)
    recover_for = branch if scoped and SCOPED_T3_REFS not in expected else None
    current = common_snapshot(common, legacy_config=legacy_config, scoped=scoped, recover_for=recover_for)
    for category in COMMON_FILES:
        if scoped and category == COMMON_CONFIG:
            compare_scoped_config(expected, current[category], branch)
        else:
            compare(baseline['common'].get(category), current[category], category)


def verify_baseline(baseline, tree, identity):
    common = identity['repo']
    scoped = scoped_baseline(baseline)
    if not scoped:
        verify_common(baseline, common)
    gitdir = local_dir(tree, common)
    candidate = local_snapshot(gitdir, scoped=scoped)
    if 'local' in baseline:
        compare(baseline['local'].get('gitdir'), candidate['gitdir'], 'worktree Git directory')
        if scoped:
            compare(baseline['local'][WORKTREE_BRANCH], candidate[WORKTREE_BRANCH], WORKTREE_BRANCH)
        compare(baseline['local'].get(LOCAL_CONFIG), candidate[LOCAL_CONFIG], LOCAL_CONFIG)
    if scoped:
        verify_common(baseline, common, candidate[WORKTREE_BRANCH])
    return candidate


def verify_receipt(rows, attempt, checkout):
    row = rows.get(attempt) if attempt is not None else None
    if not row or 'git_metadata' not in row:
        return f'{UNVERIFIED}: no builder Git metadata baseline'
    if row.get('kind') not in ('build', 'design'):
        raise Fail('Git metadata receipt requires a builder attempt', 2)
    baseline = row['git_metadata']
    identity = row.get('observed')
    if identity is None and 'local' in baseline:
        identity = row['expected']
    if identity is None:
        verify_common(baseline, row['expected']['repo'])
    else:
        verify_baseline(baseline, bound_tree(checkout, identity['tree']), identity)
    if 'local' not in baseline:
        return f'{UNVERIFIED}: builder worktree baseline requires check-in'
    return VERIFIED
