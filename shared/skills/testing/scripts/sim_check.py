"""Run one simulator check at a time on this Mac, whichever project or session starts it.

Boots `--device`, runs the command and shuts that simulator down. Refused (exit 75) while any
simulator on the host is not shut down, or while another check holds the host lock. The device
list catches a simulator booted by anyone; the lock covers the gap between reading it and booting.
Use: python3 sim_check.py --device UDID -- COMMAND ARGS...
"""
import contextlib
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl

BUSY = 75  # EX_TEMPFAIL: another simulator is up, so try again later.
FAILED = 1
TIMED_OUT = 124  # The `timeout` command's exit status.
END_SIGNALS = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]
MIN_ARGS = 4  # --device UDID -- COMMAND
SIMCTL_TIMEOUT_SECONDS = 300  # A cold first boot of a new runtime can take minutes.
USAGE = "usage: sim_check.py --device UDID -- COMMAND ARGS..."


def xcrun_simctl(*args):
    """(exit code, stdout or stderr) of `xcrun simctl ARGS`."""
    try:
        done = subprocess.run(["xcrun", "simctl", *args], capture_output=True, text=True,
                              timeout=SIMCTL_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as err:
        return TIMED_OUT, str(err)
    except OSError as err:
        return FAILED, str(err)
    return done.returncode, done.stdout if done.returncode == 0 else done.stderr


@contextlib.contextmanager
def host_lock(path):
    """Yield True when this process holds the host's check lock. The OS frees it if the process dies."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as handle:  # Kept on disk: removing it would let two callers lock two files.
        handle.seek(0)
        try:
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError):
            yield False
            return
        yield True


@contextlib.contextmanager
def ending_on_signals():
    """Turn a kill or a closed terminal into SystemExit, so the simulator is still shut down."""
    def stop(number, frame):
        raise SystemExit(128 + number)  # magic-ok: the shell exit status for death by signal

    before = {number: signal.signal(number, stop) for number in END_SIGNALS}
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def say(text):
    print(f"sim_check: {text}", file=sys.stderr)


def up_devices(listing):
    """Names of the simulators that are booted, booting or shutting down."""
    runtimes = json.loads(listing)["devices"].values()
    return [f"{row['name']} ({row['udid']}) is already {row['state']}"
            for rows in runtimes for row in rows if row["state"] != "Shutdown"]


def checked(device, command, simctl, run):
    """Boot, run and shut down, with the host lock already held."""
    code, out = simctl("list", "devices", "--json")
    if code:
        say(f"cannot list simulators, so none is booted: {out.strip()}")
        return FAILED
    up = up_devices(out)
    if up:
        say(f"refused: {'; '.join(up)}. Wait and run the check again. Leave that simulator to whoever booted it.")
        return BUSY
    ours = True
    with ending_on_signals():
        try:
            code, out = simctl("boot", device)
            if code:
                # A refused boot started nothing here. One that timed out may still be booting.
                ours = code == TIMED_OUT
                say(f"cannot boot {device}: {out.strip()}")
                return FAILED
            code, out = simctl("bootstatus", device)
            if code:
                say(f"{device} did not finish booting: {out.strip()}")
                return FAILED
            return run(command)
        finally:
            for number in END_SIGNALS:
                signal.signal(number, signal.SIG_IGN)  # A second one would leave the simulator up.
            if ours:
                code, out = simctl("shutdown", device)
                if code:
                    say(f"cannot shut down {device}, which this check booted: {out.strip()}")


def main(argv=None, simctl=xcrun_simctl, run=subprocess.call, lock=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < MIN_ARGS or args[0] != "--device" or args[2] != "--":
        print(USAGE, file=sys.stderr)
        return 2
    with host_lock(Path(lock) if lock else Path.home() / ".flowstate" / "sim-check.lock") as held:
        if not held:
            say("refused: another simulator check is already running on this Mac. Wait and run it again.")
            return BUSY
        return checked(args[1], args[3:], simctl, run)  # magic-ok: the command follows MIN_ARGS - 1 fields


if __name__ == "__main__":
    sys.exit(main())
