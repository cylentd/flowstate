"""Tests for fresh-start-guard.py, the UserPromptSubmit hook that holds a prompt sent
into a large, idle session once so Owner can /clear first."""
import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

HOOK = Path(__file__).with_name("fresh-start-guard.py")
_spec = importlib.util.spec_from_file_location("fresh_start_guard", HOOK)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

BIG = guard.CONTEXT_LIMIT + 130_000
SMALL = guard.CONTEXT_LIMIT - 50_000
# Over the clean-ledger line, under the running-work line.
MID = guard.CONTEXT_LIMIT + 20_000
assert MID < guard.CONDUCTOR_HARD_LIMIT
IDLE = guard.IDLE_MINUTES + 30
FRESH = guard.IDLE_MINUTES - 50


def stamp(minutes_ago):
    t = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutes_ago)
    return t.isoformat().replace("+00:00", "Z")


def assistant(ctx, minutes_ago, sidechain=False):
    return {"type": "assistant", "isSidechain": sidechain, "timestamp": stamp(minutes_ago),
            "message": {"usage": {"input_tokens": 10, "cache_creation_input_tokens": 0,
                                  "cache_read_input_tokens": ctx - 10, "output_tokens": 50}}}


def compact_boundary(minutes_ago):
    return {"type": "system", "subtype": "compact_boundary", "timestamp": stamp(minutes_ago)}


def write_transcript(tmp_path, entries):
    p = tmp_path / "t.jsonl"
    p.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    return p


def run_hook(tmp_path, transcript, session="s1", env_extra=None, stdin=None):
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDE_CONDUCTOR", "T3CODE_THREAD_ID", "FLOWSTATE_COMPACT_FIRST")}
    env["FRESH_START_STATE_DIR"] = str(tmp_path / "state")
    env["AGENT_CONDUCTOR_DIR"] = str(tmp_path / "conductor")
    env.update(env_extra or {})
    payload = stdin if stdin is not None else json.dumps({
        "hook_event_name": "UserPromptSubmit", "session_id": session,
        "transcript_path": str(transcript), "prompt": "next thing"})
    return subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True,
                          text=True, encoding="utf-8", env=env, timeout=30)


def held(r):
    return r.stdout.strip() and json.loads(r.stdout).get("decision") == "block"


def test_big_idle_session_is_held_with_clear_advice(tmp_path):
    t = write_transcript(tmp_path, [assistant(BIG, IDLE)])
    r = run_hook(tmp_path, t)
    assert r.returncode == 0
    assert held(r)
    reason = json.loads(r.stdout)["reason"]
    assert f"{BIG // 1000}k" in reason
    assert "/clear" in reason


def test_big_but_recent_session_passes(tmp_path):
    t = write_transcript(tmp_path, [assistant(BIG, FRESH)])
    r = run_hook(tmp_path, t)
    assert r.returncode == 0
    assert r.stdout.strip() == ""


def test_small_idle_session_passes(tmp_path):
    t = write_transcript(tmp_path, [assistant(SMALL, IDLE)])
    r = run_hook(tmp_path, t)
    assert r.returncode == 0
    assert r.stdout.strip() == ""


def test_resend_after_a_hold_passes(tmp_path):
    t = write_transcript(tmp_path, [assistant(BIG, IDLE)])
    first = run_hook(tmp_path, t)
    second = run_hook(tmp_path, t)
    assert held(first)
    assert second.returncode == 0
    assert second.stdout.strip() == ""


def test_resend_passes_however_long_after_the_hold(tmp_path, monkeypatch):
    monkeypatch.setenv("FRESH_START_STATE_DIR", str(tmp_path / "state"))
    t = write_transcript(tmp_path, [assistant(BIG, IDLE)])
    payload = {"session_id": "s1", "transcript_path": str(t)}
    now = dt.datetime.now(dt.timezone.utc)
    first = guard.decide(payload, now)
    later = guard.decide(payload, now + dt.timedelta(hours=3))
    assert first
    assert later is None


