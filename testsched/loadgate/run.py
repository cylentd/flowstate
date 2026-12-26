"""lg.py run (SPEC 5): claim, set the class priority, start the child, sample its tree, release, log the cost.

The cost line goes to runs.jsonl (SPEC 8): class, budget in effect, wall, CPU s, peak RSS, peak VRAM delta,
tests, timeouts. `tests` and `timeouts` are null here; the test runner fills them when it logs its own runs."""
import contextlib
import functools
import json
import os
import select
import subprocess
import sys
import time

import psutil

from . import admit, capacity, classes, procs, state

if os.name == "nt":
    import _winapi

BUSY_EXIT = 75
_CREATE = {"normal": "NORMAL_PRIORITY_CLASS", "below_normal": "BELOW_NORMAL_PRIORITY_CLASS",
           "idle": "IDLE_PRIORITY_CLASS"}
GB = 1024 ** 3
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000  # GetProcessTimes access for sampled descendants.
PROCESS_SYNCHRONIZE = 0x00100000  # WaitForSingleObject access to detect a finished descendant.


def log_run(rec, max_bytes=state.ROTATE_BYTES):
    """Append one JSON line to runs.jsonl; past `max_bytes` the file moves to runs.jsonl.1 first."""
    log = state.home() / "runs.jsonl"
    with contextlib.suppress(OSError):
        if log.exists() and log.stat().st_size > max_bytes:
            os.replace(log, log.with_name(log.name + ".1"))
        with open(log, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")


class Meter:
    """Peak RSS and CPU seconds over a process tree, with final CPU where available."""

    def __init__(self, root):
        self.root, self.peak_rss, self._cpu = root, 0, {}
        self._proc = psutil.Process(root)
        self._handles = {}
        self._exited_cpu = 0.0
        self.final_tree_cpu_s = 0.0

    def sample(self):
        rss = 0
        for p in self._tree():
            if os.name == "nt" and p.pid != self.root and p.pid not in self._handles:
                with contextlib.suppress(OSError):
                    self._handles[p.pid] = _winapi.OpenProcess(
                        PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SYNCHRONIZE, False, p.pid)
            with contextlib.suppress(psutil.Error, OSError):
                rss += p.memory_info().rss
            with contextlib.suppress(psutil.Error, OSError):
                t = p.cpu_times()
                self._cpu[p.pid] = max(self._cpu.get(p.pid, 0.0), t.user + t.system)
        self.peak_rss = max(self.peak_rss, rss)
        self._collect_descendant_cpu(exited_only=True)

    def finish(self, root_cpu_s):
        """Fold in the final Windows readings, including descendants of a launcher."""
        if root_cpu_s is not None:
            self._cpu[self.root] = max(self._cpu.get(self.root, 0.0), root_cpu_s)
        self._collect_descendant_cpu(exited_only=False)

    def _collect_descendant_cpu(self, *, exited_only):
        for pid, handle in list(self._handles.items()):
            if exited_only and _winapi.WaitForSingleObject(handle, 0) != _winapi.WAIT_OBJECT_0:
                continue
            self._exited_cpu += max(self._cpu.pop(pid, 0.0), _windows_cpu_s(handle) or 0.0)
            _winapi.CloseHandle(self._handles.pop(pid))

    def close(self):
        for handle in self._handles.values():
            _winapi.CloseHandle(handle)
        self._handles.clear()

    def _tree(self):
        kids = []
        with contextlib.suppress(psutil.Error, OSError):
            kids = self._proc.children(recursive=True)
        return [self._proc, *kids]

    @property
    def cpu_s(self):
        return max(self.final_tree_cpu_s, self._exited_cpu + sum(self._cpu.values()))


def _windows_cpu_s(handle):
    """Read user and kernel CPU from a Windows process handle, including after exit."""
    import ctypes
    from ctypes import wintypes
    times = [wintypes.FILETIME() for _ in range(4)]
    try:
        ok = ctypes.windll.kernel32.GetProcessTimes(wintypes.HANDLE(int(handle)), *map(ctypes.byref, times))
    except (OSError, TypeError, ValueError):
        return None
    ticks = lambda f: (f.dwHighDateTime << 32 | f.dwLowDateTime) / 1e7    # noqa: E731  100 ns units
    return (ticks(times[2]) + ticks(times[3])) if ok else None


def _vram_used(readers):
    g = readers.gpu() if readers else None
    return None if not g else g.get("vram_used_gb")


def _start(argv, level):
    if os.name == "nt":
        flags = getattr(subprocess, _CREATE[level]) if level else 0
        return subprocess.Popen(argv, creationflags=flags)
    if not level:
        return subprocess.Popen(argv)
    # Set it in the child before exec: set afterwards, the child has already run, and started work, without it.
    return subprocess.Popen(argv, preexec_fn=functools.partial(_renice, procs._NICE[level]))


def _renice(nice):
    """In the forked POSIX child. A refusal goes to stderr and the command still runs."""
    try:
        os.setpriority(os.PRIO_PROCESS, 0, nice)
    except OSError as e:
        os.write(2, f"loadgate: cannot set priority (nice {nice}): {e.strerror or e}\n".encode())


def _reap_macos_child(p, meter):
    _, status, usage = os.wait4(p.pid, 0)
    p.returncode = os.waitstatus_to_exitcode(status)
    # wait4 includes descendants the child reaped. Do not add their sampled CPU again.
    meter.final_tree_cpu_s = usage.ru_utime + usage.ru_stime


def _watch(p, meter, readers, base_vram, sample_s, max_sample_s):
    """Keep sampling until exit, preserving the child's final CPU usage on macOS."""
    if sys.platform != "darwin":
        return _sample_until_exit(p, meter, readers, base_vram, sample_s, max_sample_s)

    with contextlib.closing(select.kqueue()) as events:
        event = select.kevent(p.pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD,
                              fflags=select.KQ_NOTE_EXIT)
        try:
            events.control([event], 0, 0)
        except ProcessLookupError:
            # The child exited before registration, but we have not reaped it yet.
            _reap_macos_child(p, meter)
            return 0.0
        return _sample_until_exit(p, meter, readers, base_vram, sample_s, max_sample_s, events)


def _sample_until_exit(p, meter, readers, base_vram, sample_s, max_sample_s, events=None):
    peak, step = 0.0, sample_s
    while True:
        meter.sample()
        if base_vram is not None:
            used = _vram_used(readers)
            peak = max(peak, (used - base_vram) if used is not None else 0.0)
        if events is None:
            try:
                p.wait(timeout=step)
            except subprocess.TimeoutExpired:
                step = min(step * 2, max_sample_s)
                continue
            else:
                meter.finish(_windows_cpu_s(p._handle) if os.name == "nt" else None)
                return peak
        elif events.control(None, 1, step):
            _reap_macos_child(p, meter)
            return peak
        step = min(step * 2, max_sample_s)


def run(cls, argv, readers=None, cap=None, cfg=None, today=None, sample_s=0.25, max_sample_s=5.0, wait=None,
        timeout=None, label="", **req):
    """Run `argv` under a claim of class `cls`. Returns the child's exit code, or 75 when the claim was
    refused or timed out (the child is not started). With LOADGATE off the child just runs."""
    cap = cap or capacity.read()
    claim = admit.claim(cls, wait=wait, timeout=timeout, label=label or " ".join(argv)[:80], cap=cap, cfg=cfg,
                        readers=readers, today=today, **req)
    if claim is None:
        return BUSY_EXIT
    level = classes.CLASSES[cls]["priority"] if state.enabled() else None
    t0, started = time.time(), time.monotonic()
    try:
        uses_gpu = claim.granted["vram_gb"] > 0 or claim.granted["gpu"] > 0    # a render claims the slot only
        base = _vram_used(readers) if (state.enabled() and uses_gpu) else None
        p = _start(argv, level)
        meter = Meter(p.pid)
        try:
            delta = _watch(p, meter, readers, base, sample_s, max_sample_s)
        finally:
            meter.close()
    finally:
        claim.release()
    if state.enabled():
        _log(cls, claim, label, argv, t0, started, meter, delta, p.returncode, cap, cfg, today)
    return p.returncode


def _log(cls, claim, label, argv, t0, started, meter, delta, code, cap, cfg, today, tests=None):
    """`tests` is null for a plain child; the test runner passes the count it saw."""
    cfg = cfg or classes.load_config()
    budget = classes.budget(cap, cfg, today)
    log_run({"ts": t0, "class": cls, "label": label, "argv": argv[:1], "budget_cpu": budget["cpu"],
             "granted": getattr(claim, "granted", None) or {}, "wall_s": round(time.monotonic() - started, 3),
             "cpu_s": round(meter.cpu_s, 3), "peak_rss_gb": round(meter.peak_rss / GB, 4),
             "peak_vram_delta_gb": round(delta, 3), "tests": tests, "timeouts": None, "exit": code})
