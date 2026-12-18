"""Tests for ticket_metrics.py: synthetic transcripts and ledger, no real home paths."""
import importlib.util
import json
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "ticket_metrics", Path(__file__).with_name("ticket_metrics.py"))
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

DAY = "2026-11-26"
NEXT_DAY = "2026-11-27"
LEAD_PROMPT = "<command-name>/lead</command-name> deliver X"


def user(text, ts=f"{DAY}T10:00:00Z"):
    return {"type": "user", "timestamp": ts, "message": {"content": text}}


def call(mid, ts, inp=0, cwrite=0, cread=0, out=0, model="claude-sonnet-5-5", side=False,
         cache_creation=None):
    usage = {"input_tokens": inp, "cache_creation_input_tokens": cwrite,
             "cache_read_input_tokens": cread, "output_tokens": out}
    if cache_creation:
        usage["cache_creation"] = cache_creation
    return {"type": "assistant", "timestamp": ts, "isSidechain": side,
            "message": {"id": mid, "model": model, "usage": usage}}


def write(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")


def fixture(tmp_path):
    root = tmp_path / "projects"
    a = call("a", f"{DAY}T10:00:01Z", inp=10, cwrite=1000, cread=39000, out=100)
    b = call("b", f"{DAY}T10:01:00Z", inp=10, cread=60000, out=50)
    sessions = {
        "lead1": [user(LEAD_PROMPT), a, a, b],
        "lead2": [user(LEAD_PROMPT), call("c", f"{DAY}T11:00:00Z", cread=60000, out=10)],
        "worker": [user("implementation sub-agent: build"),
                   call("d", f"{DAY}T12:00:00Z", cread=500000, out=500)],
        "old": [user(LEAD_PROMPT), call("e", "2026-11-20T10:00:00Z", cread=999999)],
    }
    for name, entries in sessions.items():
        write(root / "p" / f"{name}.jsonl", entries)
    return root


def ledger(tmp_path):
    items = [
        {"id": 1, "state": "landed", "updated": f"{DAY}T13:00:00Z"},
        {"id": 2, "state": "landed", "updated": f"{DAY}T14:00:00Z"},
        {"id": 3, "state": "landed", "updated": "2026-11-20T14:00:00Z"},
        {"id": 4, "state": "running", "updated": f"{DAY}T14:00:00Z"},
    ]
    path = tmp_path / "ledger.json"
    path.write_text(json.dumps(items), encoding="utf-8")
    return path


def window():
    return mod.parse_window(DAY, NEXT_DAY)


def test_floor_is_median_ctx_of_call_1_over_lead_sessions_in_window(tmp_path):
    m = mod.compute(fixture(tmp_path), json.loads(ledger(tmp_path).read_text()), *window())
    assert m["floor_n"] == 2
    assert m["floor_median"] == 50005  # median of 40010 and 60000


def test_mean_ctx_per_lead_call_counts_each_message_id_once(tmp_path):
    m = mod.compute(fixture(tmp_path), json.loads(ledger(tmp_path).read_text()), *window())
    assert m["calls"] == 3
    assert m["mean_ctx"] == (40010 + 60010 + 60000) / 3


def test_tokens_per_landed_item_divides_window_total_by_landed_in_window(tmp_path):
    m = mod.compute(fixture(tmp_path), json.loads(ledger(tmp_path).read_text()), *window())
    assert m["landed"] == 2
    assert m["raw_tokens"] == 40010 + 100 + 60010 + 50 + 60000 + 10 + 500000 + 500
    assert m["raw_per_item"] == m["raw_tokens"] / 2


def one_call_total(tmp_path, **kw):
    root = tmp_path / "projects"
    write(root / "p" / "s.jsonl", [user("x"), call("a", f"{DAY}T10:00:00Z", **kw)])
    return mod.compute(root, [], *window())


def test_opus_million_token_call_costs_hand_worked_29_40_usd(tmp_path):
    # Opus $/MTok: input 4, 5-minute cache write 5 (1.25x), cache read 0.4 (0.1x), output 20.
    m = one_call_total(tmp_path, inp=1_000_000, cwrite=1_000_000, cread=1_000_000,
                       out=1_000_000, model="claude-opus-5-5")
    assert m["usd"] == pytest.approx(29.4)


def test_unknown_model_is_priced_as_opus(tmp_path):
    m = one_call_total(tmp_path, inp=1_000_000, out=1_000_000, model="mystery-9")
    assert m["usd"] == pytest.approx(4 + 20)


def test_one_hour_cache_writes_cost_double_input_and_five_minute_writes_stay_at_1_25x(tmp_path):
    # Opus: 1M written, of which 400k for 1 hour: 0.4*8 + 0.6*5 = 6.2
    m = one_call_total(tmp_path, cwrite=1_000_000, model="claude-opus-5-5",
                       cache_creation={"ephemeral_1h_input_tokens": 400_000,
                                       "ephemeral_5m_input_tokens": 600_000})
    assert m["usd"] == pytest.approx(6.2)


def test_all_zero_usage_record_is_not_a_call(tmp_path):
    root = tmp_path / "projects"
    write(root / "p" / "s.jsonl", [user(LEAD_PROMPT), call("syn", f"{DAY}T10:00:00Z"),
                                   call("real", f"{DAY}T10:01:00Z", cread=5000)])
    m = mod.compute(root, [], *window())
    assert (m["all_calls"], m["calls"], m["floor_median"]) == (1, 1, 5000)


def test_message_id_copied_into_a_resumed_session_file_counts_once(tmp_path):
    root = tmp_path / "projects"
    shared = call("dup", f"{DAY}T10:00:00Z", cread=7000, out=3)
    write(root / "p" / "a.jsonl", [user("x"), shared])
    write(root / "p" / "b.jsonl", [user("x"), shared, call("new", f"{DAY}T11:00:00Z", cread=1000)])
    m = mod.compute(root, [], *window())
    assert (m["all_calls"], m["raw_tokens"]) == (2, 7003 + 1000)


def test_lead_stats_use_main_thread_calls_only_but_all_sessions_count_every_call(tmp_path):
    root = tmp_path / "projects"
    write(root / "p" / "lead.jsonl", [user(LEAD_PROMPT),
                                      call("m", f"{DAY}T10:00:00Z", cread=10_000),
                                      call("side", f"{DAY}T10:01:00Z", cread=900_000, side=True)])
    write(root / "p" / "lead" / "subagents" / "agent-1.jsonl",
          [user(LEAD_PROMPT), call("sub", f"{DAY}T09:00:00Z", cread=800_000)])
    m = mod.compute(root, [], *window())
    assert (m["floor_n"], m["floor_median"], m["calls"], m["mean_ctx"]) == (1, 10_000, 1, 10_000)
    assert (m["all_calls"], m["raw_tokens"]) == (3, 1_710_000)


def test_flowstate_session_is_not_a_lead(tmp_path):
    root = tmp_path / "projects"
    write(root / "p" / "co.jsonl", [user("<command-name>/flowstate</command-name> go"),
                                    call("a", f"{DAY}T10:00:00Z", cread=10_000)])
    m = mod.compute(root, [], *window())
    assert (m["floor_n"], m["calls"], m["all_calls"]) == (0, 0, 1)


def test_two_idless_calls_both_count(tmp_path):
    write(tmp_path / "p" / "lead.jsonl", [user(LEAD_PROMPT),
          call(None, f"{DAY}T10:00:01Z", inp=10),
          call(None, f"{DAY}T10:00:02Z", inp=20)])
    m = mod.compute(tmp_path, [], *window())
    assert (m["all_calls"], m["calls"], m["raw_tokens"]) == (2, 2, 30)


def test_projects_ancestor_and_project_name_can_be_subagents(tmp_path):
    root = tmp_path / "subagents" / "projects"
    write(root / "subagents" / "lead.jsonl", [user(LEAD_PROMPT),
          call("lead", f"{DAY}T10:00:01Z", inp=10)])
    m = mod.compute(root, [], *window())
    assert (m["floor_n"], m["calls"], m["all_calls"]) == (1, 1, 1)


@pytest.mark.parametrize("timestamp", [f"{NEXT_DAY}T00:00:00Z", f"{NEXT_DAY}T00:00:00.001Z"])
def test_window_end_excludes_calls_and_landings_at_or_after_end(tmp_path, timestamp):
    write(tmp_path / "p" / "lead.jsonl", [user(LEAD_PROMPT), call("end", timestamp, inp=10)])
    m = mod.compute(tmp_path, [{"state": "landed", "updated": timestamp}], *window())
    assert (m["floor_n"], m["calls"], m["all_calls"], m["landed"]) == (0, 0, 0, 0)


@pytest.mark.parametrize(("parent_id", "fork_id"), [("a", "b"), ("b", "a")])
def test_fork_keeps_usage_without_replacing_or_adding_a_floor(tmp_path, parent_id, fork_id):
    prompt = user(LEAD_PROMPT)
    first = call("first", f"{DAY}T10:00:01Z", inp=1_000)
    write(tmp_path / "p" / f"{parent_id}.jsonl", [prompt, first])
    inherited = [dict(record, sessionId=fork_id,
                      forkedFrom={"sessionId": parent_id, "messageUuid": uuid})
                 for record, uuid in [(prompt, "user-uuid"), (first, "assistant-uuid")]]
    write(tmp_path / "p" / f"{fork_id}.jsonl", inherited + [
        user("continue", f"{DAY}T11:00:00Z"), call("fork-new", f"{DAY}T11:00:01Z", cread=80_000)])
    m = mod.compute(tmp_path, [], *window())
    assert (m["floor_n"], m["floor_median"]) == (1, 1_000)
    assert (m["calls"], m["all_calls"], m["raw_tokens"]) == (2, 2, 81_000)


def test_no_landed_items_reports_none_per_item(tmp_path):
    m = mod.compute(fixture(tmp_path), [], *window())
    assert m["landed"] == 0
    assert m["raw_per_item"] is None


def test_output_is_at_most_15_lines_and_main_runs_on_files(tmp_path, capsys):
    root = fixture(tmp_path)
    led = ledger(tmp_path)
    rc = mod.main(["--since", DAY, "--until", NEXT_DAY, "--projects", str(root),
                   "--ledger", str(led)])
    lines = capsys.readouterr().out.strip().splitlines()
    assert rc == 0
    assert 1 <= len(lines) <= 15
    assert any("floor" in ln and "n=2" in ln for ln in lines)


WAKE_PROMPT = "ticket-wake 1042 resume"


def test_ticket_wake_floor_is_its_own_median_and_not_a_lead_floor(tmp_path):
    root = tmp_path / "projects"
    write(root / "p" / "w1.jsonl", [user(WAKE_PROMPT), call("w1", f"{DAY}T10:00:00Z", cread=30_000)])
    write(root / "p" / "w2.jsonl", [user(WAKE_PROMPT), call("w2", f"{DAY}T11:00:00Z", cread=40_000)])
    write(root / "p" / "l.jsonl", [user(LEAD_PROMPT), call("l", f"{DAY}T12:00:00Z", cread=60_000)])
    m = mod.compute(root, [], *window())
    assert (m["wake_floor_n"], m["wake_floor_median"]) == (2, 35_000)
    assert (m["floor_n"], m["floor_median"]) == (1, 60_000)


def test_ticket_wake_needs_the_prompt_to_start_with_the_marker(tmp_path):
    root = tmp_path / "projects"
    write(root / "p" / "x.jsonl", [user("please ticket-wake 5"), call("x", f"{DAY}T10:00:00Z", cread=9_000)])
    m = mod.compute(root, [], *window())
    assert (m["wake_floor_n"], m["wake_floor_median"]) == (0, None)


def test_render_prints_a_separate_ticket_wake_floor_line(tmp_path):
    root = tmp_path / "projects"
    write(root / "p" / "w.jsonl", [user(WAKE_PROMPT), call("w", f"{DAY}T10:00:00Z", cread=31_000)])
    m = mod.compute(root, [], *window())
    lines = mod.render(m, *window())
    assert "floor (ticket wake): median 31.0k, n=1" in lines
