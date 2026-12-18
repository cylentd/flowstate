"""The input recorder behind the cache key (SPEC 9 "Key", "Never cached").

A `sys.addaudithook` hook records what a run opens, lists and connects to; `os.environ` is swapped for a
mapping that records reads; `sys.monitoring` CALL events catch wall-clock reads during a test phase. File
and directory hashes are taken when first seen, so a file the run edits later still keys on what it read.

An audit hook cannot be removed, so a stopped recorder stays installed and does nothing. Any event this
Python lacks is listed in `missing_events`, and keys.cacheable() refuses such a manifest: missing fails closed.
"""
import datetime
import os
import site
import sys
import sysconfig
import threading
import types
from collections.abc import MutableMapping

from . import keys

# Every audit event the key depends on, with the first Python that raises it.
AUDIT_EVENTS = {
    "open": (3, 8), "import": (3, 8), "os.listdir": (3, 8), "os.scandir": (3, 8),
    "sqlite3.connect": (3, 10), "subprocess.Popen": (3, 8), "os.system": (3, 8), "os.exec": (3, 8),
    "os.posix_spawn": (3, 8), "os.spawn": (3, 8), "os.startfile": (3, 8), "socket.connect": (3, 8),
    "socket.getaddrinfo": (3, 8), "ctypes.dlopen": (3, 8), "sys.monitoring": (3, 12),
}
SUBPROCESS = {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.startfile",
              "_winapi.CreateProcess", "os.fork", "os.forkpty"}
SOCKET = {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr",
          "socket.sendto", "socket.sendmsg"}
OPAQUE = {"pyarrow", "polars", "duckdb", "h5py", "ctypes"}
CLOCK_FUNCS = ("time", "time_ns", "localtime", "gmtime", "ctime", "asctime", "strftime")
CLOCK_IDS = {id(getattr(__import__("time"), n)) for n in CLOCK_FUNCS}
DT_CLOCK = {"now", "utcnow", "today"}
TOOL_IDS = (3, 4, 2, 5)          # sys.monitoring slots tried in order; 0 and 1 are debuggers' and coverage's
HERE = os.path.normcase(os.path.dirname(os.path.abspath(__file__))) + os.sep
TOOL_PARTS = (os.sep + "_pytest" + os.sep, os.sep + "pluggy" + os.sep, os.sep + "xdist" + os.sep)
LOGGING = os.path.normcase(os.path.join("logging", "__init__.py"))


def missing_events(version=None, table=None):
    """Names of the events this Python is too old to raise, sorted."""
    version = tuple(version or sys.version_info[:2])
    return sorted(name for name, first in (table or AUDIT_EVENTS).items() if version < tuple(first))


def source_of(path):
    """A cached bytecode path stands for its source: `pkg/__pycache__/m.cpython-313[-pytest-x].pyc` -> `pkg/m.py`."""
    parent, name = os.path.split(path)
    if name.endswith(".pyc") and os.path.basename(parent) == "__pycache__":
        return os.path.join(os.path.dirname(parent), name.split(".", 1)[0] + ".py")
    return path


def is_output(mode, flags):
    """True for an open that cannot read what was there before: a truncating or exclusive create."""
    if mode is not None:
        return "w" in mode or "x" in mode
    flags = flags or 0
    return bool(flags & os.O_TRUNC) or bool(flags & os.O_EXCL and flags & os.O_CREAT)


def _opaque_loaded():
    return {name for name in OPAQUE if name in sys.modules}


def _prefixes(platform=None):
    """Interpreter and package folders, whose files are not a run's inputs."""
    paths = {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix}
    for get in (site.getsitepackages, lambda: [site.getusersitepackages()]):
        try:
            paths.update(get())
        except Exception:      # nomutate: an embedded Python may lack a site dir; nothing to exclude then
            pass
    for name in ("stdlib", "platstdlib", "purelib", "platlib"):
        paths.add(sysconfig.get_path(name) or sys.prefix)
    # macOS only: Homebrew reports its prefix through a symlink but loads some modules from the real folder.
    # Elsewhere a symlinked package folder keeps its real files as inputs.
    forms = [os.path.abspath]
    if (platform or sys.platform) == "darwin":
        forms.append(os.path.realpath)
    spellings = {form(p) for p in paths if p for form in forms}
    return tuple(sorted(os.path.normcase(p) + os.sep for p in spellings))


# ---- the recording environ ----

