"""Tests for usage_by_session.py."""
import importlib.util
import json
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "usage_by_session", Path(__file__).with_name("usage_by_session.py"))
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)


def turn(msg_id, ts, cread=0, out=0):
    return {"type": "assistant", "timestamp": ts, "uuid": msg_id,
            "message": {"id": msg_id, "usage": {"input_tokens": 0, "output_tokens": out,
                                                "cache_read_input_tokens": cread,
                                                "cache_creation_input_tokens": 0}}}


def write(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")


def test_weights_follow_the_price_ratios():
    t = {"in": 10, "cwrite": 4, "cread": 100, "out": 2}
    assert mod.weight(t) == 10 + 4 * 1.25 + 100 * 0.1 + 2 * 5


def test_duplicate_message_ids_and_old_turns_count_once(tmp_path):
    write(tmp_path / "s1.jsonl", [turn("a", "2026-11-15T00:00:00Z", cread=1000),
                                  turn("a", "2026-11-15T00:00:01Z", cread=1000),
                                  turn("old", "2026-11-01T00:00:00Z", cread=9999)])
    rows = mod.session_rows(str(tmp_path), "2026-11-12")
    assert len(rows) == 1
    assert rows[0][0]["cread"] == 1000
    assert rows[0][0]["msgs"] == 1


def test_subagent_usage_is_added_to_its_session(tmp_path):
    write(tmp_path / "s1.jsonl", [turn("a", "2026-11-15T00:00:00Z", out=10)])
    write(tmp_path / "s1" / "subagents" / "w.jsonl", [turn("b", "2026-11-15T00:00:00Z", out=7)])
    rows = mod.session_rows(str(tmp_path), "2026-11-12")
    assert rows[0][0]["out"] == 10
    assert rows[0][1]["out"] == 7


def test_exit_code_is_1_only_when_a_session_is_over_the_line(tmp_path, capsys):
    write(tmp_path / "s1.jsonl", [turn("a", "2026-11-15T00:00:00Z", out=1_000_000)])
    assert mod.main([str(tmp_path), "2026-11-12", "--warn", "1"]) == 1
    assert "WARN" in capsys.readouterr().out
    assert mod.main([str(tmp_path), "2026-11-12", "--warn", "100"]) == 0
