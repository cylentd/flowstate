"""Shared OS lock and durable receipt for serialized, monotonic post-land installation.

Every post-land entry point (`scripts/land_worktree.py`, `testsched.batch` via `postland.after`,
detached `after_land` wrappers, and direct/legacy `scripts/codex_rules.py` invocations) shares
one OS-owned file lock (`<git-common-dir>/postland-install.lock`) and one durable receipt
(`<git-common-dir>/postland-install.json`).

Receipt states:
  - `in_progress`: recorded before running the installer; if the process crashes or is killed,
    the kernel releases the OS lock and the receipt remains `in_progress` so the next run repairs.
  - `failed`: recorded if the installer exits non-zero or raises; supersedes any prior `ok` state
    so a partial write never lets an earlier success receipt suppress repair.
  - `ok`: recorded only after the installer succeeds completely; enforces monotonic ordering so
    an older ancestor revision cannot downgrade a newer successful installation.
"""
import argparse
import contextlib
import dataclasses
import datetime as dt
import errno
import hmac
import json
import os
import pathlib
import secrets
import sys
import tempfile
import time

from testsched.gitproc import git_raw, run

LOCK_NAME = "postland-install.lock"
LOCK_TOKEN_NAME = "postland-install.lock.token"
RECEIPT_NAME = "postland-install.json"
LOCK_HELD_ENV = "POSTLAND_INSTALL_LOCK"
LOCK_TOKEN_ENV = "POSTLAND_INSTALL_LOCK_TOKEN"
LOCK_ENV_VARS = (LOCK_HELD_ENV, LOCK_TOKEN_ENV)
LOCK_TOKEN_BYTES = 16  # 128-bit per-acquisition lock ownership token.
DEFAULT_LOCK_TIMEOUT_S = 60.0
LOCK_POLL_S = 0.02
WINDOWS_SHARING_RETRIES = 20
WINDOWS_SHARING_DELAY_S = 0.05
ERROR_ACCESS_DENIED = 5
ERROR_SHARING_VIOLATION = 32
RECEIPT_VERSION = 1
MAX_ERROR_CHARS = 500  # Truncate captured installer output in failure receipts.


@dataclasses.dataclass(frozen=True)
class LockLease:
    path: pathlib.Path
    token: str

    def child_env(self):
        return {LOCK_HELD_ENV: str(self.path), LOCK_TOKEN_ENV: self.token}


@dataclasses.dataclass(frozen=True)
class InstallResult:
    ran: bool
    reason: str
    exit_code: int
    sha: str
    output: str = ""


def _utc_now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _retry_windows_sharing(operation, *args):
    if os.name != "nt":
        return operation(*args)
    for retries_left in reversed(range(WINDOWS_SHARING_RETRIES + 1)):
        try:
            return operation(*args)
        except PermissionError as error:
            winerror = getattr(error, "winerror", None)
            sharing = (
                error.errno == errno.EACCES if winerror is None
                else winerror in (ERROR_ACCESS_DENIED, ERROR_SHARING_VIOLATION)
            )
            if not retries_left or not sharing:
                raise
            time.sleep(WINDOWS_SHARING_DELAY_S)


