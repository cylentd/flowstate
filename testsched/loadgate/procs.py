"""Process facts through psutil (SPEC 8). Never os.kill(pid, 0): on Windows that terminates the process."""
import os

import psutil

_NT = {"normal": "NORMAL_PRIORITY_CLASS", "below_normal": "BELOW_NORMAL_PRIORITY_CLASS",
       "idle": "IDLE_PRIORITY_CLASS"}
_NICE = {"normal": 0, "below_normal": 10, "idle": 19}


def created(pid):
    """The process's create time (epoch seconds), or None when it is gone or not ours to ask."""
    try:
        return psutil.Process(int(pid)).create_time()
    except (psutil.Error, ValueError, OSError):
        return None


def alive(pid, created=None, tolerance=5):
    """Is `pid` running, and (when `created` is given) the same process, not a reused pid?"""
    try:
        p = psutil.Process(int(pid))
        if p.status() == psutil.STATUS_ZOMBIE:
            return False
        return created is None or abs(p.create_time() - created) < tolerance
    except (psutil.Error, ValueError, OSError):
        return False


def tree(pid):
    """[pid, *every descendant], or [] when pid is gone."""
    try:
        root = psutil.Process(int(pid))
        return [root.pid] + [c.pid for c in root.children(recursive=True)]
    except (psutil.Error, ValueError, OSError):
        return []


def set_priority(pid, level):
    """Set the OS priority of one process: 'normal', 'below_normal' or 'idle'. False when it cannot be set."""
    if level not in _NICE:
        raise ValueError(f"unknown priority level {level!r}")
    try:
        p = psutil.Process(int(pid))
        p.nice(getattr(psutil, _NT[level]) if os.name == "nt" else _NICE[level])
        return True
    except (psutil.Error, ValueError, OSError):
        return False
