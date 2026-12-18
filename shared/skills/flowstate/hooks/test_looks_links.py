"""#1499: replies naming an open ask carry its looks link. Run: python -m pytest shared/skills/flowstate/hooks/test_looks_links.py -q"""
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from flowstate.hooks.lead_reply import decide  # noqa: E402
from flowstate.scripts.flowstate_core.looks_links import looks_base, unlinked_reason  # noqa: E402

BASE = "https://host.example\x2ets.net/looks/"
LEAD, COORDINATOR, WORKER = "lead-1", "coord-1", "thread:delegated-task:lead-1"
TODAY = date(2026, 12, 10)


def link(n):
    return f"{BASE}#{n}"


def item(n, state="needs-david", question="Which?", answer=""):
    return {"id": n, "repo": "r", "title": "t", "state": state, "question": question, "answer": answer}


ITEMS = [item(12), item(13), item(14, state="landed"), item(15, answer="yes"), item(16, question="")]


@pytest.mark.parametrize("reply,expected", [
    (f"Ask #12 waits: {link(12)}", None),
    ("Ask #12 waits.", f"#12 {link(12)}"),
    (f"Asks #12 and #13: {link(12)}", f"#13 {link(13)}"),
    ("Asks #13 and #12.", f"#12 {link(12)}\n#13 {link(13)}"),
    ("#14 landed, #15 answered, #16 has no question.", None),
    ("No numbers here.", None),
    (f"Ask #12 waits: {link(123)}", f"#12 {link(12)}"),
    (f"Ask #12 waits: {link(12)}9", f"#12 {link(12)}"),
    ("Ask `12` waits, see `#12`.", f"#12 {link(12)}"),
    (f"Ask #12 waits: {BASE.rstrip('/')}#12", f"#12 {link(12)}"),
    ("Ask 12 waits on you.", f"#12 {link(12)}"),
    ("- 12", f"#12 {link(12)}"),
    ("| 12 | which |", f"#12 {link(12)}"),
    ("Ask `12` waits.", f"#12 {link(12)}"),
    (f"Ask 12 waits: {link(12)}", None),
    ("Version 3.12 shipped.", None),
], ids=["linked", "unlinked", "two-asks-one-link", "two-missing-sorted", "closed-items", "no-number",
        "other-number-link", "longer-number-link", "code-span-counts", "link-without-slash",
        "bare-number-sentence", "bare-number-list", "bare-number-table", "bare-number-code-span",
        "bare-number-linked", "decimal-fraction-not-a-name"])
def test_reply_needs_the_link_of_each_open_ask_it_names(reply, expected):
    reason = unlinked_reason(reply, ITEMS, BASE)

    if expected is None:
        assert reason is None
    else:
        assert expected in reason
        assert reason.count("https://") == expected.count("https://")


def test_unset_base_blocks_and_names_the_fix():
    reason = unlinked_reason("Ask #12 waits.", ITEMS, "")

    assert "#12" in reason
    assert "link_url" in reason and "~/.flowstate/config.json" in reason


def test_unset_base_with_no_open_ask_passes():
    assert unlinked_reason("#14 landed.", ITEMS, "") is None


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    seen = datetime.now(timezone.utc).isoformat()
    home = tmp_path / "home"
    (home / ".flowstate").mkdir(parents=True)
    (home / ".flowstate" / "config.json").write_text(json.dumps({"link_url": BASE}), encoding="utf-8")
    for var in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(var, str(home))
    (tmp_path / "ledger.json").write_text(json.dumps({
        "conductors": {"sample": {"session": f"t3:{LEAD}", "predecessor": f"t3:{COORDINATOR}", "seen": seen}},
        "coordinators": {f"t3:{COORDINATOR}": {"session": f"t3:{COORDINATOR}", "seen": seen, "root": "--david"[2:]}},
        "settled": {},
        "items": [dict(i, repo="sample") for i in ITEMS],
    }), encoding="utf-8")
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    monkeypatch.setenv("AGENT_HOOK_WARN_LOG", str(tmp_path / "warns.jsonl"))
    return home


@pytest.mark.parametrize("thread,blocked", [(COORDINATOR, True), (LEAD, True), (WORKER, False), ("unknown", False)],
                         ids=["coordinator", "lead", "worker", "unregistered"])
def test_roles_checked_for_the_link(ledger, thread, blocked):
    out = decide({"last_assistant_message": "Ask #12 is open."}, thread, TODAY)

    assert (out is not None and out.get("decision") == "block") == blocked
    if blocked:
        assert link(12) in out["reason"]


@pytest.mark.parametrize("thread", [COORDINATOR, LEAD])
def test_linked_reply_passes(ledger, thread):
    assert decide({"last_assistant_message": f"Ask #12 is open: {link(12)}"}, thread, TODAY) is None


def test_second_stop_after_a_block_passes(ledger):
    payload = {"last_assistant_message": "Ask #12 is open.", "stop_hook_active": True}

    assert decide(payload, COORDINATOR, TODAY) is None


def test_coordinator_is_checked_for_the_link_only(ledger):
    assert decide({"last_assistant_message": "Want me to queue #99 next?"}, COORDINATOR, TODAY) is None


def test_hook_with_no_config_blocks_and_names_the_fix(ledger):
    (ledger / ".flowstate" / "config.json").unlink()

    out = decide({"last_assistant_message": "Ask #12 is open."}, COORDINATOR, TODAY)

    assert out["decision"] == "block" and "link_url" in out["reason"]


@pytest.mark.parametrize("config,expected", [
    ({"link_url": "https://a/looks/", "looks_url": "http://b/looks/"}, "https://a/looks/"),
    ({"looks_url": "http://b/looks/"}, "http://b/looks/"),
    ({"link_url": " ", "looks_url": "http://b/looks/"}, "http://b/looks/"),
    ({}, ""),
], ids=["link-url-first", "looks-url-fallback", "blank-link-url", "unset"])
def test_base_reads_link_url_then_looks_url(tmp_path, config, expected):
    (tmp_path / ".flowstate").mkdir()
    (tmp_path / ".flowstate" / "config.json").write_text(json.dumps(config), encoding="utf-8")

    assert looks_base(tmp_path) == expected


def test_unreadable_config_reads_as_unset(tmp_path):
    (tmp_path / ".flowstate").mkdir()
    (tmp_path / ".flowstate" / "config.json").write_text("{not json", encoding="utf-8")

    assert looks_base(tmp_path) == ""
