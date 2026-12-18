"""Tests for fresh-start-guard.py wording (Lead, never Conductor) and item (c): a registered Lead
that is not a chain root records "clear needed" in its ledger note instead of addressing Owner."""
import pytest

from test_fresh_start_guard import (BIG, FRESH, assistant, guard, item, note, run_hook, stamp,
                                    write_ledger, write_transcript)

THREAD = {"T3CODE_THREAD_ID": "abc"}


def lead(predecessor=None):
    entry = {"session": "t3:abc", "seen": stamp(FRESH)}
    if predecessor:
        entry["predecessor"] = predecessor
    return {"worker-app": entry}


def hook_note(tmp_path, ctx, conductors, items=(), env=THREAD):
    write_ledger(tmp_path, conductors, items)
    return note(run_hook(tmp_path, write_transcript(tmp_path, [assistant(ctx, FRESH)]), env_extra=env))


def test_lead_with_a_predecessor_records_clear_needed_and_never_addresses_owner(tmp_path):
    text = hook_note(tmp_path, BIG, lead("t3:coord"))
    assert 'record "clear needed" in your ledger item note' in text
    assert "Orchestrator" in text
    assert "Next task: /clear first." not in text


def test_lead_with_a_predecessor_and_running_work_records_clear_needed(tmp_path):
    above = hook_note(tmp_path, guard.CONDUCTOR_HARD_LIMIT + 1000, lead("t3:coord"),
                      [item("worker-app", "running")])
    assert "1 running" in above
    assert 'record "clear needed" in your ledger item note' in above
    assert "strands" not in above


def test_root_thread_may_still_address_owner(tmp_path):
    text = hook_note(tmp_path, BIG, lead())
    assert "Next task: /clear first." in text
    assert "clear needed" not in text


def test_terminal_session_sharing_the_key_with_a_chained_lead_keeps_root_wording(tmp_path):
    text = hook_note(tmp_path, BIG, lead("t3:coord"), env={"CLAUDE_CONDUCTOR": "worker-app"})
    assert "Next task: /clear first." in text
    assert "clear needed" not in text


@pytest.mark.parametrize("predecessor", [None, "t3:coord"])
def test_notes_say_lead_not_conductor(tmp_path, predecessor):
    text = hook_note(tmp_path, BIG, lead(predecessor))
    assert text.startswith("Lead at ")
    assert "Conductor" not in text


def test_rotate_note_says_lead_not_conductor(tmp_path):
    entry = lead("t3:coord")
    entry["worker-app"]["rotate"] = True
    text = hook_note(tmp_path, BIG, entry)
    assert text.startswith("Lead at ")
    assert "Conductor" not in text