class RecordingEnviron(MutableMapping):
    """Wraps os.environ. A read records `name = value` (None when unset); a var this run set is not an input."""

    def __init__(self, inner, record, upper=False):
        self._inner = inner
        self._record = record
        self._upper = upper
        self._written = set()

    def _name(self, key):
        return key.upper() if self._upper and isinstance(key, str) else key

    def _seen(self, key, value):
        name = self._name(key)
        if name not in self._written:
            self._record(name, value)

    def __getitem__(self, key):
        try:
            value = self._inner[key]
        except KeyError:
            self._seen(key, None)
            raise
        self._seen(key, value)
        return value

    def __contains__(self, key):
        value = self._inner.get(key)
        self._seen(key, value)
        return value is not None

    def __setitem__(self, key, value):
        self._written.add(self._name(key))
        self._inner[key] = value

    def __delitem__(self, key):
        self._written.add(self._name(key))
        del self._inner[key]

    def __iter__(self):
        names = list(self._inner)
        for name in names:
            self._seen(name, self._inner.get(name))
        return iter(names)

    def __len__(self):
        return len(self._inner)

    def copy(self):
        return {k: self[k] for k in self}

    def __repr__(self):
        return f"RecordingEnviron({self._inner!r})"

    def __getattr__(self, name):        # encodekey, putenv helpers and the like
        if name.startswith("_") and name in ("_inner", "_record", "_upper", "_written"):
            raise AttributeError(name)
        return getattr(self._inner, name)


# ---- probes: harmless calls that must raise their event on this Python ----

def _probe_open():
    try:
        open(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".probe-absent")).close()
    except OSError:
        pass


def _probe_listdir():
    os.listdir(os.path.dirname(os.path.abspath(__file__)))


def _probe_scandir():
    with os.scandir(os.path.dirname(os.path.abspath(__file__))):
        pass


def _probe_import():
    sys.modules.pop("colorsys", None)
    __import__("colorsys")      # the C import path raises "import"; importlib.import_module does not


def _probe_sqlite():
    import sqlite3
    sqlite3.connect(":memory:").close()


PROBES = {"open": _probe_open, "os.listdir": _probe_listdir, "os.scandir": _probe_scandir,
          "import": _probe_import, "sqlite3.connect": _probe_sqlite}


# ---- the recorder ----

