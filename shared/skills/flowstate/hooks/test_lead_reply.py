"""Tests for the lead-reply Stop hook. Run: python -m pytest shared/skills/flowstate/hooks/test_lead_reply.py -q"""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from flowstate.hooks import lead_reply  # noqa: E402
from flowstate.hooks.lead_reply import ENFORCE_FROM, check, decide  # noqa: E402

SAMPLES = json.loads((HERE / "lead_reply_samples.json").read_text(encoding="utf-8"))["samples"]
ADAPTER = HERE.parents[3] / "claude" / "hooks" / "lead-reply-guard.py"
ASKING = "Want me to queue #711 next?"
LOOKS_BASE = "https://host.example\x2ets.net/looks/"  # #1499: a reply naming an open ask carries its link
LEAD, COORDINATOR, RETIRED, STALE = "lead-1", "coord-1", "old-lead", "stale-lead"
# A launched Lead's rotation successor, Owner's own `hello --david` thread, and its successor.
LEAD_NEXT, OWNER_ROOT, OWNER_OLD, OWNER_NEXT = "lead-2", "owner-1", "owner-old", "owner-2"


@pytest.fixture(autouse=True)
def warn_log(tmp_path, monkeypatch):
    path = tmp_path / "hook-warns.jsonl"
    monkeypatch.setenv("AGENT_HOOK_WARN_LOG", str(path))
    home = tmp_path / "home"
    (home / ".flowstate").mkdir(parents=True)
    (home / ".flowstate" / "config.json").write_text(json.dumps({"link_url": LOOKS_BASE}), encoding="utf-8")
    for var in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(var, str(home))
    return path


def parked_items(ids):
    return [{"id": i, "repo": "sample", "state": "needs-david", "question": "Which?", "title": "t"} for i in ids]


@pytest.mark.parametrize("sample", SAMPLES, ids=[s["name"] for s in SAMPLES])
def test_real_reply_blocks_only_an_unparked_chat_ask(sample):
    reason = check(sample["text"], parked_items(sample["parked"]))

    assert (reason is not None) == (sample["expect"] == "block")


def test_real_samples_cover_five_block_and_five_pass():
    kinds = [s["expect"] for s in SAMPLES]

    assert kinds.count("block") >= 5
    assert kinds.count("pass") >= 5


@pytest.mark.parametrize("reply,blocked", [
    ("Done.\n\nNext: I'll land #854.", False),
    ("Two options exist.\n\nWhich do you prefer?", True),
    ("Fix is ready.\n\nShould I land it now?", True),
    ("Options:\n- a) land\n- b) drop\n\nPick a or b.", True),
    ("Next: reply `go` to start #854.", True),
    ("The skill bans \"reply X\" menus, so #854 starts now.", False),
    ("Done.\n\nNext: pick up #854 now.", False),
    ("Done.\n\nNext: choose the cheaper lane for #854's tests and start the run.", False),
    ("The reviewer reply \"PASS\" came in, so #854 lands next.", False),
    ("The reviewer reply `PASS` came in, so #854 lands next.", False),
    ("The skill says \"should I land it?\" is banned, so I land #854.", False),
    ("Did the flaky test you saw recur? No, 3 of 3 green.", False),
    ("Fix is ready.\n\nDo you want a or b? Yes or no.", True),
    ("Tests pass.\n\nReply `go` to start #854.", True),
    ("Tests pass. Reply yes or no.", True),
    ("**Waiting on you:** reply `yes` to start #854.", True),
    ("Open the page and reply `a` or your list.", True),
    ("Fix is ready.\n\nIs it OK to land?", True),
    ("Both lanes work. Your call.", True),
    ("Both lanes work.\n\nPlease choose a or b.", True),
    ("Fix is ready.\n\nDo you want a or b? Yes, or no.", True),
    ("Did the flaky test you saw recur? No. 3 of 3 green.", False),
    ("Did the flaky test you saw recur? **No**, 3 of 3 green.", False),
    ("The upshot is that good coverage caught it.", False),
    ("The fix is that fine-grained locks avoid the race.", False),
    ("Review passed.\n\nThe reason is that good tests caught it early. Next: I land #854.", False),
    ("Fix is ready.\n\nIs that fine?", True),
    ("Fix is ready. Is everything ok", True),
])
def test_closing_phrase_detection(reply, blocked):
    assert (check(reply, []) is not None) == blocked


def test_ask_in_one_paragraph_is_not_parked_by_another_paragraphs_item():
    reply = "Holo work waits on #498.\n\nWant me to queue #711 next?"

    assert check(reply, parked_items([498])) is not None


def test_ask_that_names_its_own_parked_item_passes_beside_a_plain_paragraph():
    reply = "Review passed.\n\nWant me to pick a or b? See #498."

    assert check(reply, parked_items([498])) is None


def test_ask_three_paragraphs_from_the_end_passes():
    reply = "Want me to queue #711 next?\n\nReview passed.\n\nQA passed.\n\nNext: I land #854."

    assert check(reply, []) is None


def test_relay_item_named_anywhere_in_the_reply_covers_a_bare_reply_ask():
    reply = "Parked #860.\n\nReview passed.\n\nQA passed.\n\nReply `a` or `b`."

    assert check(reply, parked_items([860])) is None


