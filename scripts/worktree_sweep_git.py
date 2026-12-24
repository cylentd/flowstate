"""Git and filesystem I/O for worktree_sweep.py. Every git call passes core.longpaths (one capture path
broke `git add` on 2026-11-20)."""
from datetime import timedelta
import filecmp
import fnmatch
import hashlib
import os
import shutil
import stat
import subprocess
import tempfile
import time

# Folder names (any path component) and file globs that a build recreates, so deleting them loses nothing.
CACHE_DIRS = ("node_modules", "dist", "dist-*", "build", ".vite", "__pycache__", ".pytest_cache",
              "coverage", "test-results", "playwright-report", ".cache", ".turbo", ".impeccable")
CACHE_FILES = ("*.log",)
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


def git(path, *args, env=None, timeout=GIT_TIMEOUT_S):
    """Run git. Never prompts for credentials. A timeout returns TIMEOUT_RC instead of raising."""
    env = dict(os.environ if env is None else env, GIT_TERMINAL_PROMPT="0")
    try:
        r = subprocess.run(["git", "-C", str(path), "-c", "core.longpaths=true", *args], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        return TIMEOUT_RC, "", f"timed out after {timeout}s"
    return r.returncode, r.stdout.strip(), r.stderr.strip()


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
    parts = rel.replace("\\", "/").strip("/").split("/")
    if parts == [".claude", "settings.local.json"]:
        return True
    if any(fnmatch.fnmatch(p, pat) for p in parts[:-1] for pat in CACHE_DIRS):
        return True
    last = parts[-1]
    return any(fnmatch.fnmatch(last, pat) for pat in CACHE_DIRS + CACHE_FILES)


class GitFailed(RuntimeError):
    """A git call whose answer a removal depends on failed or timed out: the worktree must be left alone."""


def _must(path, *args):
    """Run git and raise on any failure, so a timeout never reads as an empty (all clear) answer."""
    rc, out, err = git(path, *args)
    if rc != 0:
        raise GitFailed(f"git {' '.join(args[:2])} failed ({rc}): {err[-ERR_TAIL:]}")
    return out


def _status(path, *args):
    out = _must(path, "status", "--porcelain=v1", "-z", *args)
    return [e for e in out.split("\0") if e]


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


def _walk_ignored(path, rel, out, nested, unreadable):
    def failed(err):
        unreadable.append("unreadable: " + rel)
    for root, dirs, files in os.walk(os.path.join(path, rel), onerror=failed):
        here = os.path.relpath(root, path).replace("\\", "/")
        if ".git" in dirs or ".git" in files:  # a repo inside an ignored folder: git would not keep its history
            nested.append(here)
        dirs[:] = [d for d in dirs if d != ".git" and not is_cache(d)]
        out.extend(f"{here}/{f}" for f in files if not is_cache(f"{here}/{f}"))


def scan_ignored(path):
    """(files, nested repos, unreadable folders) among ignored content that is not a rebuildable cache.
    Collapsed ignored folders are walked."""
    out, nested, unreadable = [], [], []
    # "matching" lists a folder that matches an ignore rule whole; the default mode hides one that holds only a
    # nested repo, which is exactly the content this scan must see.
    for e in _status(path, "--ignored=matching", "--untracked-files=normal"):
        rel = e[PATH_AT:]
        if not e.startswith("!! ") or is_cache(rel.rstrip("/")):
            continue
        if rel.endswith("/"):
            _walk_ignored(path, rel, out, nested, unreadable)
        else:
            out.append(rel)
    return sorted(out), sorted(nested), sorted(unreadable)


def untracked_nested(path, untracked):
    """Untracked folders that hold their own .git: `git add -A` would store them as a gitlink."""
    return [u for u in untracked if u.endswith("/") and os.path.exists(os.path.join(path, u, ".git"))]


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
    _, untracked, _ = git(path, "ls-files", "-o", "--exclude-standard", env=env)
    return changed == 0 and not untracked


def snapshot(path, folder):
    """Commit tracked changes plus untracked non-ignored files on HEAD through a temporary index."""
    tmp = os.path.join(tempfile.gettempdir(), f"wtsweep-{os.getpid()}-{folder}.index")
    env = dict(os.environ, GIT_INDEX_FILE=tmp)
    try:
        head = git(path, "rev-parse", "HEAD")[1]
        git(path, "read-tree", "HEAD", env=env)
        rc, _, err = git(path, "add", "-A", env=env)
        if rc:
            return None, err
        tree = git(path, "write-tree", env=env)[1]
        if not matches_worktree(path, env):
            return None, "snapshot does not match the worktree"
        rc, sha, err = git(path, "commit-tree", tree, "-p", head, "-m",
                           f"wip snapshot of {folder} before worktree cleanup", env=env)
        return (sha, "") if rc == 0 and sha else (None, err)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def is_image(rel):
    return rel.lower().endswith(IMAGE_EXTS)


def copy_captures(path, rels, repo_name, store):
    """Copy ignored screenshots and video into store/<repo>/<relpath>. Never overwrites: identical bytes are
    skipped, different bytes go beside it as <stem>.<8 hex of content hash><ext>."""
    for rel in rels:
        src, dst = os.path.join(path, rel), os.path.join(store, repo_name, rel)
        try:
            if os.path.exists(dst) and filecmp.cmp(src, dst, shallow=False):
                continue
            if os.path.exists(dst):
                with open(src, "rb") as fh:
                    digest = hashlib.sha256(fh.read()).hexdigest()[:HASH_LEN]
                stem, ext = os.path.splitext(dst)
                dst = f"{stem}.{digest}{ext}"
                if os.path.exists(dst):  # same hash: the same content is already stored
                    continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        except OSError:
            return False
    return True


def _force_writable(func, p, _exc):
    os.chmod(p, stat.S_IWRITE)
    func(p)


def remove_worktree(repo, path, force):
    """Remove through git, then rmtree what a locked file left. Returns (ok, error text)."""
    args = ["worktree", "remove"] + (["--force"] if force else []) + [path]
    rc, _, err = git(repo, *args)
    if rc and os.path.isdir(path) and "is not a working tree" not in err:
        return False, err[-ERR_TAIL:]
    if os.path.isdir(path):
        shutil.rmtree(path, onerror=_force_writable)
    if os.path.isdir(path):
        return False, "folder left after git removed it"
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
