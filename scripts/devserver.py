"""The one local dev web server for every project and session: http://127.0.0.1:8000/.

Why: several sessions each started their own `python -m http.server` on a port of their choosing
(8000, 8010, 8773 on 2026-10-02), so nobody could tell which page lived where, and every copy held
memory until someone killed it. One server serves every project by mount instead:
http://127.0.0.1:8000/<mount>/... serves the directory that mount names.

Mounts live in ~/.agents/devserver/mounts.json ({"name": "absolute dir"}). The file is re-read
whenever its mtime changes, so `add` takes effect on the next request with no restart.

    python ~/.agents/devserver/devserver.py add <name> <dir>     add or repoint a mount
    python ~/.agents/devserver/devserver.py remove <name>
    python ~/.agents/devserver/devserver.py list
    pythonw ~/.agents/devserver/devserver.py serve               what devserver.ps1 starts

Stdlib only. Binds loopback only (127.0.0.1 and ::1), never the LAN. Started and kept alive by
scripts/devserver.ps1, the `devserver` job in jobs.ps1.
"""
import hashlib
import html
import json
import os
import posixpath
import re
import socket
import sys
import threading
import time
import urllib.parse
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import devserver_static
import looks_api
import looks_delivery

PORT = 8000
HOME = os.path.join(os.path.expanduser("~"), ".agents", "devserver")
MOUNTS = os.path.join(HOME, "mounts.json")
LOG = os.path.join(os.path.expanduser("~"), ".agent-jobs", "devserver.log")
LOG_CAP = 1_000_000          # bytes; past this the log keeps its newest quarter
HEARTBEAT_S = 3600           # install.ps1 -Check reads log age; the job's MaxLogAgeHours is 2
# Raised from 5 to 128 after proxy 502s on a 150-module page (2026-11-19), then to 512 for the 440-module burst in #1089.
LISTEN_QUEUE = 512
STARTED = time.strftime("%Y-%m-%d %H:%M:%S")
# devserver.ps1 compares this with the repo copy's hash and restarts the server when they differ,
# so a change landed on main reaches the running server within one job interval.
# The hash covers every file the server runs from, in this order; devserver.ps1 hashes the same list.
CODE_FILES = ("devserver.py", "looks_api.py", "looks_delivery.py", "looks_text.py", "looks_status.py", "looks_usage.py", "looks_dashboard.py", "looks_snapshot.py", "looks_public.py", "devserver_static.py")
VERSION_LEN = 12


def code_version():
    digest = hashlib.sha256()
    here = os.path.dirname(os.path.abspath(__file__))
    for name in CODE_FILES:
        with open(os.path.join(here, name), "rb") as f:
            digest.update(f.read())
    return digest.hexdigest()[:VERSION_LEN]


VERSION = code_version()

_log_lock = threading.Lock()