@pytest.mark.parametrize("question", [
    "Should I land next?", "Want me to land next?", "Shall I land next?", "Is it OK to land next?",
])
def test_distant_relay_item_does_not_cover_a_decision_question(question):
    reply = f"Parked #860.\n\nReview passed.\n\nQA passed.\n\n{question}"

    assert check(reply, parked_items([860])) is not None


@pytest.mark.parametrize("ask", ["Pick `a` or `b`.", "Reply `a` or `b`."])
def test_distant_relay_item_covers_a_pick_or_reply_ask(ask):
    reply = f"Parked #860.\n\nReview passed.\n\nQA passed.\n\n{ask}"

    assert check(reply, parked_items([860])) is None


@pytest.mark.parametrize("reply", [
    "Review passed.\n\nParked #860.\n\nShould I land next?",
    "Parked #860. Should I land next?",
])
def test_relay_item_in_the_same_or_previous_paragraph_covers_a_decision_question(reply):
    assert check(reply, parked_items([860])) is None


def test_block_reason_names_the_ask_command():
    reason = check(ASKING, [])

    assert " ask " in reason
    assert "--question" in reason


# The ledger's registrations, without their "seen" stamps (the fixture adds those).
# LEAD was launched by COORDINATOR; LEAD_NEXT took over from RETIRED, which COORDINATOR launched.
# OWNER_ROOT is Owner's own hello --david thread; OWNER_NEXT took over from OWNER_OLD, another.
CONDUCTORS = {
    "sample": {"session": f"t3:{LEAD}", "predecessor": f"t3:{COORDINATOR}", "coordinator": f"t3:{COORDINATOR}"},
    "rotated": {"session": f"t3:{LEAD_NEXT}", "predecessor": f"t3:{RETIRED}", "coordinator": f"t3:{COORDINATOR}"},
    "other": {"session": f"t3:{STALE}", "predecessor": f"t3:{COORDINATOR}"},
    "own": {"session": f"t3:{OWNER_ROOT}", "root": "--david"[2:]},
    "own-next": {"session": f"t3:{OWNER_NEXT}", "predecessor": f"t3:{OWNER_OLD}"},
}
SETTLED = {
    f"t3:{RETIRED}": {"session": f"t3:{RETIRED}", "scope": "rotated", "predecessor": f"t3:{COORDINATOR}"},
    f"t3:{OWNER_OLD}": {"session": f"t3:{OWNER_OLD}", "scope": "own-next", "root": "--david"[2:]},
}


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    seen = now.isoformat()
    old = (now - timedelta(days=3)).isoformat()
    (tmp_path / "ledger.json").write_text(json.dumps({
        "conductors": {k: dict(v, seen=old if k == "other" else seen) for k, v in CONDUCTORS.items()},
        "coordinators": {f"t3:{COORDINATOR}": {"session": f"t3:{COORDINATOR}", "seen": seen, "root": "--david"[2:]}},
        "settled": {k: dict(v, seen=seen) for k, v in SETTLED.items()},
        "items": parked_items([498]),
    }), encoding="utf-8")
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    return tmp_path


def test_lead_ask_before_enforce_date_warns_and_lets_reply_through(ledger):
    out = decide({"last_assistant_message": ASKING}, LEAD, ENFORCE_FROM - timedelta(days=1))

    assert "decision" not in out
    assert "--question" in out["systemMessage"]
    assert ENFORCE_FROM.isoformat() in out["systemMessage"]


@pytest.mark.parametrize("days_after", [0, 1])
def test_lead_ask_from_enforce_date_blocks(ledger, days_after):
    out = decide({"last_assistant_message": ASKING}, LEAD, ENFORCE_FROM + timedelta(days=days_after))

    assert out["decision"] == "block"
    assert "--question" in out["reason"]


@pytest.mark.parametrize("thread", [COORDINATOR, RETIRED, STALE, "unregistered", "", f"thread:delegated-task:{LEAD}"])
def test_non_lead_session_is_never_touched(ledger, thread):
    assert decide({"last_assistant_message": ASKING}, thread, ENFORCE_FROM) is None


@pytest.mark.parametrize("thread", [OWNER_ROOT, OWNER_NEXT])
def test_owners_own_thread_and_its_successor_are_never_touched(ledger, thread):
    assert decide({"last_assistant_message": ASKING}, thread, ENFORCE_FROM) is None


def test_launched_leads_rotation_successor_is_checked(ledger):
    out = decide({"last_assistant_message": ASKING}, LEAD_NEXT, ENFORCE_FROM)

    assert out["decision"] == "block"


def test_broken_chain_lets_reply_through(ledger):
    data = json.loads((ledger / "ledger.json").read_text(encoding="utf-8"))
    data["conductors"]["sample"]["predecessor"] = "t3:nobody"
    (ledger / "ledger.json").write_text(json.dumps(data), encoding="utf-8")

    assert decide({"last_assistant_message": ASKING}, LEAD, ENFORCE_FROM) is None


def test_second_stop_after_a_block_passes(ledger):
    payload = {"last_assistant_message": ASKING, "stop_hook_active": True}

    assert decide(payload, LEAD, ENFORCE_FROM) is None


