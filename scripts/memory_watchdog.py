"""Warn on Discord when Windows commit charge nears its limit, and stop the known memory hogs.

Usage: python scripts/memory_watchdog.py
Why: on 2026-11-26 the PC hit its commit limit (~54 GB = RAM + page file). Low-virtual-memory events
began 04:57, apps failed from 05:03 and services crashed at 06:20, ending the desktop session and
remote access for 3 days. See the memory-watchdog job in jobs.ps1.
`decide` and `matching_pids` are pure; `run` takes every effect as an argument. Log:
~/.agent-jobs/memory-watchdog.log (one line per run); cooldown state: memory-watchdog.json.
"""
import ctypes
import datetime
import json
import os
import subprocess
import sys
import time
import urllib.request

# 2026-11-26 crash: apps began failing near 100% commit; 85/90 leave ~5 GB of room on a 54 GB limit.
WARN_PCT = 85
ACT_PCT = 90
ALERT_COOLDOWN_MIN = 60  # one warning an hour; the crash gave ~80 min of warning, so 1-2 messages land
BYTES_PER_GB = 1024 ** 3  # binary gigabytes, as Task Manager reports commit
PCT_FULL = 100
SECONDS_PER_MIN = 60
PROCESS_QUERY_TIMEOUT_S = 60  # one CIM query lists every process; slow when memory is exhausted
KILL_TIMEOUT_S = 30  # taskkill on a heavy process can be slow
POST_TIMEOUT_S = 15  # a hung webhook must not hold the 5-minute job past its next run
LOG_NAME, STATE_NAME = "memory-watchdog.log", "memory-watchdog.json"
USER_AGENT = "Mozilla/5.0 (memory watchdog)"  # Discord refuses the default Python agent
COMFY_MARKER = "comfyui\\main.py"
BROWSER_DIR_MARKER = ".agent-browser"
HEADLESS_SHELL = "chrome-headless-shell.exe"
CHILD_STOP_NOTE = "matched pids only, no children"


class MemoryStatus(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def measure():
    """(used, limit) commit in bytes. The PageFile fields of GlobalMemoryStatusEx are commit numbers."""
    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("GlobalMemoryStatusEx failed")
    return status.ullTotalPageFile - status.ullAvailPageFile, status.ullTotalPageFile


def decide(pct, now, last_alert):
    """'ok', 'warn', 'quiet' (warn level, inside the cooldown) or 'act'. Act ignores the cooldown."""
    if pct >= ACT_PCT:
        return "act"
    if pct < WARN_PCT:
        return "ok"
    if last_alert is not None and now - last_alert < ALERT_COOLDOWN_MIN * SECONDS_PER_MIN:
        return "quiet"
    return "warn"


def matching_pids(procs):
    """Pids of ComfyUI, headless Chrome and agent-browser Chrome. Nothing else is ever a target."""
    pids = []
    for p in procs:
        name = (p.get("name") or "").lower()
        cmd = (p.get("cmd") or "").lower()
        path = (p.get("path") or "").lower().replace("/", "\\")
        comfy = name.startswith("python") and COMFY_MARKER in cmd.replace("/", "\\")
        headless = name == HEADLESS_SHELL
        agent_chrome = name == "chrome.exe" and BROWSER_DIR_MARKER in path
        if comfy or headless or agent_chrome:
            pids.append(p["pid"])
    return pids


def list_procs():
    script = ("Get-CimInstance Win32_Process | Select-Object @{n='pid';e={$_.ProcessId}},"
              "@{n='name';e={$_.Name}},@{n='cmd';e={$_.CommandLine}},@{n='path';e={$_.ExecutablePath}}"
              " | ConvertTo-Json -Compress")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=PROCESS_QUERY_TIMEOUT_S, check=True)
    data = json.loads(r.stdout or "[]")
    return data if isinstance(data, list) else [data]


def taskkill_args(pid):
    """No /T: a stale parent pid can make a tree walk reach unrelated processes. Matched children match alone."""
    return ["taskkill", "/F", "/PID", str(pid)]


def kill_tree(pid):
    subprocess.run(taskkill_args(pid), capture_output=True, timeout=KILL_TIMEOUT_S, check=False)


def post_discord(home):
    def post(message):
        path = os.path.join(home, ".config", "flowstate", "discord.json")
        with open(path, encoding="utf-8") as fh:
            url = json.load(fh)["webhook"]
        req = urllib.request.Request(url, data=json.dumps({"content": message}).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
        urllib.request.urlopen(req, timeout=POST_TIMEOUT_S).close()
    return post


def gb(n):
    return f"{n / BYTES_PER_GB:.1f}"


def pct_of(reading):
    used, limit = reading
    return used * PCT_FULL / limit


def run(measure, list_procs, kill, post, log, state, now):
    """One check. Mutates `state` (last_alert) and returns the action word."""
    before = measure()
    pct = pct_of(before)
    action = decide(pct, now, state.get("last_alert"))
    summary = f"{gb(before[0])}/{gb(before[1])} GB {pct:.1f}%"
    message = None
    if action == "warn":
        state["last_alert"] = now
        message = (f"**Memory warning**: commit {summary}. "
                   f"Stops ComfyUI and agent-browser Chrome at {ACT_PCT}%.")
    elif action == "act":
        pids = matching_pids(list_procs())
        for pid in pids:
            kill(pid)
        after = measure()
        last_act = state.get("last_act_alert")
        if pids or last_act is None or now - last_act >= ALERT_COOLDOWN_MIN * SECONDS_PER_MIN:
            state["last_act_alert"] = now
            message = (f"**Memory limit**: commit {gb(before[0])} GB -> {gb(after[0])} GB of "
                       f"{gb(before[1])} GB. Stopped {len(pids)} process(es) ({CHILD_STOP_NOTE}): "
                       f"{', '.join(map(str, pids)) or 'none matched'}.")
        action = f"act stopped={len(pids)} after={gb(after[0])}GB"
    failure = _safe_post(post, message) if message else ""
    log(f"{summary} {action}{failure}")
    return action


def _safe_post(post, message):
    """Empty on success, else text for the run's one log line."""
    try:
        post(message)
    except Exception as exc:  # a missing webhook file or a network error must not stop the watchdog
        return f" post failed: {type(exc).__name__}: {exc}"
    return ""


def load_state(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def main(home=None, measure=measure, list_procs=list_procs, kill=kill_tree):
    home = home or os.path.expanduser("~")
    jobs_dir = os.path.join(home, ".agent-jobs")
    os.makedirs(jobs_dir, exist_ok=True)
    log_path, state_path = os.path.join(jobs_dir, LOG_NAME), os.path.join(jobs_dir, STATE_NAME)

    def log(line):
        stamp = datetime.datetime.now().isoformat(timespec="seconds")
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(f"{stamp} {line}\n")

    state = load_state(state_path)
    try:
        run(measure, list_procs, kill, post_discord(home), log, state, time.time())
    except Exception as exc:
        log(f"error: {type(exc).__name__}: {exc}")
        return 1
    finally:
        with open(state_path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
    return 0


if __name__ == "__main__":
    sys.exit(main())
