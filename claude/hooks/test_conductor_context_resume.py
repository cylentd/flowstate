"""A resumed session keeps the SessionStart brief it already holds; printing it again pays twice."""
import json

import pytest
from test_conductor_context import _recording_ledger, make_world, run_hook

MARKER = "You are the {} conductor: load the conductor skill."
COMPACTED = {"type": "system", "subtype": "compact_boundary"}


def brief_entry(repo="demo"):
    return {"type": "attachment", "attachment": {
        "type": "hook_success", "hookEvent": "SessionStart", "stdout": MARKER.format(repo)}}


def start(tmp_path, source, entries, ledger_body=None):
    github, ledger = make_world(tmp_path, ledger_body=ledger_body)
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    env = {"CLAUDE_CONDUCTOR": "demo", "CONDUCTOR_GITHUB_DIR": str(github),
           "CONDUCTOR_LEDGER_CMD": str(ledger)}
    return run_hook(env, {"hook_event_name": "SessionStart", "source": source,
                          "transcript_path": str(transcript)})


def test_resume_holding_the_brief_prints_nothing(tmp_path):
    assert start(tmp_path, "resume", [brief_entry()]).stdout == ""


def test_resume_holding_the_brief_still_says_hello(tmp_path):
    body, calls = _recording_ledger(tmp_path)
    start(tmp_path, "resume", [brief_entry()], ledger_body=body)
    assert calls.read_text(encoding="utf-8").splitlines() == ["hello --repo demo --session conductor-demo"]


@pytest.mark.parametrize("entries", [
    [],
    [brief_entry(), COMPACTED],
    [brief_entry("other")],
    [{"type": "user", "message": {"content": MARKER.format("demo")}}],
    [{**brief_entry(), "isSidechain": True}],
], ids=["empty", "compacted-away", "other-repo", "only-quoted-by-a-user", "only-in-a-sidechain"])
def test_resume_without_the_brief_in_context_prints_it(tmp_path, entries):
    assert MARKER.format("demo") in start(tmp_path, "resume", entries).stdout


def test_resume_after_a_brief_printed_since_compaction_prints_nothing(tmp_path):
    assert start(tmp_path, "resume", [COMPACTED, brief_entry()]).stdout == ""


@pytest.mark.parametrize("source", ["startup", "clear", "compact"])
def test_other_sources_print_the_brief_even_when_held(tmp_path, source):
    assert MARKER.format("demo") in start(tmp_path, source, [brief_entry()]).stdout


def test_resume_with_a_missing_transcript_prints_the_brief(tmp_path):
    github, ledger = make_world(tmp_path)
    env = {"CLAUDE_CONDUCTOR": "demo", "CONDUCTOR_GITHUB_DIR": str(github),
           "CONDUCTOR_LEDGER_CMD": str(ledger)}
    payload = {"source": "resume", "transcript_path": str(tmp_path / "gone.jsonl")}
    assert MARKER.format("demo") in run_hook(env, payload).stdout