def test_lead_reply_read_from_transcript_when_message_absent(ledger, tmp_path):
    transcript = tmp_path / "t.jsonl"
    record = {"type": "assistant", "message": {"content": [{"type": "text", "text": ASKING}]}}
    transcript.write_text(json.dumps(record) + "\n", encoding="utf-8")

    out = decide({"transcript_path": str(transcript)}, LEAD, ENFORCE_FROM)

    assert out["decision"] == "block"


def test_adapter_runs_against_temp_ledger(ledger):
    env = dict(os.environ, T3CODE_THREAD_ID=LEAD, FLOWSTATE_DIR=str(ledger))
    payload = json.dumps({"last_assistant_message": ASKING})

    done = subprocess.run([sys.executable, str(ADAPTER)], input=payload, capture_output=True,
                          text=True, encoding="utf-8", env=env, timeout=30)

    assert done.returncode == 0, done.stderr
    assert "--question" in done.stdout


def test_portable_adapter_runs_against_temp_ledger(ledger):
    env = dict(os.environ, T3CODE_THREAD_ID=LEAD, FLOWSTATE_DIR=str(ledger))
    payload = json.dumps({"last_assistant_message": ASKING})

    done = subprocess.run([sys.executable, str(HERE / "lead_reply_guard.py")], input=payload,
                          capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)

    assert done.returncode == 0, done.stderr
    assert "--question" in done.stdout


def test_portable_adapter_exits_zero_when_import_fails(ledger, tmp_path):
    hooks = tmp_path / "copy" / "flowstate" / "hooks"
    hooks.mkdir(parents=True)
    adapter = hooks / "lead_reply_guard.py"
    shutil.copy(HERE / "lead_reply_guard.py", adapter)
    (hooks / "lead_reply.py").write_text("raise ImportError('boom')\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(T3CODE_THREAD_ID=LEAD, FLOWSTATE_DIR=str(ledger))

    done = subprocess.run([sys.executable, str(adapter)], input=json.dumps({"last_assistant_message": ASKING}),
                          capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)

    assert (done.returncode, done.stdout) == (0, "")
    assert "lead-reply-guard is off" in done.stderr


def test_unreadable_ledger_lets_reply_through(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path / "missing"))

    assert lead_reply.decide({"last_assistant_message": ASKING}, LEAD, ENFORCE_FROM) is None


@pytest.mark.parametrize("days_after,mode", [(-1, "warn"), (0, "block")])
def test_logs_only_the_last_200_characters_of_an_unparked_reply(ledger, warn_log, days_after, mode):
    tail = "x" * (200 - len(ASKING) - len("\n\n")) + "\n\n" + ASKING
    reply = "synthetic-secret" + tail
    decide({"last_assistant_message": reply}, LEAD, ENFORCE_FROM + timedelta(days=days_after))

    assert warn_log.exists(), "the hook did not create its warning log"
    event, = map(json.loads, warn_log.read_text(encoding="utf-8").splitlines())
    event.pop("ts")
    assert event == {"hook": "lead_reply", "mode": mode, "rule": "unparked_ask",
                     "session": LEAD, "excerpt": tail}


def test_allowed_lead_reply_does_not_log(ledger, warn_log):
    assert decide({"last_assistant_message": "Next I will run the tests."}, LEAD, ENFORCE_FROM) is None
    assert not warn_log.exists()


def test_copied_flowstate_skill_logs_without_shared_hooks(ledger, warn_log):
    skill = ledger / "skills" / "flowstate"
    shutil.copytree(HERE.parent, skill, ignore=shutil.ignore_patterns("__pycache__", "test_*", "tests"))
    adapter = skill / "hooks" / "lead_reply_guard.py"
    env = dict(os.environ, T3CODE_THREAD_ID=LEAD)
    payload = json.dumps({"last_assistant_message": ASKING})
    result = subprocess.run([sys.executable, "-I", str(adapter)], input=payload, capture_output=True,
                            text=True, encoding="utf-8", env=env, timeout=30)

    assert result.returncode == 0, result.stderr
    assert warn_log.exists(), "the copied skill did not create its warning log"
    assert json.loads(warn_log.read_text(encoding="utf-8"))["excerpt"] == ASKING


