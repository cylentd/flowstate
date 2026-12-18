"""Measure a command's process-tree CPU and elapsed wall time in seconds."""

from contextlib import ExitStack
import ctypes
import math
import os
import subprocess
import time
from ctypes import wintypes
from functools import partial


CREATE_SUSPENDED = 0x00000004  # Win32 CreateProcess creation flag
BASIC_ACCOUNTING = 1  # JobObjectBasicAccountingInformation
JOB_PROCESS_IDS = 3  # JobObjectBasicProcessIdList
ERROR_MORE_DATA = 234  # The list buffer is smaller than the current process count.
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000  # IsProcessInJob access.
PROCESS_SYNCHRONIZE = 0x00100000  # WaitForSingleObject access.
TICKS_PER_SECOND = 10_000_000  # Win32 job times are in 100 ns units
MILLISECONDS_PER_SECOND = 1000  # Win32 process wait timeouts are in milliseconds.
JOB_POLL_SECONDS = 0.01  # Check for workers still running after the root exits.
DEFAULT_DRAIN_TIMEOUT = 30  # Maximum grace period after the root process exits.
TERMINATION_TIMEOUT = 5  # Bound the wait for Windows to finish terminating the job.


class _BasicAccounting(ctypes.Structure):
    """Win32 JOBOBJECT_BASIC_ACCOUNTING_INFORMATION."""

    _fields_ = [
        ("TotalUserTime", ctypes.c_int64),
        ("TotalKernelTime", ctypes.c_int64),
        ("ThisPeriodTotalUserTime", ctypes.c_int64),
        ("ThisPeriodTotalKernelTime", ctypes.c_int64),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


def _win_function(kernel, name, result, *arguments):
    function = getattr(kernel, name)
    function.restype = result
    function.argtypes = arguments
    return function


def _read_accounting(query_job, job):
    accounting = _BasicAccounting()
    if not query_job(job, BASIC_ACCOUNTING, ctypes.byref(accounting),
                     ctypes.sizeof(accounting), None):
        raise ctypes.WinError(ctypes.get_last_error())
    return accounting


def _job_pids(query_job, job, capacity):
    while True:
        class ProcessList(ctypes.Structure):
            _fields_ = [("assigned", wintypes.DWORD), ("listed", wintypes.DWORD),
                        ("pids", ctypes.c_size_t * capacity)]

        processes = ProcessList()
        if query_job(job, JOB_PROCESS_IDS, ctypes.byref(processes), ctypes.sizeof(processes), None):
            return processes.pids[:processes.listed]
        error = ctypes.get_last_error()
        if error != ERROR_MORE_DATA:
            raise ctypes.WinError(error)
        capacity = max(capacity * 2, processes.assigned)


def _job_process_handle(winapi, is_in_job, job, pid, handles):
    try:
        process = winapi.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SYNCHRONIZE, False, pid)
    except OSError:
        return None  # The process may have exited while opening its handle.
    handles.callback(winapi.CloseHandle, process)
    belongs = wintypes.BOOL()
    if is_in_job(process, job, ctypes.byref(belongs)) and belongs.value:
        return process  # A PID may have been reused since collecting the list.
    return None


def _terminate_and_wait(query_job, terminate_job, is_in_job, job, active):
    import _winapi

    with ExitStack() as handles:
        processes = [_job_process_handle(_winapi, is_in_job, job, pid, handles)
                     for pid in _job_pids(query_job, job, active)]
        if not terminate_job(job, 1):
            raise ctypes.WinError(ctypes.get_last_error())
        deadline = time.monotonic() + TERMINATION_TIMEOUT
        # The job's active count can reach zero before a process handle signals exit.
        for process in filter(None, processes):
            remaining = max(0, math.ceil((deadline - time.monotonic()) * MILLISECONDS_PER_SECOND))
            if _winapi.WaitForSingleObject(process, remaining) != _winapi.WAIT_OBJECT_0:
                raise TimeoutError("Windows job process did not exit after termination")


