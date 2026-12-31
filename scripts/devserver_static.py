"""Whole-file replies for devserver.py: gzip, validators and browser freshness (FS-2650).

The ETag and the compression cache are keyed by a hash of the bytes, never by size or time, so a
rebuilt file is always seen, even one that keeps its path, size and modification time.

Stdlib only. The devserver keepers copy this file next to devserver.py.
"""
import gzip
import hashlib
import io
import os
import re
import threading
from collections import OrderedDict
from http import HTTPStatus

MIB = 1024 * 1024
# A larger file is streamed as before, uncached and uncompressed. Above the 45 MiB single-file page of FS-2650.
MAX_BUFFER_BYTES = 64 * MIB
CACHE_MAX_BYTES = 64 * MIB    # compressed bytes held; the largest buffered file still fits
CACHE_MAX_ENTRIES = 1024      # above the 440-module page of #1089
GZIP_LEVEL = 6                # the gzip command's default
ETAG_HEX = 32                 # 128 bits of the sha256
REVALIDATE = "private, no-cache"
IMMUTABLE = "private, max-age=31536000, immutable"  # one year
INDEX_NAMES = ("index.html", "index.htm")           # what http.server serves for a folder
HTML = (".html", ".htm")
# Everything else (images, media, archives, fonts, .gz, .bin) is compressed already or not worth it.
COMPRESSIBLE = frozenset((*HTML, ".js", ".mjs", ".css", ".json", ".svg", ".wasm"))
# A trailing ".<hex>" or "-<hex>" in a file name: only a candidate until the content proves it.
NAME_HASH = re.compile(r"[.-]([0-9a-f]{8,64})$")
NAME_HASH_ALGORITHMS = ("md5", "sha1", "sha256")


class GzipCache:
    """Least recently used gzip results by content hash; None records that gzip did not shrink it."""

    def __init__(self, max_bytes, max_entries):
        self.max_bytes, self.max_entries, self.bytes = max_bytes, max_entries, 0
        self.entries = OrderedDict()
        self._lock = threading.Lock()

    def get(self, digest, data):
        with self._lock:
            if digest in self.entries:
                self.entries.move_to_end(digest)
                return self.entries[digest]
        # Outside the lock, so one big page does not hold up every other request.
        packed = gzip.compress(data, GZIP_LEVEL, mtime=0)
        if len(packed) >= len(data):
            packed = None
        self._put(digest, packed)
        return packed

    def _put(self, digest, packed):
        with self._lock:
            if digest in self.entries:
                return
            self.entries[digest] = packed
            self.bytes += len(packed or b"")
            while self.bytes > self.max_bytes or len(self.entries) > self.max_entries:
                self.bytes -= len(self.entries.popitem(last=False)[1] or b"")


CACHE = GzipCache(CACHE_MAX_BYTES, CACHE_MAX_ENTRIES)


def _quality(params):
    for param in params:
        name, _, value = param.partition("=")
        if name.strip().lower() == "q":
            try:
                return float(value)
            except ValueError:
                return 0.0  # unreadable: send the plain file, which every client takes
    return 1.0


def accepts_gzip(header):
    weights = {}
    for item in header.split(","):
        coding, *params = item.split(";")
        weights[coding.strip().lower()] = _quality(params)
    for coding in ("gzip", "x-gzip", "*"):
        if coding in weights:
            return weights[coding] > 0
    return False


def matches(header, etag):
    """If-None-Match, compared weakly as RFC 9110 asks."""
    tags = [tag.strip().removeprefix("W/") for tag in header.split(",")]
    return "*" in tags or etag in tags


def cache_control(path, data):
    """Long freshness only for a name that holds a hash of these very bytes; HTML never."""
    stem, extension = os.path.splitext(os.path.basename(path))
    named = NAME_HASH.search(stem)
    if named and extension.lower() not in HTML:
        for algorithm in NAME_HASH_ALGORITHMS:
            if hashlib.new(algorithm, data, usedforsecurity=False).hexdigest().startswith(named[1]):
                return IMMUTABLE
    return REVALIDATE


def load(path):
    """(bytes, mtime) of a file small enough to hold, else None."""
    try:
        with open(path, "rb") as f:
            info = os.fstat(f.fileno())
            if info.st_size > MAX_BUFFER_BYTES:
                return None
            return f.read(), info.st_mtime
    except OSError:
        return None  # the stdlib path that follows answers 404


def send(handler, path, data, mtime):
    """Send the headers for one whole file; return its body, or None for a 304."""
    compressible = os.path.splitext(path)[1].lower() in COMPRESSIBLE
    digest = hashlib.sha256(data).hexdigest()
    packed = None
    if compressible and accepts_gzip(",".join(handler.headers.get_all("Accept-Encoding", []))):
        packed = CACHE.get(digest, data)
    body = data if packed is None else packed
    etag = f'"{digest[:ETAG_HEX]}{"" if packed is None else "-gzip"}"'
    unchanged = matches(",".join(handler.headers.get_all("If-None-Match", [])), etag)
    handler.send_response(HTTPStatus.NOT_MODIFIED if unchanged else HTTPStatus.OK)
    handler.send_header("ETag", etag)
    if compressible:
        handler.send_header("Vary", "Accept-Encoding")
    if not unchanged:
        handler.send_header("Content-Type", handler.guess_type(path))
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Last-Modified", handler.date_time_string(mtime))
        if packed is not None:
            handler.send_header("Content-Encoding", "gzip")
    handler.cache_control = cache_control(path, data)
    handler.end_headers()
    return None if unchanged else io.BytesIO(body)
