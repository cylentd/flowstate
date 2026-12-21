"""Atomic reads, writes and the shared write lock for the portable ledger."""
import contextlib
import json
import os
import secrets
import time

from .attempt_receipts import expire_open
from .constants import (
    BUSY_RETRY_SECONDS, LEDGER_LOCK_STALE, LEDGER_LOCK_WAIT, LEDGER_RETRIES,
    LEDGER_TOKEN_BYTES, LOCK_RETRY_SECONDS, REAP_TOKEN_BYTES,
)
from .conductor_registry import Fail


def ledger_path(directory):
    return directory / "ledger.json"


def retry_busy(action, what):
    """Retry a Windows sharing violation for roughly two seconds."""
    for attempt in range(LEDGER_RETRIES):
        try:
            return action()
        except PermissionError as err:
            if attempt == LEDGER_RETRIES - 1:
                raise Fail(f"cannot {what}, file is busy or locked: {err.filename or err}", 1)
            time.sleep(BUSY_RETRY_SECONDS)


def load(path):
    try:
        text = retry_busy(lambda: path.read_text(encoding="utf-8"), "read the ledger")
    except FileNotFoundError:
        return {"items": [], "conductors": {}}
    try:
        data = json.loads(text)
    except ValueError:
        raise Fail(f"ledger is not valid JSON: {path}", 1)
    if not isinstance(data, dict):
        raise Fail(f"ledger must be a JSON object: {path}", 1)
    data.setdefault("items", [])
    data.setdefault("conductors", {})
    return data


def save(data, path, *, expire_attempts=True):
    from . import ledger_compact

    if expire_attempts:
        expire_open(data.get('attempts') or {})
        ledger_compact.prune_dead_baselines(data)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        retry_busy(lambda: os.replace(tmp, path), "write the ledger")
    except (Fail, OSError) as err:
        tmp.unlink(missing_ok=True)
        if isinstance(err, Fail):
            raise
        raise Fail(f"cannot write the ledger: {err}", 1)
    ledger_compact.write_index(data, path)


def read_token(lock):
    try:
        return lock.read_text(encoding="utf-8")
    except OSError:
        return None


def reap_stale(lock, seen_token):
    """Remove the stale lock whose token the caller saw. True if this call removed it.

    Moving the file aside is atomic, so only one reaper gets the stale file. A reaper that
    raced a new owner can end up holding that owner's fresh lock; it then checks token and
    age and links the lock back. Linking cannot overwrite, so a lock someone created in
    that gap is never clobbered. The gap is microseconds, against a 30 s staleness bar.
    """
    aside = lock.with_name(f"{lock.name}.reap.{os.getpid()}.{secrets.token_hex(REAP_TOKEN_BYTES)}")
    try:
        os.rename(lock, aside)
    except OSError:
        return False  # already gone, or its owner holds it open (Windows)
    try:
        stale = read_token(aside) == seen_token and time.time() - aside.stat().st_mtime > LEDGER_LOCK_STALE
        if not stale:
            with contextlib.suppress(OSError):
                os.link(aside, lock)
        return stale
    except OSError:
        return False
    finally:
        aside.unlink(missing_ok=True)


@contextlib.contextmanager
def locked(directory, *, wait=LEDGER_LOCK_WAIT, filename="ledger.json.lock"):
    lock = directory / filename
    token = f"{os.getpid()}:{secrets.token_hex(LEDGER_TOKEN_BYTES)}"
    deadline = time.monotonic() + wait
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):  # Windows can refuse opens mid-delete.
            if time.monotonic() > deadline:
                subject = "ledger" if filename == "ledger.json.lock" else "config"
                raise Fail(f"{subject} is locked: {lock}", 1)
            with contextlib.suppress(OSError):
                if time.time() - lock.stat().st_mtime > LEDGER_LOCK_STALE and reap_stale(lock, read_token(lock)):
                    continue
            time.sleep(LOCK_RETRY_SECONDS)
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(token)
        break
    try:
        yield
    finally:
        if read_token(lock) == token:
            lock.unlink(missing_ok=True)
