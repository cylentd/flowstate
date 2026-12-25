"""Choose the one Python path the installer writes into hooks, the Git alias and scheduled jobs."""

from pathlib import Path
import sys


def stable_python():
    """The running Python, named `python3` when that is the same program in the same folder.

    A venv holds one Python as python, python3 and python3.13. The check compares the path on disk with the
    one it would write, so running it under another name reported a good install as out of date.
    """
    running = Path(sys.executable)
    python3 = running.with_name("python3")
    return python3 if python3.exists() and python3.samefile(running) else running
