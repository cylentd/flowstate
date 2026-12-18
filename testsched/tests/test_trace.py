"""Tests for testsched.trace: the audit-hook recorder, in this process (SPEC 9 "Key", "Never cached").
The whole-run behaviour, in a fresh pytest process, is test_plugin.py. Run: python -m pytest testsched/tests/test_trace.py"""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from testsched import keys, trace  # noqa: E402


@pytest.fixture
def seeded(tmp_path):
    """Files that exist before the recorder starts, so the run did not make them."""
    (tmp_path / "data.json").write_text("1")
    (tmp_path / "items").mkdir()
    (tmp_path / "items" / "a.json").write_text("{}")
    return tmp_path


@pytest.fixture
def rec(seeded):
    r = trace.Recorder(root=str(seeded))
    r.install()
    yield r
    r.stop()


def norm(p):
    return os.path.normcase(os.path.abspath(str(p)))


# ---- pure helpers ----

@pytest.mark.parametrize("pyc, src", [
    ("pkg/__pycache__/mod.cpython-313.pyc", "pkg/mod.py"),
    ("pkg/__pycache__/test_x.cpython-313-pytest-9.1.1.pyc", "pkg/test_x.py"),
    ("pkg/mod.py", "pkg/mod.py"),
    ("pkg/data.json", "pkg/data.json"),
])
def test_a_cached_bytecode_file_stands_for_its_source(pyc, src):
    assert trace.source_of(os.path.normpath(pyc)) == os.path.normpath(src)


@pytest.mark.parametrize("mode, flags, output", [
    ("r", 0, False),
    ("rb", 0, False),
    ("w", 0, True),
    ("xb", 0, True),
    ("a", 0, False),      # appends keep what was there, so the old content is still an input
    ("r+", 0, False),
    (None, os.O_RDONLY, False),
    (None, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, True),
    (None, os.O_WRONLY | os.O_CREAT | os.O_EXCL, True),
])
def test_only_a_truncating_or_exclusive_open_makes_an_output(mode, flags, output):
    assert trace.is_output(mode, flags) is output


def test_an_event_newer_than_this_python_is_reported_missing():
    table = {"open": (3, 8), "sqlite3.connect": (3, 10), "future.event": (99, 0)}
    assert trace.missing_events((3, 9), table) == ["future.event", "sqlite3.connect"]


def test_this_python_has_every_audit_event_the_key_needs():
    assert trace.missing_events() == []


@pytest.mark.parametrize("platform, excludes_real", [("darwin", True), ("linux", False), ("win32", False)])
def test_only_macos_also_excludes_the_real_folder_behind_a_symlinked_prefix(
        monkeypatch, tmp_path, platform, excludes_real):
    link, real = str(tmp_path / "link"), str(tmp_path / "real")
    resolve = os.path.realpath
    monkeypatch.setattr(sys, "prefix", link)
    monkeypatch.setattr(os.path, "realpath", lambda p, **kw: real if p == link else resolve(p, **kw))
    prefixes = trace._prefixes(platform)
    assert norm(link) + os.sep in prefixes
    assert (norm(real) + os.sep in prefixes) is excludes_real


# ---- the recorder in this process ----

def test_a_read_file_is_hashed_as_it_was_when_read(rec, tmp_path):
    f = tmp_path / "data.json"
    assert norm(f) not in rec.snapshot()["files"]
    with open(f) as fh:
        fh.read()
    f.write_text("2")    # written after the read: the recorded hash is the content the test saw
    assert rec.snapshot()["files"][norm(f)] == keys.blob_hash_bytes(b"1")


def test_a_path_opened_while_missing_is_recorded_absent(rec, tmp_path):
    with pytest.raises(FileNotFoundError):
        open(tmp_path / "later.json")
    assert rec.snapshot()["files"][norm(tmp_path / "later.json")] == "absent"


def test_a_file_the_run_creates_is_an_output_not_an_input(rec, tmp_path):
    out = tmp_path / "out.txt"
    out.write_text("made here")
    out.read_text()
    snap = rec.snapshot()
    assert norm(out) not in snap["files"]
    assert norm(out) in snap["outputs"]


def test_a_listed_dir_is_hashed_by_its_names(rec, tmp_path):
    os.listdir(tmp_path / "items")
    assert rec.snapshot()["dirs"][norm(tmp_path / "items")] == keys.dir_hash(tmp_path / "items")


def test_install_probes_the_audit_events_and_finds_none_missing(rec):
    assert rec.missing_events == []


def test_an_event_that_does_not_fire_on_its_probe_is_missing_and_fails_closed(tmp_path):
    r = trace.Recorder(root=str(tmp_path), probes={"never.raised": lambda: None})
    r.install()
    r.stop()
    assert "never.raised" in r.missing_events
    assert "never.raised" in r.snapshot()["missing_events"]


def test_stop_restores_the_real_environ(tmp_path):
    real = os.environ
    r = trace.Recorder(root=str(tmp_path))
    r.install()
    assert os.environ is not real
    r.stop()
    assert os.environ is real


# ---- the recording environ ----

@pytest.fixture
def env():
    seen = {}
    inner = {"MODE": "fast", "HOME": "/h"}
    return trace.RecordingEnviron(inner, record=lambda k, v: seen.setdefault(k, v)), seen, inner


def test_reads_are_recorded_with_their_value_or_none(env):
    e, seen, _ = env
    assert e.get("MODE") == "fast"
    assert "NOPE" not in e
    with pytest.raises(KeyError):
        e["ALSO_NOPE"]
    assert seen == {"MODE": "fast", "NOPE": None, "ALSO_NOPE": None}


def test_a_var_the_run_set_itself_is_not_an_input(env):
    e, seen, inner = env
    e["MADE"] = "1"
    assert e["MADE"] == "1"
    assert inner["MADE"] == "1"
    assert seen == {}


def test_copying_the_whole_environ_records_every_var(env):
    e, seen, _ = env
    dict(e)
    assert seen == {"MODE": "fast", "HOME": "/h"}
