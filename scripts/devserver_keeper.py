"""The `devserver` job on macOS: keep the shared dev server (devserver.py) up on http://127.0.0.1:8000/.

devserver.ps1 is the Windows keeper; this one has the same four outcomes, mounts file and log lines:

    ok         port 8000 answers /__devserver with this copy's version: nothing to do
    restarted  it answers with an older version: stop it, start the new one
    started    nothing listens on 8000: start it
    refused    something else holds 8000: log who, exit 1, touch nothing

The server runs from a copy in ~/.agents/devserver, because run_job.py force-checks-out this tree
before every job. It gets its own session, so launchd does not kill it when this job exits.
"""
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request

import devserver

HERE = Path(__file__).resolve().parent
PORT = devserver.PORT
POLL_S = 0.5
START_POLLS = 20
# A restart may find the port still unbindable: macOS holds a closed connection's address for 30 s.
RESTART_POLLS = 90
TIMEOUT_S = 5


def log(home, message):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} job {message}"
    try:
        with open(home / ".agent-jobs/devserver.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass  # the server may be mid-trim
    print(line)


def listening():
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, PORT), timeout=TIMEOUT_S):
                return True
        except OSError:
            pass
    return False


def server_info():
    """What /__devserver answers, or None."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{PORT}/__devserver", timeout=TIMEOUT_S) as reply:
            info = json.load(reply)
    except Exception:  # a stranger can answer anything
        return None
    return info if isinstance(info, dict) else None


def holder():
    """Who listens on the port, for the refusal line."""
    try:
        out = subprocess.run(["lsof", "-nP", f"-iTCP:{PORT}", "-sTCP:LISTEN", "-Fpc"],
                             capture_output=True, text=True, timeout=TIMEOUT_S).stdout
    except (OSError, subprocess.TimeoutExpired):
        out = ""
    fields = {line[0]: line[1:] for line in out.splitlines() if line}
    return f"pid {fields['p']} ({fields.get('c', '?')})" if "p" in fields else "an unknown process"


def start(command, folder):
    return subprocess.Popen(command, cwd=folder, start_new_session=True, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop(pid):
    try:
        os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
    except ProcessLookupError:
        pass


class Machine:
    """Everything run() asks of the machine, so a test replaces it in one place."""
    listening = staticmethod(listening)
    server_info = staticmethod(server_info)
    holder = staticmethod(holder)
    start = staticmethod(start)
    stop = staticmethod(stop)
    sleep = staticmethod(time.sleep)


MACHINE = Machine


def prepare_mounts(home, mounts):
    # A fresh machine gets the seed mounts; after that the file belongs to the sessions that add to it.
    if not mounts.exists():
        seed = (HERE / "devserver.seed.json").read_text(encoding="utf-8")
        mounts.write_text(seed.replace("~/", home.as_posix() + "/"), encoding="utf-8")
        log(home, f"seeded {mounts}")
    mapping = json.loads(mounts.read_text(encoding="utf-8-sig"))
    if "flowstate" not in mapping or "looks" in mapping:
        mapping.setdefault("flowstate", (home / ".agent-config-code/scripts/flowstate_page").as_posix())
        mapping.pop("looks", None)
        mounts.write_text(json.dumps(mapping, indent=2) + "\n", encoding="utf-8")
        log(home, "updated the Flowstate mount")


def run(home):
    folder = home / ".agents/devserver"
    for needed in (folder, home / ".agent-jobs"):
        needed.mkdir(parents=True, exist_ok=True)
    prepare_mounts(home, folder / "mounts.json")

    want, polls, restarting = devserver.VERSION, START_POLLS, False
    if MACHINE.listening():
        info = MACHINE.server_info()
        if not info or info.get("devserver") != 1:
            log(home, f"refused: port {PORT} is held by {MACHINE.holder()}, not the devserver")
            return 1
        if info["version"] == want:
            log(home, f"ok pid={info['pid']} version={want}")
            return 0
        log(home, f"restarting pid={info['pid']}: it runs version {info['version']}, main has {want}")
        MACHINE.stop(info["pid"])
        polls, restarting = RESTART_POLLS, True
        for _ in range(START_POLLS):
            if not MACHINE.listening():
                break
            MACHINE.sleep(POLL_S)

    for name in devserver.CODE_FILES:
        shutil.copyfile(HERE / name, folder / name)
    command = [sys.executable, str(folder / "devserver.py"), "serve"]
    child = MACHINE.start(command, folder)
    for _ in range(polls):
        MACHINE.sleep(POLL_S)
        info = MACHINE.server_info()
        if info and info.get("devserver") == 1:
            log(home, f"started pid={info['pid']} version={info['version']} http://localhost:{PORT}/")
            return 0
        if restarting and child.poll() is not None:
            child = MACHINE.start(command, folder)
    log(home, f"start failed: pid {child.pid} launched but http://127.0.0.1:{PORT}/__devserver "
              "never answered (see server lines above)")
    return 1


if __name__ == "__main__":
    sys.exit(run(Path.home()))
