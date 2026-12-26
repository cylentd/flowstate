"""POSIX launcher: set this process's priority, then become the command.  renice.py NICE CMD [ARG...]

Setting it after the spawn lets the command run, and start work, at the parent's priority. A launcher and not
preexec_fn, which can deadlock a parent that has threads."""
import contextlib
import os
import signal
import sys

# Python ignores these and an ignored signal stays ignored across exec, so put them back for the command.
_IGNORED_BY_PYTHON = ("SIGPIPE", "SIGXFSZ")


def become(command):
    for name in _IGNORED_BY_PYTHON:
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_DFL)
    os.execvp(command[0], command)


def main(argv, then=become):
    nice, command = int(argv[0]), argv[1:]
    try:
        os.setpriority(os.PRIO_PROCESS, 0, nice)
    except OSError as e:
        with contextlib.suppress(OSError):    # A broken stderr must not stop the command.
            os.write(2, f"loadgate: cannot set priority (nice {nice}): {e.strerror or e}\n".encode())
    then(command)


if __name__ == "__main__":
    main(sys.argv[1:])
