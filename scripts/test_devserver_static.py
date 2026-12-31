"""Tests for how devserver.py sends whole files: gzip, validators and browser freshness (FS-2650).

A 45 MiB single-file page sent uncompressed and `no-store` is downloaded in full on every visit
over tailscale; these pin the smaller transfer without ever letting a browser show an old build.
"""
import gzip
import hashlib
import os
from pathlib import Path

import pytest

import devserver_static
from test_devserver import BODY, devserver, get, server  # noqa: F401  (server is a fixture)

TEXT = b"export const word = 'compressible';\n" * 200
NEWER = b"export const word = 'replacement!';\n" * 200  # the same length as TEXT
REVALIDATE = "private, no-cache"
IMMUTABLE = "private, max-age=31536000, immutable"
GZIP = {"Accept-Encoding": "gzip"}


@pytest.fixture()
def put(tmp_path, server):
    """Write one file into the mount and return its URL path."""
    def write(name, data=TEXT):
        target = tmp_path / "site" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return f"/m/{name}"
    return write


@pytest.fixture()
def compressions(monkeypatch):
    """The size of every input gzip was asked to compress."""
    sizes, real = [], gzip.compress

    def spy(data, *args, **kwargs):
        sizes.append(len(data))
        return real(data, *args, **kwargs)
    monkeypatch.setattr(gzip, "compress", spy)
    return sizes


@pytest.mark.parametrize("name", ["a.js", "a.mjs", "a.css", "a.html", "a.json", "a.svg", "a.wasm", "A.JS"])
def test_a_text_like_file_is_gzipped_when_accepted(server, put, name):
    response, body = get(server, GZIP, path=put(name))
    assert response.getheader("Content-Encoding") == "gzip"
    assert response.getheader("Vary") == "Accept-Encoding"
    assert response.getheader("Content-Length") == str(len(body))
    assert gzip.decompress(body) == TEXT


