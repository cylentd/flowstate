"""Plan and reverse installer writes, with an on-disk journal for upgrades."""

from __future__ import annotations  # The macOS system Python is 3.9.

import base64
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import stat
from subprocess import CalledProcessError, run
from tempfile import NamedTemporaryFile

from flowstate_platform.folder_links import _create_link, ensure, inspect

PRIVATE_FILE_MODE = 0o600  # New settings may contain user credentials.
WINDOWS_FILE_MODE = 0o666  # The writable mode reported by Windows stat.


def json_bytes(value):
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def write_file(path, data, mode=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        stream.write(data)
    try:
        if mode is not None:
            temp.chmod(mode)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def ordinary(path):
    """Reject redirections anywhere under a managed path."""
    if path.resolve() != path:
        raise ValueError(f"refusing redirected path: {path}")
    for part in (path, *path.parents):
        if inspect(part).kind in {"junction", "symlink"}:
            raise ValueError(f"refusing redirected path: {path}")


def read_file(path):
    ordinary(path)
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"expected a regular file: {path}")
    return path.read_bytes()


def own_file(path):
    """A file's bytes, or None when it is missing or behind a link, where an install never writes."""
    try:
        return read_file(path)
    except ValueError:
        return None


def file_state(path):
    data = read_file(path)
    if data is None:
        return None
    mode = stat.S_IMODE(path.stat().st_mode)
    if os.name == "nt":
        mode &= WINDOWS_FILE_MODE  # Executable bits are inferred from the extension.
    return file_value(data, mode)


def file_value(data, mode=None):
    if mode is None:
        mode = WINDOWS_FILE_MODE if os.name == "nt" else PRIVATE_FILE_MODE
    return [base64.b64encode(data).decode("ascii"), mode]


def link_state(path):
    ordinary(path.parent)
    state = inspect(path)
    if state.target is not None:
        return [state.kind, str(state.target)]
    if state.kind == "directory" and next(path.iterdir(), None) is None:
        return ["directory"]
    if state.kind == "missing":
        return None
    raise ValueError(f"{path} is occupied. Flowstate links that whole folder, so rename yours first. "
                     "See docs/setup-reference.md#if-you-already-have-your-own-files")


def set_link(path, current, wanted):
    if current is not None:
        if current[0] == "directory":
            path.rmdir()
        else:
            path.unlink()
    if wanted == ["directory"]:
        path.mkdir()
    elif wanted is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        _create_link(path, Path(wanted[1]), wanted[0])


def git(repo, *args, check=True):
    # The nested wake checkout can exceed MAX_PATH even when the source fits.
    options = ["-c", "core.longpaths=true"] if os.name == "nt" else []
    return run(["git", "-C", str(repo), *options, *args], check=check, capture_output=True,
               encoding="utf-8", errors="replace")


def wake_state(path):
    ordinary(path)
    if not path.exists():
        return None
    result = git(path, "rev-parse", "--show-toplevel", "HEAD")
    root, head = result.stdout.splitlines()
    if Path(root) != path or git(path, "symbolic-ref", "-q", "HEAD", check=False).returncode != 1:
        raise ValueError(f"expected a detached worktree: {path}")
    return [head]


def registry_state(name):
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
        try:
            value, kind = winreg.QueryValueEx(key, name)
        except FileNotFoundError:
            return None
    return [value, kind]


def set_registry(name, wanted):
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", access=winreg.KEY_SET_VALUE) as key:
        if wanted is None:
            winreg.DeleteValue(key, name)
        else:
            value, kind = wanted
            winreg.SetValueEx(key, name, 0, kind, value)
    # A new shell inherits the updated environment from Explorer.
    import ctypes

    HWND_BROADCAST = 0xFFFF
    WM_SETTINGCHANGE = 0x001A
    SMTO_ABORTIFHUNG = 0x0002
    ENVIRONMENT_NOTIFY_TIMEOUT_MS = 1000
    ctypes.windll.user32.SendMessageTimeoutW(
        HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment",
        SMTO_ABORTIFHUNG, ENVIRONMENT_NOTIFY_TIMEOUT_MS, None,
    )