def test_adapter_decision_survives_an_unwritable_log(ledger, warn_log):
    env = dict(os.environ, T3CODE_THREAD_ID=LEAD)
    payload = json.dumps({"last_assistant_message": ASKING})
    command = [sys.executable, str(ADAPTER)]
    expected = subprocess.run(command, input=payload, capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)
    assert warn_log.is_file()
    assert "--question" in expected.stdout
    env["AGENT_HOOK_WARN_LOG"] = str(ledger)

    result = subprocess.run(command, input=payload, capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (0, expected.stdout, "")


NEXT_REPLY = "Review passed.\n\nNext: #711, I will start it now."
QUEUED = {"id": 711, "repo": "sample", "state": "queued", "title": "t"}
OPEN_ATTEMPT = {"a1": {"outcome": "open", "expected": {"scope": "sample"}}}


def set_board(ledger, items, attempts=None):
    path = ledger / "ledger.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(dict(data, items=items, attempts=attempts or {})), encoding="utf-8")


@pytest.mark.parametrize("days_after,key", [(-1, "systemMessage"), (0, "reason")])
def test_unstarted_next_action_with_nothing_active_warns_then_blocks(ledger, days_after, key):
    set_board(ledger, [QUEUED])

    out = decide({"last_assistant_message": NEXT_REPLY}, LEAD, ENFORCE_FROM + timedelta(days=days_after))

    assert "Start it now" in out[key]
    assert (out.get("decision") == "block") == (days_after >= 0)


@pytest.mark.parametrize("reply", [
    "Done.\n\nNext step: dispatch the builder.",
    "Done.\n\nReady to dispatch #711.",
    "Done.\n\nI will start #711 now.",
])
def test_unstarted_next_action_phrasings_are_caught(ledger, reply):
    set_board(ledger, [QUEUED])

    assert decide({"last_assistant_message": reply}, LEAD, ENFORCE_FROM)["decision"] == "block"


def test_open_attempt_for_the_scope_exempts_the_reply(ledger):
    set_board(ledger, [QUEUED], OPEN_ATTEMPT)

    assert decide({"last_assistant_message": NEXT_REPLY}, LEAD, ENFORCE_FROM) is None


def test_open_attempt_for_another_scope_does_not_exempt(ledger):
    set_board(ledger, [QUEUED], {"a1": {"outcome": "open", "expected": {"scope": "other"}}})

    assert decide({"last_assistant_message": NEXT_REPLY}, LEAD, ENFORCE_FROM)["decision"] == "block"


def test_parked_owner_ask_exempts_the_reply(ledger):
    set_board(ledger, [dict(QUEUED, priority=3)] + parked_items([498]))

    assert decide({"last_assistant_message": NEXT_REPLY}, LEAD, ENFORCE_FROM) is None


@pytest.mark.parametrize("wording", [
    "Hard block: the gate is red.", "Waiting on Owner for the token.", "Rotation handoff written.",
])
def test_reported_block_wait_or_rotation_handoff_exempts_the_reply(ledger, wording):
    set_board(ledger, [QUEUED])
    record_handoff(ledger, stamp(timedelta(minutes=-1)))

    assert decide({"last_assistant_message": f"{NEXT_REPLY}\n\n{wording}"}, LEAD, ENFORCE_FROM) is None


def test_queued_item_blocked_by_an_unmet_dependency_is_not_runnable(ledger):
    set_board(ledger, [dict(QUEUED, depends_on=[700]), dict(QUEUED, id=700, state="running")])

    assert decide({"last_assistant_message": NEXT_REPLY}, LEAD, ENFORCE_FROM) is None


def test_queued_item_blocked_by_an_unlanded_play_gate_is_not_runnable(ledger):
    gate = dict(QUEUED, id=700, state="needs-david", gate="play")
    set_board(ledger, [dict(QUEUED, depends_on=[700]), gate])

    assert decide({"last_assistant_message": NEXT_REPLY}, LEAD, ENFORCE_FROM) is None


def test_queued_item_whose_dependency_landed_is_runnable(ledger):
    set_board(ledger, [dict(QUEUED, depends_on=[700]), dict(QUEUED, id=700, state="landed")])

    assert decide({"last_assistant_message": NEXT_REPLY}, LEAD, ENFORCE_FROM)["decision"] == "block"


def test_next_task_promise_is_not_clear_housekeeping(ledger):
    set_board(ledger, [QUEUED])

    out = decide({"last_assistant_message": "Review passed.\n\nNext task: I will start #711."}, LEAD, ENFORCE_FROM)

    assert out["decision"] == "block"


def test_next_task_clear_notice_is_still_housekeeping(ledger):
    set_board(ledger, [QUEUED])
    reply = "Review passed.\n\nNext task: /clear first."

    assert decide({"last_assistant_message": reply}, LEAD, ENFORCE_FROM) is None


def test_rotating_a_domain_artifact_is_not_a_rotation_handoff(ledger):
    set_board(ledger, [QUEUED])

    out = decide({"last_assistant_message": "Done.\n\nNext: rotate the logs."}, LEAD, ENFORCE_FROM)

    assert out["decision"] == "block"


@pytest.mark.parametrize("wording", ["Rotating this lead now.", "Handoff to the successor.", "rotate-lead run."])
def test_lead_rotation_wording_still_exempts_the_reply(ledger, wording):
    set_board(ledger, [QUEUED])
    record_handoff(ledger, stamp(timedelta(minutes=-1)))

    assert decide({"last_assistant_message": f"{NEXT_REPLY}\n\n{wording}"}, LEAD, ENFORCE_FROM) is None


@pytest.mark.parametrize("wording", [
    "Context rotation checkpoint reached.", "Lead rotation is under way.", "In-place rotation done.",
    "The successor lead takes over.", "I am blocked on the owner.", "Blocked by Owner.",
    "Handing off the thread now.", "Session handoff written.",
])
def test_concrete_flowstate_wording_exempts_the_reply(ledger, wording):
    set_board(ledger, [QUEUED])
    record_handoff(ledger, stamp(timedelta(minutes=-1)))

    assert decide({"last_assistant_message": f"{NEXT_REPLY}\n\n{wording}"}, LEAD, ENFORCE_FROM) is None


@pytest.mark.parametrize("closing", [
    "Next: implement log rotation.",
    "Next: add key rotation to the vault.",
    "Next: fix the sprite rotation bug.",
    "Next: fix the block collision.",
    "Next: fix the blocked pipeline test.",
    "Next: write the handoff doc.",
    "Next: hand off the PR to review.",
    "Next: implement successor tracking.",
    "Next: none of the lanes are green, so fix the gate.",
    "Next: done with QA, then dispatch #711.",
])
def test_domain_noun_does_not_exempt_an_unstarted_next_action(ledger, closing):
    set_board(ledger, [QUEUED])

    out = decide({"last_assistant_message": f"Review passed.\n\n{closing}"}, LEAD, ENFORCE_FROM)

    assert out["decision"] == "block"


@pytest.mark.parametrize("closing", [
    "Next: no action needed.",
    "Next step: none.",
    "Next action: no further action.",
    "**Next:** nothing to do.",
    "Next: nothing left.",
    "Next: nothing runnable.",
    "Next: all done.",
    "Next: done.",
    "Next: no action needed - all lanes are green.",
])
def test_next_heading_that_says_there_is_nothing_to_do_passes(ledger, closing):
    set_board(ledger, [dict(QUEUED, priority=3)])

    assert decide({"last_assistant_message": f"Review passed.\n\n{closing}"}, LEAD, ENFORCE_FROM) is None


@pytest.mark.parametrize("thread", [COORDINATOR, OWNER_ROOT, STALE])
def test_unstarted_next_guard_ignores_non_lead_sessions(ledger, thread):
    set_board(ledger, [QUEUED])

    assert decide({"last_assistant_message": NEXT_REPLY}, thread, ENFORCE_FROM) is None


def test_board_with_nothing_queued_exempts_the_reply(ledger):
    set_board(ledger, [dict(QUEUED, state="landed")])

    assert decide({"last_assistant_message": NEXT_REPLY}, LEAD, ENFORCE_FROM) is None


def test_unstarted_next_block_is_logged_with_its_own_rule(ledger, warn_log):
    set_board(ledger, [QUEUED])
    decide({"last_assistant_message": NEXT_REPLY}, LEAD, ENFORCE_FROM)

    event, = map(json.loads, warn_log.read_text(encoding="utf-8").splitlines())
    assert (event["rule"], event["mode"]) == ("unstarted_next", "block")


def test_task_mentioning_session_handoff_is_not_exempted(ledger):
    set_board(ledger, [QUEUED])
    reply = "Review passed.\n\nNext: fix the session handoff bug."

    assert decide({"last_assistant_message": reply}, LEAD, ENFORCE_FROM)["decision"] == "block"


@pytest.mark.parametrize("reply", [
    "Next:",
    "Review passed.\n\nNext:",
    "Review passed.\n\n**Next:**",
    "I am not ready to dispatch.",
    "It isn't ready to start.",
    "We aren't ready to launch.",
    "I am not yet ready to dispatch.",
])
def test_bare_next_heading_and_negated_ready_do_not_trigger(ledger, reply):
    set_board(ledger, [dict(QUEUED, priority=3)])

    assert decide({"last_assistant_message": reply}, LEAD, ENFORCE_FROM) is None


def test_reported_external_blocker_exempts_reply(ledger):
    set_board(ledger, [QUEUED])
    reply = "Blocked on CI until the runner is back. Next: I will start #711 once it recovers."

    assert decide({"last_assistant_message": reply}, LEAD, ENFORCE_FROM) is None


def test_bare_blocked_without_concrete_reason_still_blocks(ledger):
    set_board(ledger, [QUEUED])
    reply = "Blocked. Next: I will start #711."

    assert decide({"last_assistant_message": reply}, LEAD, ENFORCE_FROM)["decision"] == "block"


IDLE_REPLY = "Landed #700 on main. All checks green."
QUEUED_P1 = {"id": 711, "repo": "sample", "state": "queued", "priority": 1, "title": "P1 task"}
QUEUED_P2 = {"id": 712, "repo": "sample", "state": "queued", "priority": 2, "title": "P2 task"}
QUEUED_P3 = {"id": 713, "repo": "sample", "state": "queued", "priority": 3, "title": "P3 task"}
QUEUED_NO_PRIORITY = {"id": 714, "repo": "sample", "state": "queued", "title": "Default P2 task"}
QUEUED_NONE_PRIORITY = {"id": 715, "repo": "sample", "state": "queued", "priority": None, "title": "None P2 task"}


@pytest.mark.parametrize("item", [QUEUED_P1, QUEUED_P2], ids=["p1", "p2"])
@pytest.mark.parametrize("days_after", [-1, 0])
def test_idle_reply_with_unblocked_queued_p1_or_p2_blocks_immediately(ledger, warn_log, item, days_after):
    set_board(ledger, [item])

    out = decide({"last_assistant_message": IDLE_REPLY}, LEAD, ENFORCE_FROM + timedelta(days=days_after))

    assert out is not None
    assert out.get("decision") == "block"
    assert f"#{item['id']}" in out["reason"]
    assert "self-pull" in out["reason"].lower()
    event, = map(json.loads, warn_log.read_text(encoding="utf-8").splitlines())
    assert (event["rule"], event["mode"]) == ("idle_with_queued", "block")


@pytest.mark.parametrize("item", [QUEUED_NO_PRIORITY, QUEUED_NONE_PRIORITY], ids=["omitted", "none"])
def test_idle_reply_treats_missing_or_none_priority_as_p2(ledger, item):
    set_board(ledger, [item, QUEUED_P1, QUEUED_P3])

    out = decide({"last_assistant_message": IDLE_REPLY}, LEAD, ENFORCE_FROM - timedelta(days=1))

    assert out is not None
    assert out.get("decision") == "block"
    assert f"#{QUEUED_P1['id']}" in out["reason"]
    assert f"#{item['id']}" in out["reason"]
    assert f"#{QUEUED_P3['id']}" not in out["reason"]


@pytest.mark.parametrize("item", [QUEUED_NO_PRIORITY, QUEUED_NONE_PRIORITY], ids=["omitted", "none"])
def test_idle_reply_blocks_on_solo_missing_or_none_priority_item(ledger, item):
    set_board(ledger, [item])

    out = decide({"last_assistant_message": IDLE_REPLY}, LEAD, ENFORCE_FROM - timedelta(days=1))

    assert out is not None
    assert out.get("decision") == "block"
    assert f"#{item['id']}" in out["reason"]


@pytest.mark.parametrize("reply", [
    "Landed #700. Waiting on the owner before pulling more work.",
    "Landed #700. Rotation handoff written to the successor.",
    "Landed #700. I'm blocked on Owner for the release call.",
])
def test_idle_reply_passes_when_blocked_waiting_on_owner_or_rotating(ledger, reply):
    set_board(ledger, [QUEUED_P1])
    record_handoff(ledger, stamp(timedelta(minutes=-1)))

    assert decide({"last_assistant_message": reply}, LEAD, ENFORCE_FROM) is None


# #1498: a hold comes from the ledger, never from the reply's words. Plush-world ended its turn
# "paused until the Codex reset" with a wake task set and ~10 queued P1/P2 items, and passed.
@pytest.mark.parametrize("reply", [
    "Landed #700. Scope is explicitly paused by the Coordinator.",
    "Landed #700. Remaining queue is on hold pending quota reset.",
    "Landed #700. Explicitly held until release verification completes.",
    "Paused until 11:15 PM Codex reset. Wake task set.",
    "Landed #700. Hit the rate limit; the queue is paused.",
    "Landed #700. Codex quota is spent, so the Lead is paused until the reset.",
], ids=["explicit-paused", "on-hold-quota", "explicit-held", "plush-world", "rate-limit", "quota"])
def test_idle_reply_with_hold_wording_but_no_ledger_hold_blocks(ledger, warn_log, reply):
    set_board(ledger, [QUEUED_P1, QUEUED_P2])

    out = decide({"last_assistant_message": reply}, LEAD, ENFORCE_FROM)

    assert out["decision"] == "block"
    for part in ("#711", "P1 task", "start #711 now", "blocked", "note"):
        assert part in out["reason"]
    event, = map(json.loads, warn_log.read_text(encoding="utf-8").splitlines())
    assert event["rule"] == "idle_with_queued"


def test_idle_block_names_top_items_with_titles_capped(ledger):
    many = [dict(QUEUED_P2, id=800 + n, title=f"task {n}") for n in range(lead_reply.MAX_REPORTED_ITEMS + 3)]
    set_board(ledger, [QUEUED_P1, *many])

    reason = decide({"last_assistant_message": IDLE_REPLY}, LEAD, ENFORCE_FROM)["reason"]

    listed = [f"#{i['id']}" for i in [QUEUED_P1, *many]]
    assert [token in reason for token in listed] == (
        [True] * lead_reply.MAX_REPORTED_ITEMS + [False] * (len(listed) - lead_reply.MAX_REPORTED_ITEMS))
    assert "P1 task" in reason


# Wake wording and parked asks are not running work: a wake task or an ask never exempts the Lead.
@pytest.mark.parametrize("reply", [
    "Wake task set for 11:15 PM. Nothing to do until then.",
    "Parked ask #498 for the Coordinator; waking me at the reset.",
])
def test_wake_or_parked_ask_wording_is_not_running_work(ledger, reply):
    set_board(ledger, [QUEUED_P1, *parked_items([498])])

    out = decide({"last_assistant_message": reply}, LEAD, ENFORCE_FROM)

    assert out is not None and out["decision"] == "block"


@pytest.mark.parametrize("board", [
    [dict(QUEUED_P1, state="blocked", note="Codex quota until 11:15 PM")],
    [dict(QUEUED_P1, held=True), dict(QUEUED_P2, paused=True)],
    [dict(QUEUED_P1, hold=True)],
    [dict(QUEUED_P1, depends_on=[705]), {"id": 705, "repo": "sample", "state": "needs-david", "title": "dep"}],
], ids=["blocked-state", "item-held-paused", "item-hold", "depends-on-open-item"])
def test_idle_reply_passes_when_ledger_holds_or_blocks_every_item(ledger, board):
    set_board(ledger, board)

    assert decide({"last_assistant_message": "Paused until the Codex reset."}, LEAD, ENFORCE_FROM) is None


def test_idle_reply_passes_when_no_unblocked_p1_or_p2_items_exist(ledger):
    set_board(ledger, [
        QUEUED_P3,
        dict(QUEUED_P1, id=720, depends_on=[700]),
        {"id": 700, "repo": "sample", "state": "blocked", "title": "dep"},
        dict(QUEUED_P2, id=721, paused=True),
    ])

    assert decide({"last_assistant_message": IDLE_REPLY}, LEAD, ENFORCE_FROM) is None


def test_idle_reply_passes_when_work_is_running_or_attempt_is_open(ledger):
    set_board(ledger, [QUEUED_P1, {"id": 705, "repo": "sample", "state": "running", "title": "active"}])
    assert decide({"last_assistant_message": IDLE_REPLY}, LEAD, ENFORCE_FROM) is None

    set_board(ledger, [QUEUED_P1], OPEN_ATTEMPT)
    assert decide({"last_assistant_message": IDLE_REPLY}, LEAD, ENFORCE_FROM) is None


def test_idle_reply_passes_when_conductor_entry_is_paused(ledger):
    path = ledger / "ledger.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["conductors"]["sample"]["paused"] = True
    data["items"] = [QUEUED_P1]
    path.write_text(json.dumps(data), encoding="utf-8")

    assert decide({"last_assistant_message": IDLE_REPLY}, LEAD, ENFORCE_FROM) is None


# A Lead that cannot launch its successor must tell the Coordinator with coordinator-report.
# Wording alone ("the Coordinator rotates this Lead") never exempts a reply (incident #1471).
INCIDENT_REPLY = "Landed #700.\n\nContext is past 165k; the Coordinator rotates this Lead using handoff-l144.md."


def record_handoff(ledger, recorded):
    """Add a terminal coordinator-report row, stamped `recorded`, to the sample scope's first item."""
    path = ledger / "ledger.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    row = {"text": "t", "next_action": "launch successor", "recorded": recorded, "status": "sent"}
    data["items"][0]["coordinator_handoffs"] = {"run-1": row}
    path.write_text(json.dumps(data), encoding="utf-8")


def stamp(delta):
    return (datetime.now(timezone.utc) + delta).isoformat(timespec="seconds").replace("+00:00", "Z")


@pytest.mark.parametrize("board", [[], [QUEUED], [QUEUED_P1]], ids=["empty", "queued", "p1"])
def test_rotation_wording_without_a_terminal_report_blocks_and_names_the_command(ledger, board):
    set_board(ledger, board)

    out = decide({"last_assistant_message": INCIDENT_REPLY}, LEAD, lead_reply.ROTATION_ENFORCE_FROM)

    assert out["decision"] == "block"
    assert all(part in out["reason"] for part in ("orchestrator-report", "--handoff", "--next-action"))


def test_rotation_wording_without_a_terminal_report_warns_before_its_enforce_date(ledger):
    set_board(ledger, [QUEUED])

    day = lead_reply.ROTATION_ENFORCE_FROM - timedelta(days=1)
    out = decide({"last_assistant_message": INCIDENT_REPLY}, LEAD, day)

    assert "decision" not in out
    assert "orchestrator-report" in out["systemMessage"]


@pytest.mark.parametrize("flag", ["held", "paused", "hold"])
def test_held_conductor_exempts_unreported_rotation_wording(ledger, flag):
    set_board(ledger, [QUEUED])
    path = ledger / "ledger.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["conductors"]["sample"][flag] = True
    path.write_text(json.dumps(data), encoding="utf-8")

    assert decide({"last_assistant_message": INCIDENT_REPLY}, LEAD, lead_reply.ROTATION_ENFORCE_FROM) is None


def test_unheld_conductor_still_blocks_unreported_rotation_wording(ledger):
    set_board(ledger, [QUEUED])

    out = decide({"last_assistant_message": INCIDENT_REPLY}, LEAD, lead_reply.ROTATION_ENFORCE_FROM)

    assert out["decision"] == "block"


def test_fresh_terminal_report_exempts_rotation_wording(ledger):
    set_board(ledger, [QUEUED])
    record_handoff(ledger, stamp(timedelta(minutes=-1)))

    assert decide({"last_assistant_message": INCIDENT_REPLY}, LEAD, lead_reply.ROTATION_ENFORCE_FROM) is None


def rotation_reply_about(item):
    return f"Landed #700.\n\nWorking on #{item}; the Coordinator rotates this Lead using handoff-l144.md."


def test_report_for_one_item_does_not_exempt_a_rotation_reply_about_another(ledger):
    set_board(ledger, [QUEUED, dict(QUEUED, id=712)])
    record_handoff(ledger, stamp(timedelta(minutes=-1)))

    out = decide({"last_assistant_message": rotation_reply_about(712)}, LEAD, lead_reply.ROTATION_ENFORCE_FROM)

    assert out["decision"] == "block"


def test_report_for_the_named_item_exempts_a_rotation_reply(ledger):
    set_board(ledger, [QUEUED, dict(QUEUED, id=712)])
    record_handoff(ledger, stamp(timedelta(minutes=-1)))

    assert decide({"last_assistant_message": rotation_reply_about(711)}, LEAD,
                  lead_reply.ROTATION_ENFORCE_FROM) is None


def test_old_terminal_report_does_not_exempt_rotation_wording(ledger):
    set_board(ledger, [QUEUED])
    record_handoff(ledger, stamp(timedelta(days=-2)))

    out = decide({"last_assistant_message": INCIDENT_REPLY}, LEAD, lead_reply.ROTATION_ENFORCE_FROM)

    assert out["decision"] == "block"


def test_recorded_successor_transfer_exempts_rotation_wording(ledger):
    set_board(ledger, [QUEUED])
    path = ledger / "ledger.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["lead_rotations"] = {"r1": {"scope": "sample", "old": f"t3:{LEAD}", "new": "t3:successor"}}
    path.write_text(json.dumps(data), encoding="utf-8")

    assert decide({"last_assistant_message": INCIDENT_REPLY}, LEAD, lead_reply.ROTATION_ENFORCE_FROM) is None


def test_another_leads_transfer_does_not_exempt_rotation_wording(ledger):
    set_board(ledger, [QUEUED])
    path = ledger / "ledger.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["lead_rotations"] = {"r1": {"scope": "other", "old": f"t3:{STALE}", "new": "t3:successor"}}
    path.write_text(json.dumps(data), encoding="utf-8")

    assert decide({"last_assistant_message": INCIDENT_REPLY}, LEAD, lead_reply.ROTATION_ENFORCE_FROM)["decision"] == "block"


@pytest.mark.parametrize("wording", ["Hard block: the gate is red.", "Waiting on Owner for the token."])
def test_hard_block_wording_still_exempts_without_a_terminal_report(ledger, wording):
    set_board(ledger, [QUEUED])

    assert decide({"last_assistant_message": f"{NEXT_REPLY}\n\n{wording}"}, LEAD, ENFORCE_FROM) is None


def test_rotation_wording_outside_the_closing_paragraphs_is_not_flagged(ledger):
    set_board(ledger, [])
    reply = "The Coordinator rotates this Lead later.\n\nOne.\n\nTwo.\n\nNext: no action needed."

    assert decide({"last_assistant_message": reply}, LEAD, lead_reply.ROTATION_ENFORCE_FROM) is None


def test_rotation_guard_ignores_non_lead_sessions(ledger):
    set_board(ledger, [QUEUED])

    assert decide({"last_assistant_message": INCIDENT_REPLY}, COORDINATOR, lead_reply.ROTATION_ENFORCE_FROM) is None


# #1485: a fresh parked ask must also have woken the live Coordinator (a coordinator-report
# handoff recorded at or after the ask), else the Lead ends idle and nobody answers.
PARKED_REPLY = f"Parked #498 for the Coordinator: {LOOKS_BASE}#498"


def park_ask(ledger, asked_at):
    path = ledger / "ledger.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["items"][0]["asked_at"] = asked_at
    path.write_text(json.dumps(data), encoding="utf-8")


def test_fresh_ask_without_a_coordinator_wake_blocks_and_names_the_command(ledger):
    park_ask(ledger, stamp(timedelta(minutes=-1)))

    out = decide({"last_assistant_message": PARKED_REPLY}, LEAD, ENFORCE_FROM)

    assert out["decision"] == "block"
    assert all(part in out["reason"] for part in ("#498", "orchestrator-report 498", "--handoff", "--next-action"))


def test_handoff_recorded_after_the_ask_exempts_it(ledger):
    park_ask(ledger, stamp(timedelta(minutes=-2)))
    record_handoff(ledger, stamp(timedelta(minutes=-1)))

    assert decide({"last_assistant_message": PARKED_REPLY}, LEAD, ENFORCE_FROM) is None


def test_handoff_recorded_before_the_ask_does_not_exempt_it(ledger):
    park_ask(ledger, stamp(timedelta(minutes=-1)))
    record_handoff(ledger, stamp(timedelta(minutes=-2)))

    assert decide({"last_assistant_message": PARKED_REPLY}, LEAD, ENFORCE_FROM)["decision"] == "block"


def test_old_ask_is_not_enforced(ledger):
    park_ask(ledger, stamp(timedelta(hours=-2)))

    assert decide({"last_assistant_message": PARKED_REPLY}, LEAD, ENFORCE_FROM) is None


def test_unwoken_ask_block_is_logged_with_its_own_rule(ledger, warn_log):
    park_ask(ledger, stamp(timedelta(minutes=-1)))

    decide({"last_assistant_message": PARKED_REPLY}, LEAD, ENFORCE_FROM)

    assert json.loads(warn_log.read_text(encoding="utf-8").splitlines()[-1])["rule"] == "ask_not_woken"


def test_orchestrator_and_coordinator_patterns_match():
    assert lead_reply.ROTATING.search("the Orchestrator rotates this Lead")
    assert lead_reply.ROTATING.search("the Coordinator rotates this Lead")
    assert lead_reply.WAITING_ON.search("Waiting on the Orchestrator.")
    assert lead_reply.WAITING_ON.search("Waiting on the Coordinator.")
