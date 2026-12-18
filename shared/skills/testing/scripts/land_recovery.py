"""Reconcile bounded land journals left behind when the runner could not finish."""
import os
import sys
import time
from contextlib import suppress
from datetime import datetime, timezone

import psutil

import land_run

TERMINAL = "terminal"


def track_child(path, pid):
    if path is None:
        return
    land_run.write_state(land_run.child_path(path), {"pid": pid, "recorded_at": time.time()}, sync=True)


def finish(path, outcome):
    if path is None:
        return
    now = int(time.time())
    with land_run.warn_on_error():
        state = land_run.read_state(path)
        state[TERMINAL] = {"result": outcome, "time": now}
        land_run.write_state(path, state)
    land_run.finish(path, outcome, now=now)


def instance_alive(identity, *, group=False):
    pid = identity["pid"]
    with suppress(psutil.NoSuchProcess):
        process = psutil.Process(pid)
        if process.create_time() > identity["recorded_at"]:
            return False
        if process.status() != psutil.STATUS_ZOMBIE:
            return True
    # The process group can outlive its leader on POSIX.
    return group and group_alive(pid)


def group_alive(group_id):
    try:
        os.killpg(group_id, 0)
    except ProcessLookupError:
        return False
    for process in psutil.process_iter(["status"]):
        with suppress(ProcessLookupError):
            if process.info["status"] != psutil.STATUS_ZOMBIE and os.getpgid(process.pid) == group_id:
                return True
    return False


def read_if_present(path):
    try:
        return land_run.read_state(path)
    except FileNotFoundError:
        return {}


def recover(path, log):
    state = read_if_present(path)
    if state.get(land_run.RECOVERY_LOG) != str(log) or instance_alive(state[land_run.OWNER]):
        return
    # The owner may have completed and removed the journal while we checked its PID.
    if not (state := read_if_present(path)):
        return
    if terminal := state.get(TERMINAL):
        land_run.finish(path, terminal["result"], now=terminal["time"])
        return
    if (child := read_if_present(land_run.child_path(path))) and instance_alive(child, group=os.name != "nt"):
        return
    if land_run.has_row(path):
        land_run.sync_log()
    else:
        row = {key: state[key] for key in ("repo", "branch", land_run.STAGE)}
        row["reconciled_at"] = datetime.now(timezone.utc).isoformat()
        land_run.append(path, row, land_run.KILLED)
    land_run.cleanup(path)


def reconcile():
    log = land_run.log_path().resolve()
    if not log.parent.is_dir():
        return
    with land_run.log_lock(log, "recovery"):
        for path in log.parent.glob("land-*.run"):
            try:
                with land_run.warn_on_error():
                    recover(path, log)
            except psutil.AccessDenied as error:
                print(f"land timing: cannot verify {path.name}: {error}", file=sys.stderr)
