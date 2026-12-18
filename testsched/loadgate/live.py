"""Live load (SPEC 4.1): process trees, memory, GPU, ComfyUI's queue, agent-browser Chrome trees.

Every reader is injectable through a `Readers` object, so admission is testable without the real machine.
A row of the process table is {pid, ppid, name, cmdline, rss, private, cpu_s}; memory in bytes."""
import json
import pathlib
import re
import subprocess
import time
import urllib.request

import psutil

from . import capacity

GB = 1024 ** 3
COMFY_URL = "http://127.0.0.1:8188/queue"
GPU_BUSY_PCT = 50
GPU_SAMPLES = 3
SESSIONS_DIR = pathlib.Path.home() / ".agent-browser"
_PROFILE = re.compile(r'--user-data-dir=("[^"]+"|\S+)')
_AB_PROFILE = re.compile(r"agent-browser|\.agent-browser", re.I)


def _is_chrome(name):
    n = (name or "").lower()
    return n.startswith("chrome") or n.startswith("headless_shell") or n.startswith("chromium")


def _is_daemon(name):
    return (name or "").lower().startswith("agent-browser")


def _row(info):
    mi, ct = info.get("memory_info"), info.get("cpu_times")
    rss = mi.rss if mi else 0
    return {"pid": info["pid"], "ppid": info.get("ppid") or 0, "name": info.get("name") or "", "cmdline": "",
            "rss": rss, "private": getattr(mi, "private", rss) if mi else 0,
            "cpu_s": (ct.user + ct.system) if ct else 0.0}


def _ppid_map():
    """{pid: ppid} in one system call where psutil offers it (Windows: 6 ms against ~1.6 s per process)."""
    try:
        return psutil._psplatform.ppid_map()
    except (AttributeError, psutil.Error, OSError):
        return None


def process_table():
    """Every process this user can see. The command line is read for Chrome only (it is slow to read)."""
    rows, parents = [], _ppid_map()
    attrs = ["pid", "name", "memory_info", "cpu_times"] + (["ppid"] if parents is None else [])
    for p in psutil.process_iter(attrs):
        info = p.info if parents is None else {**p.info, "ppid": parents.get(p.info["pid"], 0)}
        r = _row(info)
        if _is_chrome(r["name"]):
            try:
                r["cmdline"] = " ".join(p.cmdline())
            except (psutil.Error, OSError):
                pass
        rows.append(r)
    return rows


def _index(rows):
    return {r["pid"]: r for r in rows}


def descendants(rows, root):
    """[root, *descendants] by ppid, sorted; [] when root is not in rows. Safe against ppid loops."""
    by_pid = _index(rows)
    if root not in by_pid:
        return []
    kids = {}
    for r in rows:
        kids.setdefault(r["ppid"], []).append(r["pid"])
    seen, todo = {root}, [root]
    while todo:
        for c in kids.get(todo.pop(), []):
            if c not in seen:
                seen.add(c)
                todo.append(c)
    return sorted(seen)


def tree_use(before, after, root, window):
    """Measured use of root's tree: cores over the window between the two tables, RSS and private GB now."""
    pids = descendants(after, root)
    b, a = _index(before), _index(after)
    cpu = sum(max(0.0, a[p]["cpu_s"] - b[p]["cpu_s"]) for p in pids if p in b)
    return {"pids": pids, "cores": cpu / window if window else 0.0,
            "rss_gb": sum(a[p]["rss"] for p in pids) / GB, "private_gb": sum(a[p]["private"] for p in pids) / GB}


def read_sessions(folder=None):
    """{daemon pid: session} from agent-browser's <session>.pid files."""
    out = {}
    try:
        files = list(pathlib.Path(folder if folder is not None else SESSIONS_DIR).glob("*.pid"))
    except OSError:
        return out
    for f in files:
        try:
            out[int(f.read_text(encoding="utf-8").strip())] = f.stem
        except (OSError, ValueError):
            continue
    return out


