"""Tests for devserver.py ranges and connection bursts.

Browsers seek audio and video with Range requests; a server that answers 200 with the whole file
makes the playhead snap back to 0 (found 2026-11-05 on the demo-app showcase's song slider).
"""
import asyncio
import ctypes
import http.client
import json
import os
import subprocess
import sys
import threading
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devserver  # noqa: E402

BODY = bytes(range(256)) * 40  # 10240 bytes, every offset distinguishable


@pytest.fixture()
def server(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    (site / "song.mp3").write_bytes(BODY)
    mounts = tmp_path / "mounts.json"
    mounts.write_text(json.dumps({"m": str(site)}), encoding="utf-8")
    monkeypatch.setattr(devserver, "MOUNTS", str(mounts))
    monkeypatch.setattr(devserver, "LOG", str(tmp_path / "devserver.log"))
    monkeypatch.setattr(devserver, "_mounts", {"mtime": None, "map": {}})
    httpd = devserver.Server(("127.0.0.1", 0), devserver.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def get(port, headers=None, method="GET", path="/m/song.mp3"):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path, headers=headers or {})
    response = conn.getresponse()
    body = response.read()
    conn.close()
    return response, body


def test_a_plain_request_gets_the_whole_file_and_learns_ranges_work(server):
    response, body = get(server)
    assert response.status == 200
    assert body == BODY
    assert response.getheader("Accept-Ranges") == "bytes"


@pytest.mark.parametrize("method, old_url, new_url", [
    ("GET", "/looks", "/flowstate/"),
    ("GET", "/looks/", "/flowstate/"),
    ("GET", "/looks/x", "/flowstate/x"),
    ("HEAD", "/looks/x%20y/z?view=status&key=a%2Fb&key=c+d",
     "/flowstate/x%20y/z?view=status&key=a%2Fb&key=c+d"),
])
def test_legacy_looks_url_redirects_to_flowstate(server, method, old_url, new_url):
    response, body = get(server, method=method, path=old_url)
    assert (response.status, response.getheader("Location"), body) == (301, new_url, b"")


@pytest.mark.parametrize("spec, start, end", [
    ("bytes=1000-1999", 1000, 1999),
    ("bytes=10000-", 10000, 10239),        # open end: to the last byte
    ("bytes=-240", 10000, 10239),          # suffix: the last 240 bytes
    ("bytes=10200-99999", 10200, 10239),   # an end past the file is cut to the last byte
])
def test_a_range_gets_exactly_those_bytes(server, spec, start, end):
    response, body = get(server, {"Range": spec})
    assert response.status == 206
    assert body == BODY[start:end + 1]
    assert response.getheader("Content-Range") == f"bytes {start}-{end}/{len(BODY)}"
    assert response.getheader("Content-Length") == str(end - start + 1)


def test_a_partial_reply_keeps_the_media_type_and_the_unit_is_case_insensitive(server):
    response, body = get(server, {"Range": "Bytes=0-9"})
    assert response.status == 206
    assert body == BODY[:10]
    assert response.getheader("Content-Type") == "audio/mpeg"


def test_a_range_on_an_empty_file_gets_the_empty_file(server, tmp_path):
    (tmp_path / "site" / "empty.mp3").write_bytes(b"")
    for spec in ("bytes=-5", "bytes=0-"):
        response, body = get(server, {"Range": spec}, path="/m/empty.mp3")
        assert (response.status, body) == (200, b""), spec


def test_a_range_past_the_end_is_416_with_the_real_size(server):
    response, body = get(server, {"Range": "bytes=20000-"})
    assert response.status == 416
    assert response.getheader("Content-Range") == f"bytes */{len(BODY)}"


@pytest.mark.parametrize("spec", ["bytes=5-2", "items=0-5", "bytes=0-1,4-5", "bytes=abc"])
def test_a_range_it_cannot_serve_falls_back_to_the_whole_file(server, spec):
    response, body = get(server, {"Range": spec})
    assert response.status == 200
    assert body == BODY


def test_head_with_a_range_sends_headers_only(server):
    response, body = get(server, {"Range": "bytes=0-99"}, method="HEAD")
    assert response.status == 206
    assert body == b""
    assert response.getheader("Content-Length") == "100"


def test_the_mount_guard_still_refuses_traversal_with_a_range(server):
    response, _ = get(server, {"Range": "bytes=0-9"}, path="/m/%2e%2e/mounts.json")
    assert response.status == 403


@pytest.fixture()
def windows_listen_platform(monkeypatch):
    def win_error(code):
        error = OSError()
        error.winerror = code
        return error

    monkeypatch.setattr(devserver, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(ctypes, "WinError", win_error, raising=False)


def test_failed_windows_listen_raises_the_captured_error(monkeypatch, windows_listen_platform):
    not_a_socket = 10038  # Winsock WSAENOTSOCK
    winsock = SimpleNamespace(listen=lambda *_: -1, WSAGetLastError=lambda: 0)
    load_winsock = Mock(return_value=winsock)
    monkeypatch.setattr(ctypes, "WinDLL", load_winsock, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: not_a_socket, raising=False)
    socket = SimpleNamespace(fileno=lambda: 1)
    server = SimpleNamespace(socket=socket, request_queue_size=devserver.LISTEN_QUEUE)

    with pytest.raises(OSError) as error:
        devserver.Server.server_activate(server)
    assert error.value.winerror == not_a_socket
    load_winsock.assert_called_once_with("Ws2_32", use_last_error=True)


BURST = 64  # a proxy (tailscale serve) opening one connection per module of a 150-file page


@pytest.fixture()
def idle_server(tmp_path, monkeypatch):
    """A listening server that accepts nothing until the test starts it."""
    monkeypatch.setattr(devserver, "LOG", str(tmp_path / "devserver.log"))
    httpd = devserver.Server(("127.0.0.1", 0), devserver.Handler)
    httpd.started = False
    yield httpd
    if httpd.started:  # shutdown() waits forever on a server that never started
        httpd.shutdown()
    httpd.server_close()


@pytest.fixture()
def queued(idle_server):
    """BURST connections made before the server accepts any; the server starts after."""
    conns = []
    for i in range(BURST):
        # Past a full backlog Windows leaves the connect hanging, so time out fast and fail.
        conn = http.client.HTTPConnection("127.0.0.1", idle_server.server_address[1], timeout=1)
        try:
            conn.connect()
        except OSError as e:
            pytest.fail(f"connection {i + 1} of {BURST} not queued: {e!r}")
        conns.append(conn)
    threading.Thread(target=idle_server.serve_forever, daemon=True).start()
    idle_server.started = True
    return conns


def test_a_burst_of_connections_waiting_to_be_accepted_is_all_answered(queued):
    # The default backlog of 5 dropped most of a burst, which the proxy answered with 502
    # (Plush Valley over tailscale serve, 2026-11-19). Any reply, here a 404, means not dropped.
    statuses = []
    for conn in queued:
        conn.request("GET", "/no-such-mount/a.js")
        statuses.append(conn.getresponse().status)
        conn.close()
    assert statuses == [404] * BURST


MODULE_BURST = 440  # Number of ES module requests in the #1089 page load.
CONNECT_TIMEOUT_S = 1  # Full backlog on Windows can stall connects, as in the smaller burst test.
REPLY_TIMEOUT_S = 5  # Same response timeout as the other loopback requests in this file.
MODULE_REQUEST = b"GET /m/burst.mjs HTTP/1.0\r\nHost: localhost\r\n\r\n"


def burst_size():
    if sys.platform != "darwin":
        return MODULE_BURST
    # macOS caps every listen queue at this setting (128 by default), whatever the server asks for.
    limit = subprocess.check_output(["/usr/sbin/sysctl", "-n", "kern.ipc.somaxconn"])
    return min(MODULE_BURST, int(limit))


async def dial_module(address):
    return await asyncio.wait_for(asyncio.open_connection(*address), CONNECT_TIMEOUT_S)


async def fetch_module(reader, writer):
    try:
        writer.write(MODULE_REQUEST)
        response = await asyncio.wait_for(reader.read(), REPLY_TIMEOUT_S)
        _, _, status_and_rest = response.partition(b" ")
        return status_and_rest.partition(b" ")[0]
    finally:
        writer.close()
        await writer.wait_closed()


@pytest.fixture()
def burst_module(tmp_path, monkeypatch):
    (tmp_path / "burst.mjs").write_bytes(b"export default true;")
    monkeypatch.setattr(devserver, "mounts", lambda: {"m": str(tmp_path)})


async def saturated_module_burst(server):
    # Hold accept until every dial completes or times out to reproduce a full kernel listen queue.
    dials = await asyncio.gather(
        *(dial_module(server.server_address) for _ in range(burst_size())), return_exceptions=True
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.started = True
    replies = await asyncio.gather(
        *(fetch_module(*dial) for dial in dials if not isinstance(dial, BaseException)),
        return_exceptions=True,
    )
    return [dial for dial in dials if isinstance(dial, BaseException)], replies


def test_a_page_sized_module_burst_gets_every_response(idle_server, burst_module):
    failed_dials, replies = asyncio.run(saturated_module_burst(idle_server))
    connect_errors = Counter(type(error).__name__ for error in failed_dials)
    outcomes = Counter(repr(reply) if isinstance(reply, BaseException) else reply for reply in replies)
    assert outcomes == {b"200": burst_size()}, (connect_errors, outcomes)


def test_the_version_hash_covers_devserver_and_looks_api(tmp_path, monkeypatch):
    import hashlib
    here = os.path.dirname(os.path.abspath(devserver.__file__))
    names = ("devserver.py", "looks_api.py", "looks_delivery.py", "looks_text.py", "looks_status.py", "looks_usage.py", "looks_dashboard.py", "looks_snapshot.py",
             "looks_public.py", "devserver_static.py")
    both = b"".join(open(os.path.join(here, n), "rb").read() for n in names)
    assert devserver.code_version() == hashlib.sha256(both).hexdigest()[:12]
    assert devserver.CODE_FILES == names


def test_a_mounts_file_with_a_bom_still_reads(tmp_path, monkeypatch):
    # PowerShell 5.1 writes a BOM with -Encoding utf8; plain utf-8 json.load rejected it and every mount 404ed.
    mounts = tmp_path / "mounts.json"
    mounts.write_bytes(b"\xef\xbb\xbf" + json.dumps({"m": str(tmp_path)}).encode("utf-8"))
    monkeypatch.setattr(devserver, "MOUNTS", str(mounts))
    assert devserver.read_mounts() == {"m": os.path.normpath(str(tmp_path))}
