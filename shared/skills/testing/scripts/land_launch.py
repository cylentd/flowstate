"""Wait for the bounded runner to publish this process before running its command."""
import os
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

import psutil

import land_recovery
import land_run
from constants_landing import INTERRUPTED_EXIT_CODE
from process_tree import POLL_SECONDS


def redirector_parent():
    if os.name == "nt" and sys.prefix != sys.base_prefix:
        return psutil.Process().parent()
    return None


def wait_for_registration(path, read_parent=redirector_parent):
    state = land_recovery.read_if_present(path)
    if not state:
        return False
    owner = state[land_run.OWNER]
    leaders = {os.getpid()}
    # Popen registers the venv redirector, which waits for this interpreter.
    # Only accept that parent when the journal owner launched it directly.
    with suppress(psutil.Error, OSError):
        parent = read_parent()
        if parent and parent.ppid() == owner["pid"] and Path(parent.exe()).samefile(sys.executable):
            leaders.add(parent.pid)
    registration = land_run.child_path(path)
    while land_recovery.instance_alive(owner) and path.exists():
        if land_recovery.read_if_present(registration).get("pid") in leaders:
            return True
        time.sleep(POLL_SECONDS)
    return False


def main(path, command):
    if not wait_for_registration(path):
        return INTERRUPTED_EXIT_CODE
    try:
        if os.name == "nt":
            # Keep the registered leader alive while the command runs in its job.
            return subprocess.call(command)
        os.execvp(command[0], command)
    except OSError as error:
        print(f"landing blocked: {error}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), sys.argv[2:]))
