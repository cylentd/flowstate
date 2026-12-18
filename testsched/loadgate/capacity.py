"""What this machine has (SPEC 3), cached in capacity.json: 10 min, and never across a reboot."""
import subprocess
import time

import psutil

from . import state

MAX_AGE_S = 600
GB = 1024 ** 3
SMI = ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,utilization.gpu",
       "--format=csv,noheader,nounits"]


def parse_gpu(text):
    """The first line of the nvidia-smi query -> {name, vram_gb, vram_used_gb, util}, or None."""
    lines = text.strip().splitlines()
    if not lines:
        return None
    parts = [p.strip() for p in lines[0].split(",")]
    try:
        name, total, used, util = parts[0], float(parts[1]), float(parts[2]), int(float(parts[3]))
    except (ValueError, IndexError):
        return None
    return {"name": name, "vram_gb": total / 1024, "vram_used_gb": used / 1024, "util": util}


def _run_smi(argv):
    return subprocess.run(argv, capture_output=True, encoding="utf-8", timeout=10, check=True).stdout


def _gpu(smi):
    try:
        return parse_gpu(smi(SMI))
    except (OSError, subprocess.SubprocessError):    # missing command, nonzero exit, hang: no GPU
        return None


def _probe(smi, now):
    vm, sw = psutil.virtual_memory(), psutil.swap_memory()
    return {"asof": now(),
            "cores": psutil.cpu_count(logical=False) or psutil.cpu_count(), "threads": psutil.cpu_count(),
            "ram_gb": vm.total / GB, "ram_free_gb": vm.available / GB,
            "commit_gb": (vm.total + sw.total) / GB, "commit_free_gb": (vm.available + sw.free) / GB,
            "gpu": _gpu(smi)}


def read(force=False, smi=None, now=time.time, boot=psutil.boot_time, *, persist=True):
    """The machine's capacity. Served from capacity.json unless forced, missing, older than 10 min,
    unreadable, or written before the last boot."""
    path = state.home_path() / "capacity.json"
    cached = state.read_json(path)
    if not force and isinstance(cached, dict) and isinstance(cached.get("asof"), (int, float)):
        if 0 <= now() - cached["asof"] < MAX_AGE_S and cached["asof"] >= boot():
            return cached
    fresh = _probe(smi or _run_smi, now)
    if persist:
        state.atomic_write(path, fresh)
    return fresh
