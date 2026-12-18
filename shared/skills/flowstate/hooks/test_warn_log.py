"""Tests for the best-effort hook audit log."""
from .warn_log import LOG_PATH_ENV, append_event


def test_unserializable_excerpt_leaves_no_log(tmp_path, monkeypatch):
    log = tmp_path / "hook-warns.jsonl"
    monkeypatch.setenv(LOG_PATH_ENV, str(log))

    append_event("test_hook", "warn", "test_rule", None, [object()])

    assert not log.exists()
