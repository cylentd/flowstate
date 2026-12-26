"""Git and filesystem I/O for worktree_sweep.py. Every git call passes core.longpaths (one capture path
broke `git add` on 2026-11-20)."""
from datetime import timedelta
import fnmatch
import glob
import hashlib
import os
import shutil
import subprocess
import tempfile
import time

# Folder names (any path component) and file globs that a build recreates, so deleting them loses nothing.
CACHE_DIRS = ("node_modules", "dist", "dist-*", "build", ".vite", "__pycache__", ".pytest_cache",
              "coverage", "test-results", "playwright-report", ".cache", ".turbo", ".impeccable")
CACHE_FILES = ("*.log",)
LOCAL_SETTINGS = ".claude/settings.local.json"  # per-session allow rules, rebuilt by use
T3_RETENTION_S = timedelta(days=30).total_seconds()  # merged checkpoint history
# Ignored screenshots: copied to the capture store before removal (they no longer live in git).
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm")
# Untracked names that look like credentials: such a worktree is never snapshotted to a wip branch.
SECRET_PATTERNS = (".env*", "*.pem", "*.key", "*secret*", "*credential*", "id_rsa*")
# Present in a worktree's git dir while an operation is in progress.
MID_OP_MARKERS = ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG")
MAX_NAMES_REPORTED = 5  # names listed per "kept: ignored files" line
ERR_TAIL = 200  # characters of git stderr kept in a failure detail
XY_LEN, PATH_AT = 2, 3  # porcelain v1 entry: two status letters, a space, then the path


GIT_TIMEOUT_S = 120   # status or add on a 3 GB worktree on a busy disk; a hung git must not stall the hourly job
FETCH_TIMEOUT_S = 60  # a fetch that has not answered in a minute is treated as failed
TIMEOUT_RC = 124      # exit code reported for a timed-out call (the coreutils convention)
HASH_LEN = 8          # hex characters of a content hash used to name a colliding capture
JUNCTION_TAG = 0xA0000003  # Windows IO_REPARSE_TAG_MOUNT_POINT, as os.lstat reports it