class Recorder:
    def __init__(self, root, probes=None):
        self.files, self.dirs, self.pydirs, self.env = {}, {}, {}, {}
        self.outputs, self.flags = set(), set()
        self.missing_events = []
        self.active = self.in_phase = False
        self._probes = {**PROBES, **(probes or {})}
        self._probing = None
        self._installed = False
        self._local = threading.local()
        self._prefixes = _prefixes()
        self._kind = {}
        self._tool = None
        self._real_environ = None
        self._opaque_at_install = set()
        self.root = root

    @property
    def root(self):
        return self._root

    @root.setter
    def root(self, value):
        self._root = os.path.normcase(os.path.abspath(str(value))) + os.sep
        self._kind = {}

    # -- lifecycle --

    def install(self):
        if not self._installed:
            sys.addaudithook(self._hook)
            self._installed = True
        self._probing = set()
        for probe in self._probes.values():
            try:
                probe()
            except Exception:      # nomutate: a failed probe shows up as a missing event below
                pass
        seen, self._probing = self._probing, None
        self._opaque_at_install = _opaque_loaded()
        self.missing_events = sorted({n for n in self._probes if n not in seen} | set(missing_events()))
        self._real_environ = os.environ
        os.environ = RecordingEnviron(self._real_environ, self._on_env, upper=os.name == "nt")
        self._start_monitoring()
        self.active = True

    def stop(self):
        self.phase(False)
        self.active = False
        if isinstance(os.environ, RecordingEnviron) and self._real_environ is not None:
            os.environ = self._real_environ
        if self._tool is not None:
            sys.monitoring.register_callback(self._tool, sys.monitoring.events.CALL, None)
            sys.monitoring.free_tool_id(self._tool)
            self._tool = None

    def phase(self, on):
        """A test phase (setup, call, teardown) is on: clock reads count, and every side effect is the test's."""
        self.in_phase = on and self.active
        if self._tool is not None:
            events = sys.monitoring.events.CALL if self.in_phase and "clock" not in self.flags else 0
            sys.monitoring.set_events(self._tool, events)

    def note(self, path):
        """Record a file found by an existence check, which raises no audit event: its hash, or `absent`."""
        self._local.busy = True
        try:
            self._on_open(path, "r", 0)
        finally:
            self._local.busy = False

    def snapshot(self):
        return {"files": dict(self.files), "dirs": dict(self.dirs), "pydirs": dict(self.pydirs),
                "env": dict(self.env), "outputs": sorted(self.outputs), "flags": sorted(self.flags),
                "missing_events": list(self.missing_events)}

    def scan_modules(self):
        """Flag `opaque` for what the import event misses: an opaque module loaded since install by any route
        (importlib.import_module raises no event), or one loaded earlier that a project module holds."""
        if _opaque_loaded() - self._opaque_at_install:
            self.flags.add("opaque")
        for mod in list(sys.modules.values()):
            if self._is_project(getattr(mod, "__file__", None) or "<none>"):
                for value in list(vars(mod).values()):
                    if isinstance(value, types.ModuleType) and value.__name__.split(".")[0] in OPAQUE:
                        self.flags.add("opaque")

    # -- classifying code files --

    def _file_kind(self, filename):
        kind = self._kind.get(filename)
        if kind is None:
            kind = self._classify(filename)
            self._kind[filename] = kind
        return kind

    def _classify(self, filename):
        """`import` (the import system), `tool` (pytest, this package, logging), `library` (stdlib and
        installed packages), `project` (under the root) or `other`."""
        if filename.startswith("<frozen importlib"):
            return "import"
        if filename.startswith("<frozen "):
            return "library"
        if filename.startswith("<"):
            return "other"
        path = os.path.normcase(os.path.abspath(filename))
        if path.startswith(HERE) or any(p in path for p in TOOL_PARTS) or path.endswith(LOGGING):
            return "tool"
        if path.startswith(self._prefixes):
            return "library"
        return "project" if path.startswith(self._root) else "other"

    def _caller_kind(self, frame):
        """The kind of the nearest caller that is not a library: shutil.rmtree called by pytest is pytest's."""
        if frame is not None and self._file_kind(frame.f_code.co_filename) == "import":
            return "import"
        while frame is not None:
            kind = self._file_kind(frame.f_code.co_filename)
            if kind != "library":
                return kind
            frame = frame.f_back
        return "other"

    def _is_project(self, filename):
        return self._file_kind(filename) == "project"

    def _from_project(self, frame):
        if self.in_phase:
            return True
        while frame is not None:
            if self._is_project(frame.f_code.co_filename):
                return True
            frame = frame.f_back
        return False

    # -- the audit hook --

    def _hook(self, event, args):
        if self._probing is not None:
            self._probing.add(event)
            return
        if not self.active or getattr(self._local, "busy", False):
            return
        self._local.busy = True
        try:
            self._dispatch(event, args, sys._getframe(1))
        except Exception:
            self.missing_events = sorted(set(self.missing_events) | {"recorder-error:" + event})
        finally:
            self._local.busy = False

    def _dispatch(self, event, args, caller):
        if event == "open":
            self._on_open(args[0], args[1], args[2])
        elif event in ("os.listdir", "os.scandir"):
            self._on_listdir(args[0], caller)
        elif event == "sqlite3.connect":
            self._on_sqlite(args[0])
        elif event == "import":
            if str(args[0]).split(".")[0] in OPAQUE and self._from_project(caller):
                self.flags.add("opaque")
        elif event == "ctypes.dlopen":
            if self._from_project(caller):
                self.flags.add("opaque")
        elif event in SUBPROCESS:
            if self._from_project(caller):
                self.flags.add("subprocess")
        elif event in SOCKET:
            if self._from_project(caller):
                self.flags.add("socket")

    def _path(self, raw):
        if raw is None or isinstance(raw, int):
            return None
        path = os.fsdecode(raw)
        if path.startswith("\\\\?\\") and not path.startswith("\\\\?\\UNC\\"):
            path = path[4:]         # Windows long-path form of the same file
        path = os.path.normcase(os.path.abspath(path))
        return None if path.startswith(self._prefixes) else path

    def _on_open(self, raw, mode, flags):
        path = self._path(raw)
        if path is None:
            return
        path = source_of(path)
        if path in self.files or path in self.outputs:
            return
        if is_output(mode, flags):
            self.outputs.add(path)
        else:
            self.files[path] = keys.blob_hash(path)

    def _on_listdir(self, raw, caller):
        path = self._path("." if raw is None else raw)
        if path is None or path in self.outputs:
            return
        kind = self._caller_kind(caller)
        if kind == "tool":
            return
        if kind == "import":
            self.pydirs.setdefault(path, keys.dir_hash(path, importable=True))
        else:
            self.dirs.setdefault(path, keys.dir_hash(path))

    def _on_sqlite(self, database):
        name = os.fsdecode(database) if isinstance(database, (str, bytes, os.PathLike)) else ""
        if name and name != ":memory:" and not name.startswith("file:"):
            self._on_open(name, "r", 0)
        elif name.startswith("file:") and "mode=memory" not in name:
            self._on_open(name[5:].split("?", 1)[0], "r", 0)

    # -- env and clock --

    def _on_env(self, name, value):
        if not self.active or getattr(self._local, "busy", False) or name in self.env:
            return
        if self._from_project(sys._getframe(2)):
            self.env[name] = value

    def _start_monitoring(self):
        mon = getattr(sys, "monitoring", None)
        if mon is None:
            return
        for tool in TOOL_IDS:
            if mon.get_tool(tool) is None:
                mon.use_tool_id(tool, "testsched")
                mon.register_callback(tool, mon.events.CALL, self._on_call)
                self._tool = tool
                return
        self.missing_events = sorted(set(self.missing_events) | {"sys.monitoring"})

    def _on_call(self, code, offset, func, arg0):
        if type(func) is not types.BuiltinFunctionType:
            return None
        if id(func) in CLOCK_IDS or (func.__name__ in DT_CLOCK and isinstance(func.__self__, type)
                                     and issubclass(func.__self__, datetime.date)):
            if self._file_kind(code.co_filename) != "tool":
                self.flags.add("clock")
                self.phase(self.in_phase)      # stops CALL events: the flag is set for good
        return None