def log(msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} server pid={os.getpid()} {msg}\n"
    with _log_lock:
        try:
            os.makedirs(os.path.dirname(LOG), exist_ok=True)
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(line)
            if os.path.getsize(LOG) > LOG_CAP:
                with open(LOG, "rb") as f:
                    f.seek(-LOG_CAP // 4, os.SEEK_END)
                    tail = f.read()
                with open(LOG, "wb") as f:
                    f.write(tail[tail.find(b"\n") + 1:])
        except OSError:
            pass  # devserver.ps1 appends to the same file; a clash costs one line, not the server


# --- mounts ---------------------------------------------------------------------------------

_mounts = {"mtime": None, "map": {}}


def read_mounts():
    try:
        # utf-8-sig: a mounts.json written by PowerShell 5.1 starts with a BOM, which plain utf-8 rejects.
        with open(MOUNTS, encoding="utf-8-sig") as f:
            data = json.load(f)
        return {str(k): os.path.normpath(str(v)) for k, v in data.items()}
    except (OSError, ValueError):
        return {}


def mounts():
    try:
        mtime = os.path.getmtime(MOUNTS)
    except OSError:
        mtime = None
    if mtime != _mounts["mtime"]:
        _mounts["map"] = read_mounts()
        _mounts["mtime"] = mtime
    return _mounts["map"]


def write_mounts(m):
    os.makedirs(HOME, exist_ok=True)
    tmp = MOUNTS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({k: v.replace("\\", "/") for k, v in sorted(m.items())}, f, indent=2)
        f.write("\n")
    os.replace(tmp, MOUNTS)


def valid_name(name):
    return bool(name) and all(c.isalnum() or c in "-_." for c in name) and not name.startswith(".")


# --- HTTP -------------------------------------------------------------------------------------

# Byte ranges, so a browser can seek audio and video. Without them it gets the whole file on every
# seek and snaps the playhead back to 0 (the demo-app song slider, 2026-11-05). One range only:
# browsers seek with one, and a multipart reply is a lot of code for no caller.
_RANGE = re.compile(r"bytes=(\d*)-(\d*)", re.IGNORECASE)  # RFC 9110: the unit is case-insensitive
UNSATISFIABLE = "unsatisfiable"


def parse_range(header, size):
    """Inclusive (start, end) for one servable range, UNSATISFIABLE for a 416, or None to send the whole file."""
    match = _RANGE.fullmatch(header.strip())
    # An empty file has no byte to point at; the whole (empty) file is always a valid answer.
    if not match or match.groups() == ("", "") or size == 0:
        return None
    first, last = match.groups()
    if first == "":  # suffix: the last N bytes
        if int(last) == 0:
            return UNSATISFIABLE
        return max(0, size - int(last)), size - 1
    start = int(first)
    if start >= size:
        return UNSATISFIABLE
    end = size - 1 if last == "" else min(int(last), size - 1)
    return None if end < start else (start, end)


class _Slice:
    """A file read only from its current position for `remaining` bytes, for copyfile."""

    def __init__(self, f, remaining):
        self.f, self.remaining = f, remaining

    def read(self, n=-1):
        if self.remaining <= 0:
            return b""
        n = self.remaining if n is None or n < 0 else min(n, self.remaining)
        data = self.f.read(n)
        self.remaining -= len(data)
        return data

    def close(self):
        self.f.close()


INDEX_CSS = """
:root { --bg:#14161a; --fg:#e6e6e6; --dim:#8a9099; --link:#7cc4ff; --bad:#ff8a7a; --line:#2a2e35; }
body { background:var(--bg); color:var(--fg); font:16px/1.5 system-ui,sans-serif; margin:0; padding:24px 16px; }
main { max-width:900px; margin:0 auto; }
h1 { font-size:20px; margin:0 0 4px; }
p { color:var(--dim); margin:0 0 20px; }
table { border-collapse:collapse; width:100%; }
td, th { text-align:left; padding:8px 10px; border-bottom:1px solid var(--line); vertical-align:top; }
th { color:var(--dim); font-weight:500; font-size:14px; }
a { color:var(--link); text-decoration:none; } a:hover { text-decoration:underline; }
code { font:14px ui-monospace,Consolas,monospace; color:var(--dim); word-break:break-all; }
.bad { color:var(--bad); }
"""


class Handler(SimpleHTTPRequestHandler):
    server_version = "devserver"
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".html": "text/html; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".mjs": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".json": "application/json",
        ".wasm": "application/wasm",
        ".webp": "image/webp",
        ".svg": "image/svg+xml",
        ".md": "text/plain; charset=utf-8",
    }

    # Errors, ranges, redirects and the server's own pages; only devserver_static.send overrides it.
    cache_control = "no-store"

    def end_headers(self):
        self.send_header("X-Devserver", "1")
        self.send_header("Cache-Control", self.cache_control)
        self.__dict__.pop("cache_control", None)  # back to no-store for the next reply
        self.send_header("Accept-Ranges", "bytes")
        super().end_headers()

    def _send_whole(self, path):
        url_path = urllib.parse.urlsplit(self.path).path
        mount = urllib.parse.unquote(url_path).lstrip("/").partition("/")[0]
        if mount == "flowstate":  # Keep the dashboard on its original no-store path.
            return super().send_head()
        if os.path.isdir(path) and url_path.endswith("/"):
            indexes = (os.path.join(path, name) for name in devserver_static.INDEX_NAMES)
            path = next((index for index in indexes if os.path.isfile(index)), path)
        loaded = devserver_static.load(path) if os.path.isfile(path) else None
        if loaded is None:  # a redirect, a folder listing, a 404 or a file too large to hold
            return super().send_head()
        return devserver_static.send(self, path, *loaded)

    def send_head(self):
        spec = self.headers.get("Range")
        path = self.translate_path(self.path)
        if spec is None:
            return self._send_whole(path)
        if not spec or not os.path.isfile(path):
            return super().send_head()
        size = os.path.getsize(path)
        span = parse_range(spec, size)
        if span is None:
            return super().send_head()
        if span == UNSATISFIABLE:
            self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        start, end = span
        f = open(path, "rb")
        try:  # as the stdlib's send_head does: a client that drops mid-seek must not leak the handle
            f.seek(start)
            self.send_response(HTTPStatus.PARTIAL_CONTENT)
            self.send_header("Content-Type", self.guess_type(path))
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Last-Modified", self.date_time_string(os.fstat(f.fileno()).st_mtime))
            self.end_headers()
            return _Slice(f, end - start + 1)
        except BaseException:
            f.close()
            raise

    def _send(self, code, body, ctype):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _route(self):
        """Return the mount directory, or handle the request and return None."""
        url = urllib.parse.urlsplit(self.path)
        raw = url.path
        parts = urllib.parse.unquote(raw).split("/")
        # Refuse traversal before any path math: a '..' segment (also as %2e%2e), a backslash
        # (Windows treats it as a separator) or a drive colon never belongs in a request.
        if any(p == ".." or "\\" in p or ":" in p for p in parts):
            self.send_error(403, "path outside the mount")
            return None
        segs = [p for p in parts if p]
        if not segs:
            self._send(200, self.index_page(), "text/html; charset=utf-8")
            return None
        if segs[0] == "__devserver":
            info = {"devserver": 1, "pid": os.getpid(), "version": VERSION,
                    "started": STARTED, "mounts": mounts()}
            self._send(200, json.dumps(info, indent=2), "application/json")
            return None
        if segs[0] == "__looks":
            looks_api.handle(self, self.command)
            return None
        if segs[0] == "favicon.ico":
            self.send_error(404)
            return None
        if raw == "/looks" or raw.startswith("/looks/"):
            tail = raw.removeprefix("/looks") or "/"
            destination = urllib.parse.urlunsplit(("", "", f"/flowstate{tail}", url.query, ""))
            self.send_response(HTTPStatus.MOVED_PERMANENTLY)
            self.send_header("Location", destination)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        root = mounts().get(segs[0])
        if root is None:
            self.send_error(404, f"no mount named {segs[0]!r}; see http://localhost:{PORT}/")
            return None
        if not os.path.isdir(root):
            self.send_error(404, f"mount {segs[0]!r} points at a missing folder: {root}")
            return None
        return root

    def translate_path(self, path):
        # Only reached after _route accepted the request, so the first segment is a known mount.
        path = urllib.parse.unquote(urllib.parse.urlsplit(path).path)
        segs = [p for p in path.split("/") if p and p != "."]
        root = mounts()[segs[0]]
        full = os.path.normpath(os.path.join(root, *segs[1:]))
        if os.path.commonpath([os.path.abspath(full), os.path.abspath(root)]) != os.path.abspath(root):
            return os.path.join(root, "\0denied")  # unreachable after _route; belt and braces
        return full

    def do_GET(self):
        if self._route():
            super().do_GET()

    def do_POST(self):
        if self._route():
            self.send_error(HTTPStatus.METHOD_NOT_ALLOWED)

    def do_HEAD(self):
        if self._route():
            super().do_HEAD()

    def index_page(self):
        rows = []
        for name, d in sorted(mounts().items()):
            ok = os.path.isdir(d)
            link = f'<a href="/{urllib.parse.quote(name)}/">{html.escape(name)}/</a>'
            state = "" if ok else ' <span class="bad">missing</span>'
            rows.append(f"<tr><td>{link}</td><td><code>{html.escape(d)}</code>{state}</td></tr>")
        body = "\n".join(rows) or '<tr><td colspan="2">No mounts yet.</td></tr>'
        return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Dev server</title>