def test_hold_in_one_session_does_not_free_another(tmp_path):
    t = write_transcript(tmp_path, [assistant(BIG, IDLE)])
    run_hook(tmp_path, t, session="a")
    r = run_hook(tmp_path, t, session="b")
    assert held(r)


def write_ledger(tmp_path, conductors, items=()):
    d = tmp_path / "conductor"
    d.mkdir(exist_ok=True)
    (d / "ledger.json").write_text(
        json.dumps({"items": list(items), "conductors": conductors}), encoding="utf-8")


def item(repo, state, hours_ago=1):
    return {"repo": repo, "state": state, "updated": stamp(hours_ago * 60)}


CHECK = guard.CHECKPOINT_LIMIT + 5_000
CONDUCTOR = {"CLAUDE_CONDUCTOR": "worker-app"}


def note(r):
    """The context note a conductor hook added, or "" when it added none. Never a block."""
    if not r.stdout.strip():
        return ""
    out = json.loads(r.stdout)
    assert "decision" not in out
    return out["hookSpecificOutput"]["additionalContext"]


def test_conductor_over_the_clear_line_gets_a_flush_and_clear_note(tmp_path):
    r = run_hook(tmp_path, write_transcript(tmp_path, [assistant(BIG, FRESH)]), env_extra=CONDUCTOR)
    text = note(r)
    assert "ledger" in text
    assert "vision" in text
    assert "Next task: /clear first." in text


def test_conductor_between_checkpoint_and_clear_line_gets_a_checkpoint_only(tmp_path):
    text = note(run_hook(tmp_path, write_transcript(tmp_path, [assistant(CHECK, FRESH)]),
                        env_extra=CONDUCTOR))
    assert text.startswith("Checkpoint")
    assert "/clear" not in text


def test_conductor_below_the_checkpoint_gets_nothing(tmp_path):
    t = write_transcript(tmp_path, [assistant(guard.CHECKPOINT_LIMIT - 5_000, IDLE)])
    assert note(run_hook(tmp_path, t, env_extra=CONDUCTOR)) == ""


def test_conductor_note_repeats_only_after_a_band_of_growth(tmp_path):
    first = run_hook(tmp_path, write_transcript(tmp_path, [assistant(BIG, FRESH)]), env_extra=CONDUCTOR)
    same = run_hook(tmp_path, write_transcript(tmp_path, [assistant(BIG + 1000, FRESH)]),
                    env_extra=CONDUCTOR)
    grown = run_hook(tmp_path, write_transcript(
        tmp_path, [assistant(BIG + guard.CONDUCTOR_BAND, FRESH)]), env_extra=CONDUCTOR)
    assert note(first)
    assert note(same) == ""
    assert note(grown)


def test_conductor_with_running_work_is_asked_to_clear_only_at_the_hard_limit(tmp_path):
    write_ledger(tmp_path, {}, [item("worker-app", "running")])
    mid = note(run_hook(tmp_path, write_transcript(tmp_path, [assistant(MID, FRESH)]),
                        env_extra=CONDUCTOR))
    above = note(run_hook(tmp_path, write_transcript(
        tmp_path, [assistant(guard.CONDUCTOR_HARD_LIMIT + 1000, FRESH)]), env_extra=CONDUCTOR))
    assert mid.startswith("Checkpoint")
    assert "1 running" in above
    assert "strands" in above
    assert "Next task: /clear first." not in above


def test_running_item_of_another_repo_or_stale_does_not_count(tmp_path):
    write_ledger(tmp_path, {}, [item("other", "running"),
                                item("worker-app", "running", guard.RUNNING_STALE_HOURS + 1),
                                item("worker-app", "landed")])
    t = write_transcript(tmp_path, [assistant(BIG, FRESH)])
    assert "Next task: /clear first." in note(run_hook(tmp_path, t, env_extra=CONDUCTOR))