@dataclass
class Change:
    kind: str
    name: str
    before: list | None
    after: list | None

    def current(self):
        if self.kind == "registry":
            return registry_state(self.name)
        path = Path(self.name)
        if self.kind == "wake":
            return wake_state(path)
        return file_state(path) if self.kind == "file" else link_state(path)

    def apply(self, rollback=False, interrupted=False):
        current = self.current()
        before, after = (self.after, self.before) if rollback else (self.before, self.after)
        if current == after:
            return
        # Recreating a junction can fail after unlinking. The journal can restore it.
        if current != before and not (interrupted and self.kind == "link" and current is None):
            raise ValueError(f"changed since planning: {self.name}")
        path = Path(self.name)
        if self.kind == "registry":
            set_registry(self.name, after)
        elif self.kind == "wake":
            repo = path.parent.parent
            if after is None:
                git(repo, "worktree", "remove", str(path))
            else:
                git(repo, "worktree", "add", "--detach", str(path), after[0])
        elif self.kind == "link":
            if rollback or after is None:
                set_link(path, current, after)
            else:
                owned = {Path(before[1])} if before and before[0] != "directory" else set()
                change = ensure(path, Path(after[1]), owned)
                if change.status == "conflict":
                    raise ValueError(change.detail)
        elif after is None:
            path.unlink()
        else:
            data, mode = after
            write_file(path, base64.b64decode(data), mode)


class Plan:
    def __init__(self):
        self.changes = []
        self.problems = 0

    def report(self, label, ok, detail):
        print(f"{'OK ' if ok else 'FIX'} {label} {detail}")
        self.problems += not ok

    def add(self, label, change):
        if change.before is None and change.after is None:
            return  # Nothing is there and nothing is wanted.
        self.report(label, change.before == change.after, change.name + (" (remove)" if change.after is None else ""))
        if change.before != change.after:
            self.changes.append(change)

    def file(self, label, path, data):
        """Plan the file's bytes, or its removal when `data` is None."""
        before = file_state(path)
        after = None if data is None else file_value(data, before[1] if before else None)
        self.add(label, Change("file", str(path), before, after))


@contextmanager
def installer_lock(state):
    """An OS-owned lock is released even when the installer process exits abruptly."""
    ordinary(state)
    state.mkdir(parents=True, exist_ok=True)
    path = state / "install.lock"
    ordinary(path)
    with path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def apply(plan, journal=None, metadata=None, verify=None):
    if journal is not None:
        if read_file(journal) is not None:
            raise ValueError(f"upgrade journal already exists: {journal}")
        write_file(journal, json_bytes({**metadata, "changes": [asdict(c) for c in plan.changes]}))
    attempted = []
    try:
        for change in plan.changes:
            attempted.append(change)
            change.apply()
        if verify is not None and not verify():
            raise ValueError("installed test strategy did not pass verification")
        if journal is not None:
            write_file(journal, json_bytes({**metadata, "complete": True,
                                            "changes": [asdict(c) for c in plan.changes]}))
    except (OSError, ValueError, CalledProcessError):
        for change in reversed(attempted):
            change.apply(rollback=True, interrupted=True)
        if journal is not None:
            journal.unlink()
        raise


def rollback(journal, *, home, isolated):
    record = json.loads(read_file(journal) or b"null")
    if not record or record["home"] != str(home) or record["isolated"] != isolated:
        raise ValueError(f"no matching upgrade journal: {journal}")
    changes = [Change(**value) for value in record["changes"]]
    interrupted = not record.get("complete")
    for change in changes:
        current = change.current()
        if current not in (change.before, change.after) and not (
            interrupted and change.kind == "link" and current is None
        ):
            raise ValueError(f"changed since upgrade: {change.name}")
    for change in reversed(changes):
        change.apply(rollback=True, interrupted=interrupted)
    journal.unlink()