def _session_of(r, by_pid, sessions):
    """The agent-browser session a Chrome process belongs to, or None when it is someone else's Chrome."""
    seen, cur = set(), r
    while cur and cur["pid"] not in seen:
        seen.add(cur["pid"])
        parent = by_pid.get(cur["ppid"])
        if parent and _is_daemon(parent["name"]):
            return sessions.get(parent["pid"], f"agent-browser:{parent['pid']}")
        cur = parent
    m = _PROFILE.search(r.get("cmdline") or "")
    if m and _AB_PROFILE.search(m.group(1)):
        return re.split(r"[\\/]", m.group(1).strip('"').rstrip("\\/"))[-1]
    return None


def group_browsers(rows, sessions):
    """[{session, pids, ram_gb}] for Chrome trees that agent-browser started, sorted by session."""
    by_pid, groups = _index(rows), {}
    for r in rows:
        if _is_chrome(r["name"]):
            s = _session_of(r, by_pid, sessions)
            if s is not None:
                groups.setdefault(s, []).append(r)
    return [{"session": s, "pids": sorted(r["pid"] for r in rs), "ram_gb": sum(r["rss"] for r in rs) / GB}
            for s, rs in sorted(groups.items())]


def _fetch(url, timeout):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.read()


def comfy_busy(fetch=None, url=COMFY_URL):
    """True while ComfyUI's queue is running a prompt, False when idle, None when it cannot be reached."""
    try:
        body = json.loads((fetch or _fetch)(url, timeout=2))
        return bool(body.get("queue_running"))
    except (OSError, ValueError, AttributeError):
        return None


def gpu_busy(first, read_util, sleep, samples=GPU_SAMPLES, interval=1.0, threshold=GPU_BUSY_PCT):
    """Busy when `samples` readings `interval` s apart are all over `threshold` %. Stops at the first low one."""
    util = first
    for _ in range(samples - 1):
        if util is None or util <= threshold:
            return False
        sleep(interval)
        util = read_util()
    return util is not None and util > threshold


def memory():
    """{ram_free_gb, commit_free_gb}: available RAM, and commit headroom (RAM + page file free)."""
    vm, sw = psutil.virtual_memory(), psutil.swap_memory()
    return {"ram_free_gb": vm.available / GB, "commit_free_gb": (vm.available + sw.free) / GB}


def read_gpu():
    """nvidia-smi now -> {name, vram_gb, vram_used_gb, util}, or None when it cannot be read."""
    try:
        out = subprocess.run(capacity.SMI, capture_output=True, encoding="utf-8", timeout=10, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return capacity.parse_gpu(out)


class Readers:
    """The real machine. Tests pass an object with the same methods."""

    def procs(self):
        return process_table()

    def cpu_busy(self, window):
        """Busy physical cores over a `window` s sample."""
        cores = psutil.cpu_count(logical=False) or psutil.cpu_count()
        return psutil.cpu_percent(interval=window) / 100 * cores

    def memory(self):
        return memory()

    def gpu(self):
        return read_gpu()

    def comfy(self):
        return comfy_busy()

    def sessions(self):
        return read_sessions()

    def sleep(self, s):
        time.sleep(s)


def _gpu_part(claims, readers):
    g = readers.gpu()
    if not g:
        return {"vram_free_gb": None, "gpu_util": None, "gpu_busy": False}
    held = any((c.get("gpu") or 0) > 0 for c in claims)
    busy = not held and gpu_busy(g.get("util"), lambda: (readers.gpu() or {}).get("util"), readers.sleep)
    return {"vram_free_gb": g["vram_gb"] - g["vram_used_gb"], "gpu_util": g.get("util"), "gpu_busy": busy}


def snapshot(claims, readers=None, window=1.0):
    """Live load now. `claims` are ledger records ({id, pid, gpu}); each claimed tree is measured over the
    same `window` s as the CPU sample. A reader that fails leaves its field None: that resource is ledger-only."""
    readers = readers or Readers()
    before = readers.procs()
    busy = readers.cpu_busy(window)
    after = readers.procs()
    mem = readers.memory() or {}
    return {"cpu_busy": busy, "ram_free_gb": mem.get("ram_free_gb"), "commit_free_gb": mem.get("commit_free_gb"),
            **_gpu_part(claims, readers), "comfy_busy": readers.comfy(),
            "use": {c["id"]: tree_use(before, after, c["pid"], window) for c in claims},
            "browsers": group_browsers(after, readers.sessions())}
