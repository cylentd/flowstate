"""Tests for the rotate note in fresh-start-guard.py: a registered T3 conductor that opted in
(hello --rotate, which handoff carries to its successor) is told to rotate, not to clear."""
import json

import pytest

from test_fresh_start_guard import (BIG, CHECK, FRESH, assistant, compact_boundary, guard, item,
                                    note, run_hook, stamp, write_ledger, write_transcript)

THREAD = {"T3CODE_THREAD_ID": "abc"}


def registered(rotate=True):
    entry = {"session": "t3:abc", "seen": stamp(FRESH)}
    if rotate:
        entry["rotate"] = True
    return {"worker-app": entry}


def hook_note(tmp_path, ctx, conductors, items=(), env=THREAD):
    write_ledger(tmp_path, conductors, items)
    return note(run_hook(tmp_path, write_transcript(tmp_path, [assistant(ctx, FRESH)]), env_extra=env))


def test_rotating_conductor_over_the_clear_line_is_told_to_rotate(tmp_path):
    text = hook_note(tmp_path, BIG, registered())
    for step in ("rotate", "t3_thread_launch", "conductor-ledger.py handoff", "heartbeat", "link"):
        assert step in text
    assert "Launch only when the user has requested a new thread" in text
    assert "keep wake tasks, including paused wakes" in text
    assert "/clear" not in text


def test_rotating_conductor_is_told_to_settle_its_own_thread_and_title_the_successor(tmp_path):
    # 2026-11-25: Lead · demo-app #4 followed this note, skipped the settle step and titled its
    # successor "demo-app Lead (successor of demo-app-19)", because the note named neither.
    text = hook_note(tmp_path, BIG, registered())
    assert 't3_thread_organize action "settle"' in text
    assert "Lead · <scope> #<n+1>" in text
    assert "continuous.md" in text


def test_rotation_note_marks_the_successor_without_invoking_the_lead_skill(tmp_path):
    text = hook_note(tmp_path, BIG, registered())
    assert "successor of t3:abc; read handoff <ref>. Read adapters/t3-successor.md." in text
    assert "/lead" not in text


def with_persona(tmp_path, persona):
    """A registration whose repo folder holds a flowstate.json scope (persona None: none declared)."""
    repo = tmp_path / "scope-repo"
    repo.mkdir()
    scope = {} if persona is None else {"persona": persona}
    (repo / "flowstate.json").write_text(json.dumps({"scopes": {"worker-app": scope}}), encoding="utf-8")
    conductors = registered()
    conductors["worker-app"]["path"] = str(repo)
    return conductors


def test_1929_rotation_title_uses_the_scope_persona_name(tmp_path):
    text = hook_note(tmp_path, BIG, with_persona(tmp_path, {"name": "Harbor"}))
    assert 'Title it "Lead · Harbor #<n+1>"' in text
    assert "Lead · <scope> #<n+1>" not in text


@pytest.mark.parametrize("persona", [None, {}, {"name": "  "}, {"name": 7}])
def test_1929_rotation_title_falls_back_without_a_persona_name(tmp_path, persona):
    text = hook_note(tmp_path, BIG, with_persona(tmp_path, persona))
    assert 'Title it "Lead · <scope> #<n+1>"' in text


def test_rotating_conductor_still_saves_state_first(tmp_path):
    text = hook_note(tmp_path, BIG, registered())
    assert "ledger" in text
    assert "vision" in text


def test_rotating_conductor_names_its_t3_id_for_the_handoff_command(tmp_path):
    assert "--from t3:abc" in hook_note(tmp_path, BIG, registered())


def test_rotation_note_includes_stale_registrations_in_the_lead_number_lookup(tmp_path):
    conductors = registered()
    conductors["worker-app"]["seen"] = "2000-01-01T00:00:00Z"
    text = hook_note(tmp_path, BIG, conductors)
    assert "your lead in who --json --all;" in text


def test_AC_1315_2_rotation_note_defaults_to_low_and_preserves_overrides(tmp_path):
    text = hook_note(tmp_path, BIG, registered())
    assert "shared/model-routing.md" in text
    assert "explicit user override" in text
    assert 'modelSelection.options' in text
    assert 'reasoningEffort: "low"' in text
    assert 'effort: "medium"' in text


def test_rotating_conductor_with_running_work_rotates_only_at_the_hard_limit(tmp_path):
    items = [item("worker-app", "running")]
    mid = hook_note(tmp_path, guard.CONTEXT_LIMIT + 20_000, registered(), items)
    above = hook_note(tmp_path, guard.CONDUCTOR_HARD_LIMIT + 1000, registered(), items)
    assert mid.startswith("Checkpoint")
    assert "rotate" in above
    assert "1 running" in above
    assert "/clear" not in above


