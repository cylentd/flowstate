"""A nonblocking checkpoint lock that the OS releases when the sender exits."""
import errno
import os
from contextlib import contextmanager
from hashlib import sha256

if os.name == "nt":
    import msvcrt
else:
    import fcntl


def try_lock(file):
    try:
        if os.name == "nt":
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as err:
        if err.errno not in (errno.EACCES, errno.EAGAIN):
            raise
        return False
    return True


@contextmanager
def claim(directory, item_id, checkpoint):
    claims = directory / "resume-claims"
    claims.mkdir(exist_ok=True)
    digest = sha256(checkpoint.encode("utf-8")).hexdigest()
    # Keep the file: removing it could let another caller lock a different inode.
    with (claims / f"{item_id}-{digest}.lock").open("ab") as file:
        file.seek(0)
        yield try_lock(file)