def test_t3_thread_registered_as_conductor_gets_the_note_not_a_block(tmp_path):
    write_ledger(tmp_path, {"worker-app": {"session": "worker-app-5b t3:abc", "seen": stamp(IDLE)}})
    t = write_transcript(tmp_path, [assistant(BIG, FRESH)])
    r = run_hook(tmp_path, t, env_extra={"T3CODE_THREAD_ID": "abc"})
    assert "Next task: /clear first." in note(r)


def test_t3_conductor_running_items_are_found_by_its_repo(tmp_path):
    write_ledger(tmp_path, {"worker-app": {"session": "worker-app-5b t3:abc", "seen": stamp(IDLE)}},
                 [item("worker-app", "running")])
    t = write_transcript(tmp_path, [assistant(BIG, FRESH)])
    r = run_hook(tmp_path, t, env_extra={"T3CODE_THREAD_ID": "abc"})
    assert "1 running" in note(r)


def test_t3_thread_not_registered_is_held(tmp_path):
    write_ledger(tmp_path, {"worker-app": {"session": "t3:other", "seen": stamp(IDLE)}})
    t = write_transcript(tmp_path, [assistant(BIG, IDLE)])
    r = run_hook(tmp_path, t, env_extra={"T3CODE_THREAD_ID": "abc"})
    assert held(r)


def test_t3_thread_id_matches_whole_word_only(tmp_path):
    write_ledger(tmp_path, {"worker-app": {"session": "worker-app-5b t3:abcd", "seen": stamp(IDLE)}})
    t = write_transcript(tmp_path, [assistant(BIG, IDLE)])
    r = run_hook(tmp_path, t, env_extra={"T3CODE_THREAD_ID": "abc"})
    assert held(r)


def test_ledger_entry_without_t3_env_is_held(tmp_path):
    write_ledger(tmp_path, {"worker-app": {"session": "worker-app-5b t3:abc", "seen": stamp(IDLE)}})
    t = write_transcript(tmp_path, [assistant(BIG, IDLE)])
    r = run_hook(tmp_path, t)
    assert held(r)


def test_t3_worker_thread_is_held_even_if_listed(tmp_path):
    thread = "thread:delegated-task:xyz"
    write_ledger(tmp_path, {"worker-app": {"session": f"w t3:{thread}", "seen": stamp(IDLE)}})
    t = write_transcript(tmp_path, [assistant(BIG, IDLE)])
    r = run_hook(tmp_path, t, env_extra={"T3CODE_THREAD_ID": thread})
    assert held(r)


def test_t3_thread_with_no_ledger_is_held(tmp_path):
    t = write_transcript(tmp_path, [assistant(BIG, IDLE)])
    r = run_hook(tmp_path, t, env_extra={"T3CODE_THREAD_ID": "abc"})
    assert held(r)


def test_compact_after_last_reply_passes(tmp_path):
    t = write_transcript(tmp_path, [assistant(BIG, IDLE + 5), compact_boundary(IDLE)])
    r = run_hook(tmp_path, t)
    assert r.returncode == 0
    assert r.stdout.strip() == ""


def test_subagent_entries_do_not_set_the_context_size(tmp_path):
    t = write_transcript(tmp_path, [assistant(SMALL, IDLE + 5), assistant(BIG, IDLE, sidechain=True)])
    r = run_hook(tmp_path, t)
    assert r.stdout.strip() == ""


def test_missing_transcript_passes(tmp_path):
    r = run_hook(tmp_path, tmp_path / "nope.jsonl")
    assert r.returncode == 0
    assert r.stdout.strip() == ""


def test_bad_stdin_passes(tmp_path):
    r = run_hook(tmp_path, tmp_path / "nope.jsonl", stdin="not json")
    assert r.returncode == 0
    assert r.stdout.strip() == ""