def test_a_45_mib_single_file_page_is_gzipped(server, put):
    page = b"<p>built page</p>\n" * (45 * 1024 * 1024 // 18)
    response, body = get(server, GZIP, path=put("big.html", page))
    assert response.getheader("Content-Encoding") == "gzip"
    assert gzip.decompress(body) == page


@pytest.mark.parametrize("accept", ["gzip", "GZip;Q=0.5", "x-gzip", "*", "br, *;q=0.1", "identity;q=1, gzip;q=1"])
def test_an_accept_encoding_that_allows_gzip_gets_it(server, put, accept):
    response, _ = get(server, {"Accept-Encoding": accept}, path=put("a.js"))
    assert response.getheader("Content-Encoding") == "gzip"


@pytest.mark.parametrize("accept", ["identity", "br", "gzip;q=0", "GZIP;Q=0.000", "*;q=0", "gzip;q=0, *",
                                    "gzip;q=nonsense"])
def test_an_accept_encoding_that_refuses_gzip_gets_the_plain_file(server, put, accept):
    response, body = get(server, {"Accept-Encoding": accept}, path=put("a.js"))
    assert (response.getheader("Content-Encoding"), body) == (None, TEXT)
    assert response.getheader("Vary") == "Accept-Encoding"


@pytest.mark.parametrize("name", ["a.png", "a.jpg", "a.mp4", "a.webm", "a.gz", "a.bin", "a.br", "a.zip", "a.woff2"])
def test_an_already_compressed_or_media_file_is_sent_as_is(server, put, name):
    response, body = get(server, GZIP, path=put(name))
    assert (response.getheader("Content-Encoding"), response.getheader("Vary"), body) == (None, None, TEXT)


def test_a_file_gzip_would_not_shrink_is_sent_as_is(server, put):
    response, body = get(server, GZIP, path=put("tiny.js", b"1"))
    assert (response.getheader("Content-Encoding"), body) == (None, b"1")


def test_a_directory_index_is_gzipped(server, put):
    put("docs/index.html")
    response, body = get(server, GZIP, path="/m/docs/?v=1")
    assert response.getheader("Content-Type") == "text/html; charset=utf-8"
    assert gzip.decompress(body) == TEXT


def test_head_describes_the_same_representation_as_get(server, put):
    url = put("a.js")
    sent, _ = get(server, GZIP, path=url)
    head, body = get(server, GZIP, method="HEAD", path=url)
    names = ("Content-Encoding", "Content-Length", "Content-Type", "ETag", "Vary", "Cache-Control")
    assert [head.getheader(n) for n in names] == [sent.getheader(n) for n in names]
    assert (head.status, body) == (200, b"")


@pytest.mark.parametrize("condition", ["{tag}", "W/{tag}", '"other", {tag}', "*"])
def test_a_matching_if_none_match_is_304_without_a_body(server, put, condition):
    url = put("a.js")
    tag = get(server, GZIP, path=url)[0].getheader("ETag")
    response, body = get(server, {**GZIP, "If-None-Match": condition.format(tag=tag)}, path=url)
    assert (response.status, body, response.getheader("ETag")) == (304, b"", tag)
    assert (response.getheader("Vary"), response.getheader("Cache-Control")) == ("Accept-Encoding", REVALIDATE)


def test_each_representation_has_its_own_etag(server, put):
    url = put("a.js")
    packed = get(server, GZIP, path=url)[0].getheader("ETag")
    response, body = get(server, {"If-None-Match": packed}, path=url)
    assert (response.status, body) == (200, TEXT)
    assert response.getheader("ETag") not in (None, packed)


@pytest.mark.parametrize("headers", [{}, GZIP])
def test_a_same_size_same_time_replacement_is_served_fresh(server, put, tmp_path, headers):
    url, target = put("a.js"), tmp_path / "site" / "a.js"
    old, stamp = get(server, headers, path=url)[0], target.stat()
    target.write_bytes(NEWER)
    os.utime(target, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    condition = {"If-None-Match": old.getheader("ETag"), "If-Modified-Since": old.getheader("Last-Modified")}
    response, body = get(server, {**headers, **condition}, path=url)
    assert (response.status, gzip.decompress(body) if headers else body) == (200, NEWER)


@pytest.mark.parametrize("name", ["a.js", "a.html", "a.png", "app-settings.js", "feature-deadbeef1.js",
                                  "app.3f9a1c2b.js", "report-20261231.json"])
def test_html_and_unproven_names_revalidate_every_visit(server, put, name):
    response, _ = get(server, path=put(name) + "?v=3f9a1c2b")
    assert response.getheader("Cache-Control") == REVALIDATE


@pytest.mark.parametrize("algorithm", ["md5", "sha1", "sha256"])
def test_a_name_holding_its_own_content_hash_stays_fresh(server, put, algorithm):
    digest = hashlib.new(algorithm, TEXT).hexdigest()[:10]
    response, _ = get(server, path=put(f"app.{digest}.js"))
    assert response.getheader("Cache-Control") == IMMUTABLE


def test_html_revalidates_even_under_a_content_hash_name(server, put):
    digest = hashlib.sha256(TEXT).hexdigest()[:10]
    response, _ = get(server, path=put(f"page-{digest}.html"))
    assert response.getheader("Cache-Control") == REVALIDATE


@pytest.mark.parametrize("headers, path, status", [
    ({}, "/m/missing.js", 404),
    ({}, "/m/%2e%2e/mounts.json", 403),
    ({"Range": "bytes=20000-"}, "/m/song.mp3", 416),
    ({"Range": "bytes=0-9"}, "/m/song.mp3", 206),
    ({}, "/", 200),
    ({}, "/__devserver", 200),
])
def test_errors_ranges_and_server_pages_are_never_stored(server, headers, path, status):
    response, _ = get(server, {**GZIP, **headers}, path=path)
    assert (response.status, response.getheader("Cache-Control")) == (status, "no-store")
    assert response.getheader("Content-Encoding") is None


@pytest.mark.parametrize("spec, expected", [("bytes=0-9", (206, TEXT[:10])), ("bytes=5-2", (200, TEXT))])
def test_a_range_request_stays_uncompressed(server, put, spec, expected):
    response, body = get(server, {**GZIP, "Range": spec}, path=put("a.js"))
    assert ((response.status, body), response.getheader("Content-Encoding")) == (expected, None)


def test_the_flowstate_page_keeps_its_original_response(server, put, monkeypatch):
    put("index.html")
    site = devserver.mounts()["m"]
    monkeypatch.setattr(devserver, "mounts", lambda: {"flowstate": site})
    response, body = get(server, GZIP, path="/flowstate/?view=status")
    assert (response.status, response.getheader("Cache-Control"), body) == (200, "no-store", TEXT)
    assert response.getheader("Content-Encoding") is None


def test_a_rejected_range_keeps_the_original_whole_file_response(server, put):
    response, body = get(server, {**GZIP, "Range": "bytes=5-2"}, path=put("a.js"))
    assert (response.status, response.getheader("Cache-Control"), body) == (200, "no-store", TEXT)
    assert response.getheader("Content-Encoding") is None


def test_a_folder_without_its_slash_still_redirects(server, put):
    put("docs/index.html")
    response, _ = get(server, GZIP, path="/m/docs")
    assert (response.status, response.getheader("Location")) == (301, "/m/docs/")


@pytest.mark.parametrize("data", [TEXT, b"1"])
def test_a_repeat_visit_does_not_compress_again(server, put, compressions, data):
    url = put("a.js", data + b"/* counted once */")
    first = get(server, GZIP, path=url)[1]
    assert get(server, GZIP, path=url)[1] == first
    assert len(compressions) == 1


def test_the_windows_keeper_copies_the_files_the_server_hashes():
    script = (Path(__file__).parent / "devserver.ps1").read_text(encoding="utf-8-sig")
    listed = script.split("$codeFiles = @(", 1)[1].split(")", 1)[0]
    assert tuple(name.strip().strip('"') for name in listed.split(",")) == devserver.CODE_FILES
    assert "devserver_static.py" in devserver.CODE_FILES


@pytest.mark.parametrize("max_bytes, max_entries", [(100, 10), (10_000, 2)])
def test_the_compression_cache_drops_its_oldest_entries_at_either_bound(max_bytes, max_entries):
    cache = devserver_static.GzipCache(max_bytes, max_entries)
    for digest, letter in (("a", b"a"), ("b", b"b"), ("a", b"a"), ("c", b"c"), ("d", b"d")):
        cache.get(digest, letter * 4000)
    assert "d" in cache.entries and "b" not in cache.entries
    assert cache.bytes == sum(map(len, cache.entries.values())) <= max_bytes
    assert len(cache.entries) <= max_entries


def test_a_file_too_large_to_hold_streams_as_before(server, put, monkeypatch):
    monkeypatch.setattr(devserver_static, "MAX_BUFFER_BYTES", len(TEXT) - 1)
    response, body = get(server, GZIP, path=put("a.js"))
    assert (response.status, response.getheader("Cache-Control"), body) == (200, "no-store", TEXT)
    assert response.getheader("Content-Encoding") is None
