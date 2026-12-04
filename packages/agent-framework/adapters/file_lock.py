"""The OS file lock the lifecycle store and the decision log share.

The lock is one byte at offset 0 of a lock file. The OS releases it when a process dies, so a crash
cannot leave it behind. The file's content is never used.
"""
import os
import time
from contextlib import contextmanager

from contracts.lifecycle import LifecycleError

if os.name == "nt":
    import msvcrt
else:
    import fcntl

LOCK_TIMEOUT_S = 10  # a held lock means a live writer; ten seconds covers any single write here
LOCK_POLL_S = 0.01  # short poll so a racing process takes the lock soon after it is released
LOCK_BYTES = 1  # one byte at offset 0 is the lock; the file's content is never used
BUSY = "store lock is busy"


def _try_lock(fd):
    os.lseek(fd, 0, os.SEEK_SET)
    if os.name == "nt":
        msvcrt.locking(fd, msvcrt.LK_NBLCK, LOCK_BYTES)
    else:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(fd):
    os.lseek(fd, 0, os.SEEK_SET)
    if os.name == "nt":
        msvcrt.locking(fd, msvcrt.LK_UNLCK, LOCK_BYTES)
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)


def _acquire(fd, timeout_s):
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            _try_lock(fd)
            return
        except OSError:
            if time.monotonic() >= deadline:
                raise LifecycleError(BUSY) from None
            time.sleep(LOCK_POLL_S)


@contextmanager
def file_lock(path, timeout_s):
    """Hold the lock on `path` for the body; wait up to `timeout_s`, then raise LifecycleError."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    try:
        _acquire(fd, timeout_s)
        try:
            yield
        finally:
            _unlock(fd)
    finally:
        os.close(fd)