<style>{INDEX_CSS}</style></head><body><main>
<h1>localhost:{PORT}</h1>
<p>One server for every project. Add a mount: <code>python ~/.agents/devserver/devserver.py add &lt;name&gt; &lt;dir&gt;</code></p>
<table><tr><th>Mount</th><th>Folder</th></tr>
{body}
</table></main></body></html>"""

    # Quiet: only failures reach the log; the heartbeat proves the server is alive.
    def log_request(self, code="-", size="-"):
        if isinstance(code, int) and code >= 400 and code != 404:
            log(f"{code} {self.command} {self.path}")

    def log_message(self, fmt, *args):
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Windows SO_REUSEADDR lets a second process bind the same port and steal half the requests;
    # exclusive use makes a second copy fail loudly instead.
    allow_reuse_address = False
    request_queue_size = LISTEN_QUEUE

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def server_activate(self):
        if sys.platform != "win32":
            return super().server_activate()

        # Winsock capped positive backlogs at 200 in the #1089 Windows probe.
        # SOMAXCONN_HINT takes a negative backlog, which Python's socket.listen clamps to zero.
        import ctypes

        winsock = ctypes.WinDLL("Ws2_32", use_last_error=True)
        winsock.listen.argtypes = (ctypes.c_size_t, ctypes.c_int)
        if winsock.listen(self.socket.fileno(), -self.request_queue_size):
            raise ctypes.WinError(ctypes.get_last_error())


class Server6(Server):
    address_family = socket.AF_INET6


def serve():
    try:
        v4 = Server(("127.0.0.1", PORT), Handler)
    except OSError as e:
        log(f"cannot bind 127.0.0.1:{PORT}: {e}")
        sys.exit(1)
    # ::1 too, so http://127.0.0.1:8000 answers at once where localhost resolves to IPv6 first.
    try:
        v6 = Server6(("::1", PORT), Handler)
        threading.Thread(target=v6.serve_forever, daemon=True).start()
    except OSError:
        v6 = None

    def heartbeat():
        while True:
            log(f"heartbeat version={VERSION} mounts={len(mounts())}")
            time.sleep(HEARTBEAT_S)

    log(f"started version={VERSION} on 127.0.0.1:{PORT}" + (" and [::1]" if v6 else ""))
    threading.Thread(target=heartbeat, daemon=True).start()
    looks_delivery.start_retries()
    v4.serve_forever()


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "serve"
    if cmd == "serve":
        serve()
    elif cmd == "add" and len(argv) == 4:
        name, d = argv[2], os.path.abspath(os.path.expanduser(argv[3]))
        if not valid_name(name):
            sys.exit(f"bad mount name {name!r}: letters, digits, - _ . only")
        if not os.path.isdir(d):
            sys.exit(f"not a folder: {d}")
        m = read_mounts()
        m[name] = d
        write_mounts(m)
        print(f"http://localhost:{PORT}/{name}/  ->  {d}")
    elif cmd == "remove" and len(argv) == 3:
        m = read_mounts()
        if m.pop(argv[2], None) is None:
            sys.exit(f"no mount named {argv[2]!r}")
        write_mounts(m)
        print(f"removed {argv[2]}")
    elif cmd == "list":
        for name, d in sorted(read_mounts().items()):
            flag = "" if os.path.isdir(d) else "  (missing)"
            print(f"http://localhost:{PORT}/{name}/  ->  {d}{flag}")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