def git_common_dir(repo):
    """Return the resolved git common dir for `repo`, or None if `repo` is not a git checkout."""
    code, out = git_raw(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if code != 0 or not out.strip():
        return None
    return pathlib.Path(out.strip()).resolve()


def lock_path_for(repo):
    common = git_common_dir(repo)
    if common is None:
        return None
    return common / LOCK_NAME


def receipt_path_for(repo):
    common = git_common_dir(repo)
    if common is None:
        return None
    return common / RECEIPT_NAME


def _token_path_for(lock_path):
    return pathlib.Path(lock_path).with_name(LOCK_TOKEN_NAME)


def _atomic_write_bytes(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", suffix=".tmp", delete=False) as tmp:
        tmp.write(payload)
        tmp.flush()
        os.fsync(tmp.fileno())
        temp_path = pathlib.Path(tmp.name)
    try:
        _retry_windows_sharing(temp_path.replace, path)
    finally:
        temp_path.unlink(missing_ok=True)


def _write_token(token_path, token):
    _atomic_write_bytes(token_path, (token + "\n").encode("utf-8"))


def _read_token(token_path):
    try:
        return _retry_windows_sharing(token_path.read_bytes).decode("utf-8").strip()
    except (FileNotFoundError, UnicodeDecodeError, OSError):
        return None


def _clear_token(token_path):
    with contextlib.suppress(FileNotFoundError, OSError):
        _retry_windows_sharing(token_path.unlink)


def _is_os_lock_held(path):
    """True when an active holder currently owns the OS exclusive lock on `path`."""
    if not path.exists():
        return False
    try:
        with open(path, "r+b") as stream:
            stream.seek(0)
            try:
                _try_lock_fd(stream.fileno())
            except OSError:
                return True
            stream.seek(0)
            with contextlib.suppress(OSError):
                _unlock_fd(stream.fileno())
            return False
    except OSError:
        return False


def is_lock_held_by_parent(repo, env=None):
    """True when an enclosing process actively holds this repo's post-land OS lock."""
    path = lock_path_for(repo)
    if path is None:
        return False
    environ = os.environ if env is None else env
    held = environ.get(LOCK_HELD_ENV)
    token = environ.get(LOCK_TOKEN_ENV)
    if not held or not token:
        return False
    try:
        if pathlib.Path(held).resolve() != path:
            return False
    except OSError:
        return False
    active_token = _read_token(_token_path_for(path))
    if not active_token or not hmac.compare_digest(active_token, token):
        return False
    return _is_os_lock_held(path)


def _try_lock_fd(fd):
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock_fd(fd):
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)


@contextlib.contextmanager
def os_lock(path, timeout=DEFAULT_LOCK_TIMEOUT_S, poll=LOCK_POLL_S):
    """Acquire an OS-owned exclusive lock on `path`, blocking up to `timeout` seconds."""
    path = pathlib.Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = None if timeout is None else time.monotonic() + timeout
    with open(path, "a+b") as stream:
        while True:
            stream.seek(0)
            try:
                _try_lock_fd(stream.fileno())
                break
            except OSError:
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError(f"post-land installer lock busy for {timeout}s: {path}")
                time.sleep(poll)
        try:
            yield path
        finally:
            stream.seek(0)
            with contextlib.suppress(OSError):
                _unlock_fd(stream.fileno())


@contextlib.contextmanager
def postland_lock(repo, timeout=DEFAULT_LOCK_TIMEOUT_S):
    """Hold the shared post-land OS lock for `repo` (all worktrees share `<git-common-dir>`)."""
    path = lock_path_for(repo)
    if path is None:
        raise RuntimeError(f"post-land lock: {repo} is not a git repository")
    token_path = _token_path_for(path)
    token = secrets.token_hex(LOCK_TOKEN_BYTES)
    with os_lock(path, timeout=timeout) as locked:
        _write_token(token_path, token)
        try:
            yield LockLease(path=locked, token=token)
        finally:
            _clear_token(token_path)


def read_receipt(repo):
    """Read the durable post-land receipt for `repo`, or None if missing."""
    path = receipt_path_for(repo)
    if path is None:
        return None
    try:
        raw = _retry_windows_sharing(path.read_bytes)
    except FileNotFoundError:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {"version": RECEIPT_VERSION, "status": "failed", "sha": None, "last_ok_sha": None,
                "error": "corrupt receipt"}
    if not isinstance(data, dict) or not data.get("status"):
        return {"version": RECEIPT_VERSION, "status": "failed", "sha": None, "last_ok_sha": None,
                "error": "invalid receipt"}
    return data


def write_receipt(repo, data):
    """Atomically persist the durable post-land receipt for `repo`."""
    path = receipt_path_for(repo)
    if path is None:
        raise RuntimeError(f"post-land receipt: {repo} is not a git repository")
    payload = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")
    _atomic_write_bytes(path, payload)


def is_ancestor(repo, older, newer):
    """True when `older` is an ancestor of (or equal to) `newer` in `repo`."""
    if not older or not newer:
        return False
    if older == newer:
        return True
    code, _ = git_raw(repo, "merge-base", "--is-ancestor", older, newer)
    return code == 0


def should_install(repo, target_sha, receipt):
    """Decide `(should_run, reason)` from the durable receipt without relying on local main HEAD."""
    if receipt is None:
        return True, "no_receipt"
    status = receipt.get("status")
    recorded_sha = receipt.get("sha")
    if status == "ok" and recorded_sha:
        if target_sha == recorded_sha:
            return False, "already_installed"
        if is_ancestor(repo, target_sha, recorded_sha):
            return False, "older_than_installed"
        return True, "upgrade"
    last_ok = receipt.get("last_ok_sha")
    if last_ok and target_sha != last_ok and is_ancestor(repo, target_sha, last_ok):
        return False, "older_than_last_ok"
    return True, "recover"


def _previous_ok_sha(receipt):
    if not receipt:
        return None
    if receipt.get("status") == "ok" and receipt.get("sha"):
        return receipt["sha"]
    return receipt.get("last_ok_sha")


def _receipt_payload(status, sha, last_ok_sha, entry_point, *, exit_code=None, error=None):
    record = {
        "version": RECEIPT_VERSION,
        "status": status,
        "sha": sha,
        "last_ok_sha": last_ok_sha,
        "pid": os.getpid(),
        "entry_point": entry_point,
        "updated_at": _utc_now(),
    }
    if exit_code is not None:
        record["exit_code"] = exit_code
    if error is not None:
        record["error"] = error
    return record


def run_serialized_install(repo, target_sha, action, *, entry_point="postland", lock_timeout=DEFAULT_LOCK_TIMEOUT_S):
    """Run `action(lease) -> (exit_code, output)` under the shared OS lock and durable receipt."""
    with postland_lock(repo, timeout=lock_timeout) as lease:
        receipt = read_receipt(repo)
        should_run, reason = should_install(repo, target_sha, receipt)
        if not should_run:
            return InstallResult(ran=False, reason=reason, exit_code=0, sha=target_sha)
        prev_ok = _previous_ok_sha(receipt)
        write_receipt(repo, _receipt_payload("in_progress", target_sha, prev_ok, entry_point))
        try:
            code, output = action(lease)
        except BaseException as exc:
            write_receipt(repo, _receipt_payload("failed", target_sha, prev_ok, entry_point,
                                                 exit_code=1, error=f"{type(exc).__name__}: {exc}"))
            raise
        if code == 0:
            write_receipt(repo, _receipt_payload("ok", target_sha, target_sha, entry_point, exit_code=0, error=""))
        else:
            write_receipt(repo, _receipt_payload("failed", target_sha, prev_ok, entry_point,
                                                 exit_code=code, error=(output or "").strip()[-MAX_ERROR_CHARS:]))
        return InstallResult(ran=True, reason=reason, exit_code=code, sha=target_sha, output=output or "")


def _main(argv=None):
    """CLI wrapper used for detached `after_land` commands so they cannot bypass lock + receipt."""
    parser = argparse.ArgumentParser(description="Run a post-land command under the shared OS lock and receipt.")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--cwd", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--entry-point", default="detached")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command and args.command[0] == "--" else args.command
    if not command:
        parser.error("missing command after --")
    result = run_serialized_install(
        args.repo,
        args.sha,
        lambda lease: run(command, args.cwd, extra_env=lease.child_env()),
        entry_point=args.entry_point,
    )
    if result.output:
        sys.stdout.write(result.output)
        sys.stdout.flush()
    return result.exit_code


if __name__ == "__main__":
    sys.exit(_main())
