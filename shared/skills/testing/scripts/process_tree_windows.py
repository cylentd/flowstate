"""Windows job ownership and race-free launch for the testing skill."""
import ctypes as c
from ctypes import wintypes as w
import subprocess

CREATE_SUSPENDED = 0x00000004  # CreateProcess: keep the primary thread suspended
JOB_LIMIT_INFO = 9  # JobObjectExtendedLimitInformation
JOB_ACCOUNTING_INFO = 1  # JobObjectBasicAccountingInformation
KILL_ON_JOB_CLOSE = 0x00002000
THREAD_SNAPSHOT = 0x00000004  # TH32CS_SNAPTHREAD
THREAD_RESUME_ACCESS = 0x0802  # THREAD_SUSPEND_RESUME | THREAD_QUERY_LIMITED_INFORMATION
INVALID_HANDLE = c.c_void_p(-1).value
RESUME_ERROR = w.DWORD(-1).value
ACCESS_DENIED = 5  # ERROR_ACCESS_DENIED
NO_MORE_FILES = 18  # ERROR_NO_MORE_FILES

kernel = c.WinDLL("kernel32", use_last_error=True)


def _bind(name, result, *args):
    function = getattr(kernel, name)
    function.restype = result
    function.argtypes = args
    return function


create_job = _bind("CreateJobObjectW", w.HANDLE, c.c_void_p, w.LPCWSTR)
set_job = _bind("SetInformationJobObject", w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD)
query_job = _bind("QueryInformationJobObject", w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.c_void_p)
assign_process = _bind("AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)
is_in_job = _bind("IsProcessInJob", w.BOOL, w.HANDLE, w.HANDLE, c.POINTER(w.BOOL))
terminate_job = _bind("TerminateJobObject", w.BOOL, w.HANDLE, w.UINT)
close_handle = _bind("CloseHandle", w.BOOL, w.HANDLE)
thread_snapshot = _bind("CreateToolhelp32Snapshot", w.HANDLE, w.DWORD, w.DWORD)
thread_first = _bind("Thread32First", w.BOOL, w.HANDLE, c.c_void_p)
thread_next = _bind("Thread32Next", w.BOOL, w.HANDLE, c.c_void_p)
open_thread = _bind("OpenThread", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
thread_owner = _bind("GetProcessIdOfThread", w.DWORD, w.HANDLE)
resume_thread = _bind("ResumeThread", w.DWORD, w.HANDLE)


class BasicLimits(c.Structure):
    _fields_ = [("PerProcessUserTimeLimit", c.c_int64), ("PerJobUserTimeLimit", c.c_int64),
                ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", c.c_size_t),
                ("MaximumWorkingSetSize", c.c_size_t), ("ActiveProcessLimit", w.DWORD),
                ("Affinity", c.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]


class IoCounters(c.Structure):
    _fields_ = [(name, c.c_uint64) for name in
                ("Reads", "Writes", "Others", "ReadBytes", "WriteBytes", "OtherBytes")]


class ExtendedLimits(c.Structure):
    _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", IoCounters),
                ("ProcessMemoryLimit", c.c_size_t), ("JobMemoryLimit", c.c_size_t),
                ("PeakProcessMemoryUsed", c.c_size_t), ("PeakJobMemoryUsed", c.c_size_t)]


class Accounting(c.Structure):
    _fields_ = [(name, c.c_int64) for name in
                ("TotalUserTime", "TotalKernelTime", "ThisPeriodTotalUserTime", "ThisPeriodTotalKernelTime")]
    _fields_ += [(name, w.DWORD) for name in ("TotalPageFaultCount", "TotalProcesses",
                                            "ActiveProcesses", "TotalTerminatedProcesses")]


class ThreadEntry(c.Structure):
    _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("th32ThreadID", w.DWORD),
                ("th32OwnerProcessID", w.DWORD), ("tpBasePri", w.LONG), ("tpDeltaPri", w.LONG),
                ("dwFlags", w.DWORD)]


def _checked(result):
    if not result:
        raise c.WinError(c.get_last_error())
    return result


class Job:
    def __init__(self):
        self.handle = _checked(create_job(None, None))
        try:
            self._set_limits(KILL_ON_JOB_CLOSE)
        except BaseException:
            self.close()
            raise

    def _set_limits(self, flags):
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = flags
        _checked(set_job(self.handle, JOB_LIMIT_INFO, c.byref(limits), c.sizeof(limits)))

    def release(self):
        self._set_limits(0)
        self.close()

    def active(self):
        info = Accounting()
        _checked(query_job(self.handle, JOB_ACCOUNTING_INFO, c.byref(info), c.sizeof(info), None))
        return info.ActiveProcesses != 0

    def terminate(self):
        _checked(terminate_job(self.handle, 1))

    def close(self):
        _checked(close_handle(self.handle))


def assign_job(job, process):
    # Popen retains the CreateProcess handle, so this never opens a reused PID.
    handle = int(process._handle)
    if assign_process(job.handle, handle):
        return True
    error = c.WinError(c.get_last_error())
    enclosing_job = w.BOOL()
    if error.winerror == ACCESS_DENIED and is_in_job(handle, None, c.byref(enclosing_job)) and enclosing_job.value:
        return False
    raise error


def _primary_thread_id(pid):
    snapshot = thread_snapshot(THREAD_SNAPSHOT, 0)
    if snapshot == INVALID_HANDLE:
        raise c.WinError(c.get_last_error())
    try:
        entry = ThreadEntry()
        entry.dwSize = c.sizeof(entry)
        found = thread_first(snapshot, c.byref(entry))
        while found:
            if entry.th32OwnerProcessID == pid:
                return entry.th32ThreadID
            entry.dwSize = c.sizeof(entry)
            found = thread_next(snapshot, c.byref(entry))
        error = c.get_last_error()
        if error != NO_MORE_FILES:
            raise c.WinError(error)
        raise OSError(f"no primary thread for suspended PID={pid}")
    finally:
        _checked(close_handle(snapshot))


def _resume(process):
    # Popen closes the original thread handle. The suspended process has only its primary thread.
    thread = _checked(open_thread(THREAD_RESUME_ACCESS, False, _primary_thread_id(process.pid)))
    try:
        if _checked(thread_owner(thread)) != process.pid:
            raise OSError(f"primary thread changed for suspended PID={process.pid}")
        previous_count = resume_thread(thread)
        if previous_count == RESUME_ERROR:
            raise c.WinError(c.get_last_error())
        if previous_count != 1:
            raise OSError(f"unexpected primary thread suspend count for PID={process.pid}: {previous_count}")
    finally:
        _checked(close_handle(thread))


def spawn(argv, *, reap_seconds, new_process_group, creationflags=0, **options):
    job = Job()
    try:
        flags = creationflags | CREATE_SUSPENDED
        if new_process_group:
            flags |= subprocess.CREATE_NEW_PROCESS_GROUP
        process = subprocess.Popen(argv, creationflags=flags, **options)
        try:
            if not assign_job(job, process):
                job.close()
                job = None
            _resume(process)
        except BaseException:
            try:
                process.kill()
                process.wait(timeout=reap_seconds)
            finally:
                for stream in (process.stdin, process.stdout, process.stderr):
                    if stream is not None:
                        stream.close()
            raise
    except BaseException:
        if job is not None:
            job.close()
        raise
    return process, job


def force_unassigned(process, timeout):
    """Fallback for a restrictive outer job, while the owned leader is still live."""
    if process.poll() is not None:
        return
    try:
        result = subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                                capture_output=True, check=False, timeout=timeout)
        if result.returncode and process.poll() is None:
            raise RuntimeError(f"taskkill could not stop owned process tree PID={process.pid}")
    finally:
        if process.poll() is None:
            process.kill()
