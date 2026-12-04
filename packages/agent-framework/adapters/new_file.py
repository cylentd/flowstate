"""Temp files for an atomic replace, with the mode a plain new file would get.

`tempfile.mkstemp` creates 0600, so a file that did not exist before would land unreadable to
the group. These create 0666 less the umask, as an editor's save would, and a replaced file
keeps the mode it had."""
import os
import secrets
import shutil

TEMP_NAME_BYTES = 8  # 64 random bits: O_EXCL refuses the rare clash rather than reuse a file
NEW_FILE_MODE = 0o666  # what open() gives a new file before the umask, as an editor's save would
POSIX = "posix"


def new_temp(folder, prefix, suffix=""):
    """(fd, path) of a fresh temp file in `folder`, opened for binary writing."""
    temp = folder / f"{prefix}{secrets.token_hex(TEMP_NAME_BYTES)}{suffix}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    return os.open(temp, flags, NEW_FILE_MODE), str(temp)


def keep_mode(target, temp):
    """Give `temp` the mode of the file it will replace, when there is one."""
    if os.name == POSIX and target.is_file():
        shutil.copymode(target, temp)
