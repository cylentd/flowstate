"""Inspect and manage directory links without deleting the directories they point to."""

from __future__ import annotations  # The macOS system Python is 3.9.

import os
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

LinkKind = Literal["missing", "directory", "symlink", "junction", "other"]
ChangeStatus = Literal["created", "replaced", "unchanged", "conflict"]
WINDOWS_PATH_PREFIX = "\\\\?\\"
WINDOWS_UNC_PREFIX = WINDOWS_PATH_PREFIX + "UNC\\"


@dataclass(frozen=True)
class LinkState:
    kind: LinkKind
    target: Path | None = None
    dangling: bool = False

    def points_to(self, target: Path) -> bool:
        return self.target is not None and self.target == _target_path(target)


@dataclass(frozen=True)
class Change:
    status: ChangeStatus
    detail: str = ""


def _target_path(path: Path) -> Path:
    # readlink returns the Windows substitution path. Resolve the parent only so
    # ownership checks never follow a chain through the named target itself.
    if os.name == "nt":
        raw = str(path)
        if raw.startswith(WINDOWS_UNC_PREFIX):
            path = Path("\\\\" + raw.removeprefix(WINDOWS_UNC_PREFIX))
        elif raw.startswith(WINDOWS_PATH_PREFIX):
            ordinary = Path(raw.removeprefix(WINDOWS_PATH_PREFIX))
            if ordinary.is_absolute():
                path = ordinary
    if path.name == "..":
        return path.resolve()
    return path.parent.resolve() / path.name


def inspect(path: Path) -> LinkState:
    """Read the final entry first, including dangling links and their targets."""
    try:
        entry = path.lstat()
    except FileNotFoundError:
        return LinkState("missing")

    tag = getattr(entry, "st_reparse_tag", 0)
    if tag and tag == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", None):
        kind = "junction"
    elif stat.S_ISLNK(entry.st_mode):
        kind = "symlink"
    elif tag or not stat.S_ISDIR(entry.st_mode):
        return LinkState("other")
    else:
        return LinkState("directory")

    target = _target_path(path.parent / path.readlink())
    return LinkState(kind, target, dangling=not path.exists())


def _create_link(path: Path, target: Path, kind: LinkKind) -> None:
    if kind == "junction":
        # Delayed expansion supplies literal paths after cmd has parsed operators.
        # This works without Developer Mode and avoids interpreting % or & in a path.
        env = dict(os.environ, FLOWSTATE_JUNCTION_PATH=str(path), FLOWSTATE_JUNCTION_TARGET=str(target))
        subprocess.run('cmd.exe /d /v:on /c mklink /J "!FLOWSTATE_JUNCTION_PATH!" "!FLOWSTATE_JUNCTION_TARGET!"',
                       env=env, capture_output=True, check=True)
    else:
        path.symlink_to(target, target_is_directory=True)


def _replace(path: Path, target: Path, current: LinkState, kind: LinkKind) -> Change:
    if inspect(path) != current:
        return Change("conflict", f"{path} changed during inspection")
    previous = path.readlink() if current.kind == "symlink" else current.target
    if previous is not None:
        path.unlink()
    else:
        path.rmdir()  # Only an empty directory can be removed here.
    try:
        _create_link(path, target, kind)
    except (OSError, subprocess.CalledProcessError):
        if inspect(path).kind == "missing":
            if previous is None:
                path.mkdir()
            else:
                _create_link(path, previous, current.kind)
        raise
    return Change("replaced")


def ensure(path: Path, target: Path, owned: set[Path]) -> Change:
    """Ensure a directory link. Only the caller's known previous targets may be replaced."""
    path, target = _target_path(path), _target_path(target)
    current = inspect(path)
    if current.target is not None:
        if current.target == target and path.is_dir():
            return Change("unchanged")
        if not any(current.points_to(previous) for previous in owned) or (
            not current.dangling and not path.is_dir()
        ):
            return Change("conflict", f"{path} points to {current.target}")
    elif current.kind == "other" or (current.kind == "directory" and next(path.iterdir(), None) is not None):
        return Change("conflict", f"{path} is occupied")

    if not target.is_dir() or target.is_relative_to(path):
        return Change("conflict", f"{target} must be a directory outside {path}")
    kind = "junction" if os.name == "nt" else "symlink"
    if current.kind == "missing":
        path.parent.mkdir(parents=True, exist_ok=True)
        _create_link(path, target, kind)
        return Change("created")
    return _replace(path, target, current, kind)
