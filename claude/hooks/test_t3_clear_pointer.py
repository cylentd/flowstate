"""Tests for t3-clear-pointer.py: one pointer line after /clear in a T3 Code thread."""
import json
import os
import subprocess
import sys
from pathlib import Path

HOOK = Path(__file__).with_name("t3-clear-pointer.py")


def run(source: str, thread: str | None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "T3CODE_THREAD_ID"}
    if thread is not None:
        env["T3CODE_THREAD_ID"] = thread
    return subprocess.run(
        [sys.executable, str(HOOK)], input=json.dumps({"source": source}),
        capture_output=True, text=True, encoding="utf-8", env=env, timeout=20,
    )


def test_clear_in_t3_thread_prints_pointer_with_thread_id():
    r = run("clear", "abc-123")
    assert r.returncode == 0
    assert "abc-123" in r.stdout
    assert "t3_thread_read" in r.stdout
    assert len(r.stdout.strip().splitlines()) == 1


def test_startup_prints_nothing():
    assert run("startup", "abc-123").stdout == ""


def test_outside_t3_prints_nothing():
    assert run("clear", None).stdout == ""


def test_delegated_worker_prints_nothing():
    assert run("clear", "thread:delegated-task:xyz").stdout == ""
