"""State under ~/.loadgate (SPEC 8): home, lock, atomic files, repo id, events. Stdlib only."""
import contextlib
import hashlib
import json
import os
import pathlib
import re
import subprocess
import tempfile
import time

LOCK_WAIT_S = 10
LOCK_STALE_S = 10
ROTATE_BYTES = 10 * 1024 * 1024
OFF_VALUES = ("off", "0", "false", "no")    # the one definition of the off switch; clients import enabled()
OFF_NAMES = ("LOADGATE", "TESTSCHED", "TW_SLOTS")


def home_path():
    return pathlib.Path(os.environ.get("LOADGATE_HOME") or pathlib.Path.home() / ".loadgate")


def home():
    """The state dir: $LOADGATE_HOME, else ~/.loadgate. Created."""
    d = home_path()
    d.mkdir(parents=True, exist_ok=True)
    return d


def enabled(environ=None):
    """False when LOADGATE (or its aliases TESTSCHED, TW_SLOTS) is off, off/0/false/no in any case: every
    client then behaves as before. The single definition of the switch: clients call this, never re-parse."""
    environ = os.environ if environ is None else environ
    return not any(environ.get(k, "").strip().lower() in OFF_VALUES for k in OFF_NAMES)


@contextlib.contextmanager
def lock(state_dir=None, wait=LOCK_WAIT_S, stale=LOCK_STALE_S, sleep=time.sleep):
    """Hold <state_dir>/.lock (created O_EXCL) for the block. TimeoutError after `wait` s; a lock older
    than `stale` s belongs to a dead holder and is taken over."""
    path = pathlib.Path(state_dir if state_dir is not None else home()) / ".lock"
    deadline = time.monotonic() + wait
    while True:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except (FileExistsError, PermissionError):    # Windows: PermissionError while the file is deleted
            with contextlib.suppress(OSError):
                if time.time() - path.stat().st_mtime > stale:
                    path.unlink()
                    continue
            if time.monotonic() > deadline:
                raise TimeoutError(f"loadgate lock busy for {wait} s")
            sleep(0.02)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            path.unlink()


def atomic_write(path, data):
    """Write str, bytes or a JSON-able object via a temp file and os.replace. Creates parent dirs."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    elif not isinstance(data, bytes):
        data = json.dumps(data).encode("utf-8")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:    # Windows: the target is open in a reader for a moment
                if attempt == 4:
                    raise
                time.sleep(0.02)
    finally:
        with contextlib.suppress(OSError):
            os.remove(tmp)


def read_json(path):
    """The parsed file, or None when it is missing or unreadable (an unreadable record counts as absent)."""
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _git(repo, *args):
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, encoding="utf-8")
    return out.stdout.strip() if out.returncode == 0 else ""


def _normalise(url):
    """host/path form: no scheme, credentials, port, '.git' or trailing slash; lower case."""
    u = url.strip().replace("\\", "/")
    m = re.match(r"^[\w.-]+@([\w.-]+):(?!//)(.*)$", u)    # scp-like: git@host:path
    if m:
        u = f"{m.group(1)}/{m.group(2)}"
    else:
        u = re.sub(r"^[a-z][a-z0-9+.-]*://", "", u, flags=re.I)
        u = re.sub(r"^[^/@]*@", "", u)
        u = re.sub(r"^([^/:]+):\d+/", r"\1/", u)
    return re.sub(r"(\.git)?/*$", "", u).lower()


def repo_id(repo):
    """A folder-safe id for a repo: its normalised origin URL, so a main checkout, a linked worktree and
    a clone of one origin share state. No origin: the git common dir."""
    key = _normalise(_git(repo, "config", "--get", "remote.origin.url"))
    if not key:
        key = _normalise(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")) or str(repo)
    name = re.sub(r"[^A-Za-z0-9_.-]+", "-", key.rsplit("/", 1)[-1]).strip("-.") or "repo"
    return f"{name}-{hashlib.sha1(key.encode('utf-8')).hexdigest()[:8]}"


def event(kind, max_bytes=ROTATE_BYTES, **fields):
    """Append one line to events.jsonl; past `max_bytes` the file moves to events.jsonl.1 first."""
    log = home() / "events.jsonl"
    line = json.dumps({"ts": time.time(), "kind": kind, **fields}) + "\n"
    with contextlib.suppress(OSError):
        if log.exists() and log.stat().st_size > max_bytes:
            os.replace(log, log.with_name(log.name + ".1"))
        with open(log, "a", encoding="utf-8") as f:
            f.write(line)
