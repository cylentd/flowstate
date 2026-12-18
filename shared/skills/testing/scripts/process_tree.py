"""Own subprocess descendants independently of the leader's exit status."""
import os
import signal
import subprocess
import sys
import time

# Bound the wait for the OS to deliver forced termination.
REAP_SECONDS = 5
POLL_SECONDS = 0.05


class OwnedProcess:
    def __init__(self, process, job=None, *, console_group=False):
        self.process = process
        self.pid = process.pid
        self.job = job
        self.console_group = console_group
        self.stopped = False

    def wait(self, timeout=None):
        return self.process.wait(timeout=timeout)

    def poll(self):
        return self.process.poll()


def spawn_owned(argv, *, cwd=None, env=None, windows_new_process_group=True, **options):
    """Start an owned family while forwarding the caller's subprocess options."""
    if os.name == "nt":
        from process_tree_windows import spawn

        process, job = spawn(argv, cwd=cwd, env=env, reap_seconds=REAP_SECONDS,
                             new_process_group=windows_new_process_group, **options)
        return OwnedProcess(process, job, console_group=windows_new_process_group)
    return OwnedProcess(subprocess.Popen(argv, cwd=cwd, env=env, start_new_session=True, **options))


def _group_running(pgid):
    """Whether `ps` shows a member that is neither a zombie (Z) nor exiting (E)."""
    listed = subprocess.run(["/bin/ps", "-A", "-o", "pgid=,stat="], capture_output=True, text=True,
                            check=True, timeout=REAP_SECONDS)
    rows = (line.split() for line in listed.stdout.splitlines())
    return any(group == str(pgid) and not state.startswith("Z") and "E" not in state for group, state in rows)


def _signal_group(pid, signum):
    try:
        os.killpg(pid, signum)
    except ProcessLookupError:
        return False
    except PermissionError:
        # macOS answers EPERM, not "no such process", for a group whose members have all exited.
        # A running member that refuses the signal gets the same answer, so look before calling it gone.
        if sys.platform != "darwin" or _group_running(pid):
            raise
        return False
    return True


def _wait_while_active(child, active, seconds):
    deadline = time.monotonic() + seconds
    while active():
        child.poll()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(POLL_SECONDS, remaining))
    return True


def _stop_posix(child, grace_s):
    force = True
    try:
        if grace_s > 0:
            force = _signal_group(child.pid, signal.SIGTERM) and not _wait_while_active(
                child, lambda: _signal_group(child.pid, 0), grace_s)
    finally:
        if force:
            _signal_group(child.pid, signal.SIGKILL)


def _stop_windows(child, grace_s):
    from process_tree_windows import force_unassigned

    if child.job is None:
        force_unassigned(child.process, REAP_SECONDS)
        return
    try:
        if grace_s > 0 and child.console_group and child.job.active():
            try:
                os.kill(child.pid, signal.CTRL_BREAK_EVENT)
            except OSError:
                pass  # A console may be unavailable. The job still owns the tree.
            _wait_while_active(child, child.job.active, grace_s)
    finally:
        try:
            if child.job.active():
                child.job.terminate()
                if not _wait_while_active(child, child.job.active, REAP_SECONDS):
                    raise RuntimeError(f"process cleanup incomplete; inspect owned process tree PID={child.pid}")
        finally:
            child.job.close()


def stop_tree(child, grace_s=0):
    """Stop the owned family, then reap its leader. Safe to call again after cleanup."""
    if child.stopped:
        return
    child.stopped = True
    try:
        if os.name == "nt":
            _stop_windows(child, grace_s)
        else:
            _stop_posix(child, grace_s)
    finally:
        try:
            child.wait(timeout=REAP_SECONDS)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f"process cleanup incomplete; inspect owned process tree PID={child.pid}") from error


def release_tree(child):
    """Release a completed command's descendants, including detached hooks."""
    if child.job is not None:
        child.job.release()
    child.stopped = True
