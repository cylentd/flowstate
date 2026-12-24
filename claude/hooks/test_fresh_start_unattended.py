"""A prompt no person typed has nobody to resend it, so the fresh-start guard never holds it."""
import json

import pytest

from test_fresh_start_guard import BIG, IDLE, assistant, guard, held, run_hook, write_transcript

# First lines copied from real transcripts, with ids shortened.
AGENT_SENT = '[T3 Code: the agent in T3 thread "mcp:launch:abc" sent this message, not the user.]'
UNATTENDED = {
    "agent-sent": AGENT_SENT + "\n\nPlease land the branch.",
    "linked-environment": ('[T3 Code: the agent in T3 thread "mcp:launch:abc" on linked environment '
                           '"f282bf08" sent this message, not the user.]\n\nDone.'),
    "t3-tools": "[T3 Code: this message came through T3 Code's tools, not from the user typing in this chat.]\n\nHi",
    "scheduled": ('[T3 Code: scheduled task "scheduled-task:196f" sent this prompt, not the user typing '
                  'in this chat.]\n\nAnswers arrived.'),
    "delegate-wake": ("Delegated task node:delegated-task:command%3Amcp%3Aabc (Upload) in child thread "
                      "thread:delegated-task:command%3Amcp%3Aabc [completed]:\nDone."),
    "pr-update": ("Update on pull request #84 (https://github.com/o/r/pull/84), which T3 Code is watching "
                  "for you:\n- Checks failed"),
    "pr-merged": ("Pull request #99 (https://github.com/o/r/pull/99) was merged into staging by someone as "
                  "e24808f, so T3 Code stopped watching it."),
    "thread-ended": ("The thread you launched, [Fix](t3-thread://v2/env/mcp:launch:ab), ended: completed. "
                     "Read it with t3_thread_read."),
    "task-notification": "<task-notification>\n<task-id>bmu8</task-id>\n</task-notification>",
}


def run_prompt(tmp_path, prompt):
    transcript = write_transcript(tmp_path, [assistant(BIG, IDLE)])
    payload = json.dumps({"session_id": "s1", "transcript_path": str(transcript), "prompt": prompt})
    return run_hook(tmp_path, transcript, stdin=payload)


@pytest.mark.parametrize("prompt", UNATTENDED.values(), ids=UNATTENDED)
def test_prompt_no_person_typed_is_not_held(tmp_path, prompt):
    r = run_prompt(tmp_path, prompt)
    assert r.returncode == 0
    assert r.stdout.strip() == ""


@pytest.mark.parametrize("prompt", [
    "why did this arrive?\n" + AGENT_SENT,
    "explain " + AGENT_SENT,
    "Delegated task reviews are slow, why?",
    "Update on pull request #84: what changed?",
], ids=["quoted-later-line", "quoted-mid-line", "delegated-words", "pr-words"])
def test_human_prompt_mentioning_a_marker_is_held(tmp_path, prompt):
    assert held(run_prompt(tmp_path, prompt))


def test_unattended_prompt_leaves_the_hold_for_the_next_person(tmp_path):
    run_prompt(tmp_path, UNATTENDED["agent-sent"])
    assert held(run_prompt(tmp_path, "next thing"))


def test_every_marker_has_a_case():
    assert all(any(m.match(p) for p in UNATTENDED.values()) for m in guard.UNATTENDED_MARKERS)
