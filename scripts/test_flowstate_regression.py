"""Full-suite receipt and due status through the command entry points."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest

from flowstate_regression import regression_status
from full_suite_receipt import Receipt, read_receipt, record_receipt, utc_timestamp

ROOT = Path(__file__).resolve().parents[1]
WRITER = ROOT / "shared/scripts/full_suite_receipt.py"
READER = ROOT / "scripts/flowstate_regression.py"
RUN = "2026-12-01T12:00:00Z"
NOW = "2026-12-03T12:00:00Z"
HANDOFF_TIMEOUT = 5


def run(script, path, *args):
    return subprocess.run([sys.executable, script, path, *args], capture_output=True, text=True)


def record(path, *, completed=RUN, result="pass", lands=10):
    return run(WRITER, path, "--completed-at", completed, "--result", result, "--land-count", str(lands))


def read(path, *, lands=12, max_lands=3, max_age_days=3, milestone=None):
    extra = ("--milestone-at", milestone) if milestone else ()
    return run(READER, path, "--now", NOW, "--land-count", str(lands),
               "--max-lands", str(max_lands), "--max-age-days", str(max_age_days), *extra)


def test_writer_stores_per_repo_receipt_and_accepts_identical_retry(tmp_path):
    alpha, beta = tmp_path / "alpha/receipt.json", tmp_path / "beta/receipt.json"
    writes = [record(alpha, completed="2026-12-01T04:00:00-08:00"), record(beta, result="fail"), record(alpha)]

    assert [done.returncode for done in writes] == [0, 0, 0]
    assert json.loads(alpha.read_bytes()) == dict(completed_at=RUN, result="pass", land_count=10)
    assert json.loads(beta.read_bytes()) == dict(completed_at=RUN, result="fail", land_count=10)


def test_stale_retry_preserves_newer_receipt(tmp_path):
    receipt = tmp_path / "receipt.json"
    writes = [record(receipt), record(receipt, completed=NOW, lands=12), record(receipt)]

    assert [done.returncode for done in writes] == [0, 0, 0]
    assert json.loads(receipt.read_bytes()) == dict(completed_at=NOW, result="pass", land_count=12)


def test_missing_receipt_reports_unknown_lands_since(tmp_path):
    done = read(tmp_path / "missing.json")

    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == dict(
        completed_at=None, result=None, lands_since=None, due=True, reasons=["missing_receipt"],
    )


@pytest.mark.parametrize(("result", "milestone", "max_lands", "max_age_days", "reasons"), [
    ("pass", RUN, 3, 3, []),
    ("fail", None, 3, 3, ["failed"]),
    ("pass", "2026-12-02T00:00:00Z", 3, 3, ["milestone_completed"]),
    ("pass", "2026-12-04T00:00:00Z", 3, 3, []),
    ("pass", None, 2, 3, ["land_count"]),
    ("pass", None, 3, 2, ["age"]),
    ("fail", "2026-12-02T00:00:00Z", 2, 2, ["failed", "milestone_completed", "land_count", "age"]),
])
def test_due_reasons_include_thresholds_at_equality(tmp_path, result, milestone, max_lands, max_age_days, reasons):
    receipt = tmp_path / "receipt.json"
    receipt.write_text(json.dumps(dict(completed_at=RUN, result=result, land_count=10)))
    done = read(receipt, milestone=milestone, max_lands=max_lands, max_age_days=max_age_days)

    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == dict(
        completed_at=RUN, result=result, lands_since=2, due=bool(reasons), reasons=reasons,
    )


def test_reader_reports_invalid_receipt_instead_of_missing(tmp_path):
    receipt = tmp_path / "receipt.json"
    receipt.write_text("{}")
    done = read(receipt)

    assert done.returncode == 2
    assert "invalid full-suite receipt" in done.stderr


def test_failed_replace_leaves_previous_receipt_for_retry(tmp_path, monkeypatch):
    path = tmp_path / "receipt.json"
    first = Receipt(utc_timestamp(RUN), "pass", 10)
    failed = Receipt(utc_timestamp(NOW), "fail", 12)
    record_receipt(path, first)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", Mock(side_effect=PermissionError("injected replace failure")))
        with pytest.raises(PermissionError, match="injected replace failure"):
            record_receipt(path, failed)
    assert json.loads(path.read_bytes()) == dict(completed_at=RUN, result="pass", land_count=10)
    assert record_receipt(path, failed) is True
    assert json.loads(path.read_bytes()) == dict(completed_at=NOW, result="fail", land_count=12)


def test_conflicting_retry_reports_error_and_preserves_first_result(tmp_path):
    path = tmp_path / "receipt.json"
    record_receipt(path, Receipt(utc_timestamp(RUN), "pass", 10))

    with pytest.raises(ValueError, match="conflicting receipts for the same completion time"):
        record_receipt(path, Receipt(utc_timestamp(RUN), "fail", 10))
    assert json.loads(path.read_bytes()) == dict(completed_at=RUN, result="pass", land_count=10)


@contextmanager
def exclusive_windows_handle(path):  # shape: allow Win32 handle setup and cleanup in one scope
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    generic_read, open_existing = 0x80000000, 3
    handle = create(str(path), generic_read, 0, None, open_existing, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


class WriterSharingWindow:
    def __init__(self, monkeypatch):
        self.replace = Path.replace
        self.read_bytes = Path.read_bytes
        self.held = Event()
        self.refused = Event()
        self.published = Event()
        monkeypatch.setattr(Path, "replace", lambda source, target: self.replace_during_poll(source, target))
        monkeypatch.setattr(Path, "read_bytes", lambda path: self.poll_during_replace(path))

    def replace_during_poll(self, source, target):
        with exclusive_windows_handle(target):
            self.held.set()
            if not self.refused.wait(HANDOFF_TIMEOUT):
                raise TimeoutError("poll did not meet the writer's open handle")
        try:
            return self.replace(source, target)
        finally:
            self.published.set()

    def poll_during_replace(self, path):
        try:
            return self.read_bytes(path)
        except PermissionError:
            if self.held.is_set():
                self.refused.set()
                if not self.published.wait(HANDOFF_TIMEOUT):
                    raise TimeoutError("writer did not finish replacement")
            raise


@pytest.fixture
def reader_closes_after_refusal(tmp_path, monkeypatch):
    path = tmp_path / "receipt.json"
    record_receipt(path, Receipt(utc_timestamp(RUN), "pass", 10))
    replace = Path.replace

    def close_reader_after_refusal(source, target):
        try:
            return replace(source, target)
        except PermissionError:
            reader.close()
            raise

    with path.open("rb") as reader:
        monkeypatch.setattr(Path, "replace", close_reader_after_refusal)
        yield path, reader


class TestWindowsSharing:
    def test_poll_retries_during_windows_writer_replacement(self, tmp_path, monkeypatch):
        path = tmp_path / "receipt.json"
        older = Receipt(utc_timestamp(RUN), "pass", 10)
        newer = Receipt(utc_timestamp(NOW), "fail", 12)
        path.write_text(json.dumps(older.to_dict()), encoding="utf-8")
        window = WriterSharingWindow(monkeypatch)

        with ThreadPoolExecutor(max_workers=1) as pool:
            writer = pool.submit(record_receipt, path, newer)
            assert window.held.wait(HANDOFF_TIMEOUT)
            polled = read_receipt(path)
            published = writer.result(timeout=HANDOFF_TIMEOUT)
        assert published is True
        assert polled == newer
        assert {entry.name for entry in tmp_path.iterdir()} == {"receipt.json", "receipt.json.lock"}

    def test_replace_retries_after_windows_reader_closes(self, tmp_path, reader_closes_after_refusal):
        path, reader = reader_closes_after_refusal
        newer = Receipt(utc_timestamp(NOW), "fail", 12)

        published = record_receipt(path, newer)
        assert reader.closed
        assert published is True
        assert read_receipt(path) == newer
        assert {entry.name for entry in tmp_path.iterdir()} == {"receipt.json", "receipt.json.lock"}


@pytest.mark.parametrize(("land_count", "max_lands", "max_age_days", "now", "error"), [
    (-1, 3, 3, NOW, "land count must be a nonnegative integer"),
    (10, 0, 3, NOW, "land and age thresholds must be positive integers"),
    (10, 3, 0, NOW, "land and age thresholds must be positive integers"),
    (9, 3, 3, NOW, "current land count is below the receipt's land count"),
    (10, 3, 3, "2026-11-30T12:00:00Z", "current time is before the receipt's completion time"),
])
def test_invalid_status_inputs_raise(tmp_path, land_count, max_lands, max_age_days, now, error):
    path = tmp_path / "receipt.json"
    record_receipt(path, Receipt(utc_timestamp(RUN), "pass", 10))

    with pytest.raises(ValueError, match=error):
        regression_status(path, now=utc_timestamp(now), land_count=land_count,
                          max_lands=max_lands, max_age_days=max_age_days)