def git(path, *args, env=None, timeout=GIT_TIMEOUT_S):
    """Run git. Never prompts for credentials. A timeout returns TIMEOUT_RC instead of raising."""
    env = dict(os.environ if env is None else env, GIT_TERMINAL_PROMPT="0")
    try:
        r = subprocess.run(["git", "-C", str(path), "-c", "core.longpaths=true", *args], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        return TIMEOUT_RC, "", f"timed out after {timeout}s"
    # rstrip only: the first line of `status --porcelain` can start with a space that is part of its status code.
    return r.returncode, r.stdout.rstrip(), r.stderr.strip()


def fetch(repo):
    return git(repo, "fetch", "origin", timeout=FETCH_TIMEOUT_S)[0] == 0


def list_worktrees(repo):
    """[{path, head, branch|None, locked}] with the main checkout first."""
    _, out, _ = git(repo, "worktree", "list", "--porcelain")
    rows, cur = [], None
    for line in out.splitlines() + [""]:
        if not line:
            if cur:
                rows.append(cur)
            cur = None
        elif line.startswith("worktree "):
            cur = {"path": line.split(" ", 1)[1], "head": "", "branch": None, "locked": False}
        elif cur is not None and line.startswith("HEAD "):
            cur["head"] = line.split(" ", 1)[1]
        elif cur is not None and line.startswith("branch "):
            cur["branch"] = line.split(" ", 1)[1].removeprefix("refs/heads/")
        elif cur is not None and line.startswith("locked"):
            cur["locked"] = True
    return rows


def is_cache(rel):
    """A folder's rel ends with "/". CACHE_DIRS match folders only and CACHE_FILES match files only."""
    if rel == LOCAL_SETTINGS:
        return True
    *folders, file = rel.replace("\\", "/").split("/")  # a folder leaves file empty
    if any(fnmatch.fnmatch(p, pat) for p in folders for pat in CACHE_DIRS):
        return True
    return any(fnmatch.fnmatch(file, pat) for pat in CACHE_FILES)


class GitFailed(RuntimeError):
    """A git call whose answer a removal depends on failed or timed out: the worktree must be left alone."""


def _must(path, *args, env=None):
    """Run git and raise on any failure, so a timeout never reads as an empty (all clear) answer."""
    rc, out, err = git(path, *args, env=env)
    if rc != 0:
        raise GitFailed(f"git {' '.join(args[:2])} failed ({rc}): {err[-ERR_TAIL:]}")
    return out


def _names(path, *args, env=None):
    """The NUL-separated entries a git command prints."""
    return [e for e in _must(path, *args, env=env).split("\0") if e]


def _status(path, *args):
    return _names(path, "status", "--porcelain=v1", "-z", *args)


def shown(names):
    return ", ".join(names[:MAX_NAMES_REPORTED])


def changed_files(path):
    """(tracked-changed paths, untracked non-ignored paths), repo-relative."""
    tracked, untracked, skip = [], [], False
    for e in _status(path, "--untracked-files=all"):
        if skip:  # the origin path that follows a rename or copy entry
            skip = False
            continue
        code, rel = e[:XY_LEN], e[PATH_AT:]
        if code == "??":
            untracked.append(rel)
        else:
            tracked.append(rel)
            skip = "R" in code or "C" in code
    return tracked, untracked


def unsaved_index(path, *where):
    """Why the worktree's index must outlive this run, or "" when it is HEAD with no flags. A snapshot saves the
    disk only, so any other index keeps the worktree. where: --git-dir=..., for a worktree whose folder is gone."""
    # --ignore-submodules=none: a .gitmodules "ignore = all" would otherwise hide a staged submodule commit.
    staged = _names(path, *where, "diff-index", "--cached", "--name-only", "-z", "--ignore-submodules=none", "HEAD")
    if staged:
        return "staged changes: " + shown(staged)
    # ls-files -v: "S" is skip-worktree, a lower-case letter is assume-unchanged. Status never reports their edits.
    tagged = [e.split(" ", 1) for e in _names(path, *where, "ls-files", "-v", "-z")]
    hidden = [n for tag, n in tagged if tag == "S" or tag.islower()]
    return "files git status is told to skip: " + shown(hidden) if hidden else ""


def missing_unsaved_index(repo, path):
    """unsaved_index for a worktree whose folder is gone: git still holds its index, and removal drops it."""
    common = _must(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    wanted = os.path.normcase(os.path.realpath(os.path.join(path, ".git")))
    for pointer in glob.glob(os.path.join(glob.escape(common), "worktrees", "*", "gitdir")):
        admin = os.path.dirname(pointer)
        with open(pointer, encoding="utf-8") as fh:
            target = os.path.join(admin, fh.read().strip())  # git may write it relative to its own folder
        if os.path.normcase(os.path.realpath(target)) == wanted:
            return unsaved_index(repo, "--git-dir=" + admin)
    raise GitFailed("no git record of the missing worktree " + path)


def _rebuildable(rel, tracked_dirs):
    """is_cache, judged below the deepest folder that holds tracked files: a tracked build/ is source, not a cache.
    A match can only keep more: the part below it and the whole path must both be cache."""
    parts = rel.split("/")
    for i in range(len(parts) - 1, 0, -1):
        if "/".join(parts[:i]).casefold() in tracked_dirs:
            return rel == LOCAL_SETTINGS or (is_cache(rel) and is_cache("/".join(parts[i:])))
    return is_cache(rel)


def _tracked_dirs(path):
    """Folders holding a file that the index or HEAD tracks: a staged deletion or move must not make one a cache.
    Casefolded, because a folder recased on disk (build -> Build) keeps its old name in git."""
    found = set()
    for name in _names(path, "ls-files", "-z") + _names(path, "ls-tree", "-r", "--name-only", "-z", "HEAD"):
        folder = os.path.dirname(name.casefold())
        while folder and folder not in found:
            found.add(folder)
            folder = os.path.dirname(folder)
    return found


def scan_ignored(path):
    """(captures, blockers) among ignored content that is not a rebuildable cache. A blocker is a file with no
    other copy, or a folder that could not be read."""
    out, unreadable, tracked = [], [], _tracked_dirs(path)
    for e in _status(path, "--ignored=matching", "--untracked-files=normal"):
        rel = e[PATH_AT:]
        if not e.startswith("!! ") or _rebuildable(rel, tracked):
            continue
        if not rel.endswith("/"):
            out.append(rel)
            continue
        for root, dirs, files in os.walk(os.path.join(path, rel),
                                         onerror=lambda err, rel=rel: unreadable.append("unreadable: " + rel)):
            here = os.path.relpath(root, path).replace("\\", "/")
            dirs[:] = [d for d in dirs if d != ".git" and not _rebuildable(f"{here}/{d}/", tracked)]
            out.extend(f"{here}/{f}" for f in files if not _rebuildable(f"{here}/{f}", tracked))
    return sorted(i for i in out if is_image(i)), sorted(i for i in out if not is_image(i)) + sorted(unreadable)


def foreign_folders(path):
    """Folders, caches included, that a removal must not touch: another repo, whose history no snapshot keeps, and
    a Windows junction, which git empties at its target."""
    found = []

    def failed(err):
        found.append(f"unreadable: {err.filename}")
    for root, dirs, files in os.walk(path, onerror=failed):
        here = os.path.relpath(root, path).replace("\\", "/")
        # Casefolded: Windows and macOS open .GIT/head as a repo.
        folders, names = {d.casefold() for d in dirs}, {f.casefold() for f in files}
        bare = "head" in names and "objects" in folders
        if here != "." and (bare or ".git" in folders or ".git" in names):
            found.append("nested repo: " + here)
        junctions = [d for d in dirs if _is_junction(os.path.join(root, d))]
        found.extend("junction: " + os.path.normpath(f"{here}/{d}").replace("\\", "/") for d in junctions)
        dirs[:] = [d for d in dirs if d != ".git" and d not in junctions]
    return found


def _is_junction(folder):
    try:
        return getattr(os.lstat(folder), "st_reparse_tag", 0) == JUNCTION_TAG
    except OSError:
        return False  # os.walk reports a folder it cannot open


def newest_mtime(path, rels):
    best = 0.0
    for rel in rels:
        try:
            best = max(best, os.stat(os.path.join(path, rel)).st_mtime)
        except OSError:
            continue  # deleted tracked file: no mtime to read
    return best


def last_activity(path, rels):
    """Newest of HEAD reflog, folder creation and every changed file. Never the index (status rewrites it)."""
    rc, ct, err = git(path, "log", "-1", "-g", "--format=%ct")
    if rc == TIMEOUT_RC:  # an empty reflog is a normal answer; a timeout is not, and would make the worktree look idle
        raise GitFailed(f"git log -g timed out: {err}")
    reflog = float(ct) if ct.isdigit() else 0.0
    try:
        created = os.stat(path).st_ctime  # creation on Windows; elsewhere the last change, which only delays
    except OSError:
        created = 0.0
    return max(reflog, created, newest_mtime(path, rels))


def mid_operation(path):
    gitdir = _must(path, "rev-parse", "--absolute-git-dir")
    return bool(gitdir) and any(os.path.exists(os.path.join(gitdir, m)) for m in MID_OP_MARKERS)


def secret_names(untracked):
    return [u for u in untracked
            if any(fnmatch.fnmatch(os.path.basename(u).lower(), p) for p in SECRET_PATTERNS)]


def contained_in_main(repo, sha):
    """Asked of the repo, not the worktree, so it still works when the worktree folder is gone."""
    rc, _, _ = git(repo, "merge-base", "--is-ancestor", sha, "origin/main")
    return rc == 0


def unique_branch(repo, name):
    candidate, n = name, 1
    while git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{candidate}")[0] == 0:
        n += 1
        candidate = f"{name}-{n}"
    return candidate


def make_branch(repo, name, sha):
    """Create a branch at sha under a free name; return the name, or None when it did not take."""
    name = unique_branch(repo, name)
    rc, _, _ = git(repo, "branch", name, sha)
    if rc:
        return None
    ok = git(repo, "rev-parse", f"refs/heads/{name}")[1] == sha
    return name if ok else None


def matches_worktree(path, env):
    """True when the temporary index holds every tracked and untracked non-ignored file as it is on disk."""
    changed = git(path, "diff-files", "--quiet", env=env)[0]
    return changed == 0 and not _names(path, "ls-files", "-o", "--exclude-standard", "-z", env=env)


def disk_tree(path):
    """(tree, "") holding tracked changes plus untracked non-ignored files, or (None, why not). The real index is
    not touched."""
    why = unsaved_index(path)
    if why:
        return None, why
    folder = os.path.basename(path.rstrip("/\\"))
    tmp = os.path.join(tempfile.gettempdir(), f"wtsweep-{os.getpid()}-{folder}.index")
    env = dict(os.environ, GIT_INDEX_FILE=tmp)
    try:
        _must(path, "read-tree", "HEAD", env=env)
        _must(path, "add", "-A", env=env)
        tree = _must(path, "write-tree", env=env)
        return (tree, "") if matches_worktree(path, env) else (None, "snapshot does not match the worktree")
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def snapshot(path, folder):
    """Commit what is on disk on top of HEAD, on no branch yet. Returns (sha, "") or (None, why not)."""
    tree, err = disk_tree(path)
    if not tree:
        return None, err
    rc, sha, err = git(path, "commit-tree", tree, "-p", "HEAD", "-m",
                       f"wip snapshot of {folder} before worktree cleanup")
    return (sha, "") if rc == 0 and sha else (None, err)


def changed_since(path, head, sha, dest):
    """The last look before a removal: why it would lose something, or "". sha is the wip snapshot of a dirty
    worktree, None for a clean one."""
    if _must(path, "rev-parse", "HEAD") != head:
        return "HEAD moved during the sweep"
    captures, blockers = scan_ignored(path)
    late = blockers + uncopied(path, captures, dest) + foreign_folders(path)
    if late:
        return "not saved: " + shown(late)
    if sha is None:
        return "dirty on re-check" if any(changed_files(path)) else unsaved_index(path)
    tree, err = disk_tree(path)
    return err or ("" if tree == _must(path, "rev-parse", sha + "^{tree}") else "changed during the sweep")


def is_image(rel):
    return rel.lower().endswith(IMAGE_EXTS)


def _digest(file):
    with open(file, "rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def _capture_path(src, dst):
    """Where src is or belongs in the store: dst, or <stem>.<8 hex of content hash><ext> when dst has other bytes."""
    digest = _digest(src)
    if not os.path.exists(dst) or _digest(dst) == digest:
        return dst
    stem, ext = os.path.splitext(dst)
    return f"{stem}.{digest[:HASH_LEN]}{ext}"


def uncopied(path, rels, dest):
    """The captures with no byte-identical copy in the store."""
    out = []
    for rel in rels:
        src = os.path.join(path, rel)
        dst = _capture_path(src, os.path.join(dest, rel))
        if not os.path.exists(dst) or _digest(dst) != _digest(src):
            out.append(rel)
    return out


def copy_captures(path, rels, dest):
    """Copy ignored screenshots and video into dest/<relpath>, never overwriting. Returns those not stored."""
    for rel in rels:
        src = os.path.join(path, rel)
        dst = _capture_path(src, os.path.join(dest, rel))
        if not os.path.exists(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
    return uncopied(path, rels, dest)


def remove_worktree(repo, path, force):
    """Remove through git only. Whatever git leaves is left alone. Returns (ok, error text)."""
    rc, _, err = git(repo, "worktree", "remove", *(["--force"] if force else []), path)
    if rc or os.path.isdir(path):
        return False, err[-ERR_TAIL:] or "folder left after git removed it"
    return True, ""


def stale_t3_refs(repo, base, cutoff):
    """Select direct merged checkpoints. A new loose ref can point at an old commit."""
    common = _must(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    rows = _must(repo, "for-each-ref", "--merged=" + base,
                 "--format=%(refname) %(symref) %(committerdate:unix) %(objectname)", "refs/t3/")
    for row in rows.splitlines():
        ref, symbolic, date, oid = row.split(" ", 3)  # magic-ok: 4 space-separated for-each-ref fields
        if symbolic or not date.isdigit() or int(date) >= cutoff:
            continue
        try:
            if os.stat(os.path.join(common, ref)).st_mtime >= cutoff:
                continue
        except FileNotFoundError:
            pass  # swallow-ok: packed refs have no individual mtime
        yield ref, oid


def prune_t3_refs(repo, max_age_s=T3_RETENTION_S, now=None, base="refs/remotes/origin/main"):
    """Delete old merged checkpoints atomically. Return (deleted, kept)."""
    cutoff = (time.time() if now is None else now) - max_age_s
    total = 0
    try:
        total = len(_must(repo, "for-each-ref", "--format=%(refname)", "refs/t3/").splitlines())
        to_del = [f"delete {ref} {oid}\n" for ref, oid in stale_t3_refs(repo, base, cutoff)]
    except (GitFailed, OSError):
        return 0, total
    if not to_del:
        return 0, total
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        r = subprocess.run(
            ["git", "-C", str(repo), "-c", "core.longpaths=true", "update-ref", "--no-deref", "--stdin"],
            input="".join(to_del).encode("utf-8"),
            capture_output=True,
            env=env,
            timeout=GIT_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return 0, total
    if r.returncode != 0:
        return 0, total
    return len(to_del), max(0, total - len(to_del))