def test_rotating_conductor_below_the_clear_line_gets_the_plain_checkpoint(tmp_path):
    text = hook_note(tmp_path, CHECK, registered())
    assert text.startswith("Checkpoint")
    assert "rotate" not in text


def test_registered_conductor_without_the_flag_keeps_the_clear_note(tmp_path):
    text = hook_note(tmp_path, BIG, registered(rotate=False))
    assert "Next task: /clear first." in text
    assert "rotate" not in text


def test_env_conductor_keeps_the_clear_note(tmp_path):
    text = hook_note(tmp_path, BIG, registered(), env={"CLAUDE_CONDUCTOR": "worker-app"})
    assert "Next task: /clear first." in text


TRIAL = {"T3CODE_THREAD_ID": "abc", "FLOWSTATE_COMPACT_FIRST": "worker-app"}


def trial_note(tmp_path, entries, items=()):
    write_ledger(tmp_path, registered(), items)
    return note(run_hook(tmp_path, write_transcript(tmp_path, entries), env_extra=TRIAL))


def test_trial_lead_compacts_once_before_its_first_rotation(tmp_path):
    # 2026-12-03 audit: a rotation cost 0.52M weighted, a compaction an estimated 0.15M.
    text = trial_note(tmp_path, [assistant(BIG, FRESH)])
    assert "/compact" in text
    assert "t3_thread_send" in text
    assert '"abc"' in text
    assert "t3_thread_launch" not in text
    assert "ledger" in text


def test_trial_lead_is_told_to_reground_from_the_ledger_after_compacting(tmp_path):
    text = trial_note(tmp_path, [assistant(BIG, FRESH)])
    assert "takeover" in text
    assert "--running" in text


def test_trial_lead_compact_note_does_not_carry_the_coordinator_id(tmp_path):
    # #1176: a Lead reads the Coordinator address from coordinator-for each time, never a copy.
    text = trial_note(tmp_path, [assistant(BIG, FRESH)])
    assert "/compact" in text
    assert "Coordinator" not in text


def test_trial_lead_rotates_once_it_has_compacted(tmp_path):
    text = trial_note(tmp_path, [assistant(BIG, 30), compact_boundary(20), assistant(BIG, FRESH)])
    assert "t3_thread_launch" in text
    assert "/compact" not in text


def test_trial_lead_with_running_work_compacts_only_at_the_hard_limit(tmp_path):
    items = [item("worker-app", "running")]
    mid = trial_note(tmp_path, [assistant(guard.CONTEXT_LIMIT + 20_000, FRESH)], items)
    above = trial_note(tmp_path, [assistant(guard.CONDUCTOR_HARD_LIMIT + 1000, FRESH)], items)
    assert mid.startswith("Checkpoint")
    assert "/compact" in above


def test_trial_lead_rotates_if_the_asked_compaction_never_ran(tmp_path):
    first = trial_note(tmp_path, [assistant(BIG, FRESH)])
    again = trial_note(tmp_path, [assistant(BIG + guard.CONDUCTOR_BAND, FRESH)])
    assert "/compact" in first
    assert "t3_thread_launch" in again
    assert "/compact" not in again


def test_trial_key_without_rotate_keeps_the_clear_note(tmp_path):
    write_ledger(tmp_path, registered(rotate=False))
    text = note(run_hook(tmp_path, write_transcript(tmp_path, [assistant(BIG, FRESH)]), env_extra=TRIAL))
    assert "Next task: /clear first." in text
    assert "/compact" not in text


def test_checkpoints_restart_after_a_compaction(tmp_path):
    # The band marker held 7 from before the compaction, so 100k to 175k went silent.
    first = trial_note(tmp_path, [assistant(BIG, 30)])
    after = trial_note(tmp_path, [assistant(BIG, 30), compact_boundary(20), assistant(CHECK, FRESH)])
    assert "/compact" in first
    assert after.startswith("Checkpoint")


def test_a_tool_result_naming_compact_boundary_is_not_a_compaction(tmp_path):
    echo = {"type": "user", "timestamp": stamp(25),
            "message": {"content": [{"type": "tool_result", "content": '"compact_boundary"'}]}}
    text = trial_note(tmp_path, [assistant(BIG, 30), echo, assistant(BIG, FRESH)])
    assert "/compact" in text


def test_lead_outside_the_trial_rotates_without_compacting(tmp_path):
    text = hook_note(tmp_path, BIG, registered(), env={"T3CODE_THREAD_ID": "abc",
                                                      "FLOWSTATE_COMPACT_FIRST": "other"})
    assert "t3_thread_launch" in text
    assert "/compact" not in text


def test_non_conductor_session_is_still_held_with_clear_advice(tmp_path):
    t = write_transcript(tmp_path, [assistant(BIG, guard.IDLE_MINUTES + 30)])
    r = run_hook(tmp_path, t)
    assert json.loads(r.stdout)["decision"] == "block"
    assert "/clear" in json.loads(r.stdout)["reason"]