def _drain_job(query_job, job, timeout):
    deadline = time.monotonic() + timeout
    while True:
        accounting = _read_accounting(query_job, job)
        remaining = deadline - time.monotonic()
        if not accounting.ActiveProcesses or remaining <= 0:
            return accounting
        time.sleep(min(JOB_POLL_SECONDS, remaining))


def _job_cpu(query_job, stop_job, job, drain_timeout):
    accounting = _drain_job(query_job, job, drain_timeout)
    leaked = accounting.ActiveProcesses
    if leaked:
        stop_job(job, leaked)
        accounting = _drain_job(query_job, job, TERMINATION_TIMEOUT)
        if accounting.ActiveProcesses:
            raise TimeoutError("Windows job still has active processes after termination")
    cpu = (accounting.TotalUserTime + accounting.TotalKernelTime) / TICKS_PER_SECOND
    return cpu, leaked


def _run_windows(argv, cwd, drain_timeout):
    import _winapi

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle, boolean, dword = wintypes.HANDLE, wintypes.BOOL, wintypes.DWORD
    create_job = _win_function(kernel, "CreateJobObjectW", handle, ctypes.c_void_p, wintypes.LPCWSTR)
    assign_job = _win_function(kernel, "AssignProcessToJobObject", boolean, handle, handle)
    query_job = _win_function(kernel, "QueryInformationJobObject", boolean, handle, ctypes.c_int,
                              ctypes.c_void_p, dword, ctypes.POINTER(dword))
    terminate_job = _win_function(kernel, "TerminateJobObject", boolean, handle, wintypes.UINT)
    is_in_job = _win_function(kernel, "IsProcessInJob", boolean, handle, handle, ctypes.POINTER(boolean))
    stop_job = partial(_terminate_and_wait, query_job, terminate_job, is_in_job)
    resume_thread = _win_function(kernel, "ResumeThread", dword, handle)
    job = create_job(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())

    try:
        process, thread, _, _ = _winapi.CreateProcess(
            None, subprocess.list2cmdline(argv), None, None, True,
            CREATE_SUSPENDED, None, cwd, subprocess.STARTUPINFO(),
        )
        assigned = False
        try:
            # The primary thread cannot spawn an unaccounted child before assignment.
            if not assign_job(job, process):
                raise ctypes.WinError(ctypes.get_last_error())
            assigned = True
            if resume_thread(thread) == dword(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            _winapi.WaitForSingleObject(process, _winapi.INFINITE)
            cpu, leaked = _job_cpu(query_job, stop_job, job, drain_timeout)
            return cpu, _winapi.GetExitCodeProcess(process), leaked
        except BaseException:
            if assigned:
                terminate_job(job, 1)
            else:
                _winapi.TerminateProcess(process, 1)
            _winapi.WaitForSingleObject(process, _winapi.INFINITE)
            raise
        finally:
            _winapi.CloseHandle(thread)
            _winapi.CloseHandle(process)
    finally:
        _winapi.CloseHandle(job)


def _run_posix(argv, cwd):
    import resource

    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    code = subprocess.run(argv, cwd=cwd).returncode
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime), code


def run(argv, cwd=None, *, drain_timeout=DEFAULT_DRAIN_TIMEOUT):
    """Return (CPU seconds, wall seconds, exit code, leaked processes) for a command.

    On Windows, terminate and count processes still in the job after the root
    exits and the drain timeout (in seconds) expires.
    Run serially. On POSIX, descendants must be waited for through their parents
    to contribute to RUSAGE_CHILDREN, and unrelated concurrent waits affect it.
    """
    argv = [os.fsdecode(arg) for arg in argv]
    cwd = os.fsdecode(cwd) if cwd is not None else None
    start = time.perf_counter()
    leaked = 0
    if os.name == "nt":
        cpu, code, leaked = _run_windows(argv, cwd, drain_timeout)
    else:
        cpu, code = _run_posix(argv, cwd)
    return cpu, time.perf_counter() - start, code, leaked
