"""Tests for looks_status.py, the Status view's data: GET /__looks/status.

Run: python -m pytest scripts/test_looks_status.py
Every test uses a temp AGENT_CONDUCTOR_DIR and a temp HOME; the real ledger and transcripts are never read.
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import test_looks_api as api_tests
from looks_browser_fixture import FIXTURE_ORIGIN, fixture_page, launch_fixture_browser, serve_assets
from test_looks_api import call, put, server  # noqa: F401  (server is a fixture)

sys.path.insert(0, api_tests.HERE)
import looks_api  # noqa: E402
import looks_status  # noqa: E402
import check_looks_status  # noqa: E402
from devserver import CODE_FILES  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc)


def stamp(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).isoformat(timespec="seconds").replace("+00:00", "Z")


def item(item_id, repo, state, **over):
    base = api_tests.item(item_id, repo=repo, state=state, started=stamp(10), updated=stamp(1), question="")
    base.update(over)
    return base


@pytest.fixture()
def profile(tmp_path, monkeypatch):
    """Path.home() is tmp_path on every OS, so the observer reads transcripts from there."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))


@pytest.fixture()
def home(tmp_path, monkeypatch, profile):
    """test_looks_api's fake HOME with one project `game` declaring scopes brawl and valley."""
    (tmp_path / "Projects").mkdir()
    (tmp_path / "Github").mkdir()
    (tmp_path / "store").mkdir()
    monkeypatch.setenv("AGENT_CONDUCTOR_DIR", str(tmp_path / "store"))
    monkeypatch.setattr(looks_api, "HOME_DIR", str(tmp_path))
    root = tmp_path / "Github" / "game"
    root.mkdir()
    (root / "flowstate.json").write_text(json.dumps({"scopes": {"brawl": {"title": "Brawl, arena"}, "valley": {}}}),
                                         encoding="utf-8")
    return tmp_path


def keys_of(payload, project="game"):
    return {block["key"]: block for p in payload["projects"] if p["project"] == project for block in p["keys"]}


@pytest.fixture()
def packaged_devserver(home, monkeypatch):
    repo = Path(__file__).resolve().parents[1]
    package = home / ".agents" / "devserver"
    package.mkdir(parents=True)
    for name in CODE_FILES:
        shutil.copy2(repo / "scripts" / name, package / name)
    job = home / ".agent-config-code"
    (job / "scripts").mkdir(parents=True)
    shutil.copy2(repo / "scripts" / "conductor-ledger.py", job / "scripts")
    skill = Path("shared/skills/flowstate/scripts")
    shutil.copytree(repo / skill, job / skill, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setenv("FLOWSTATE_DIR", str(home / "store"))
    return package


def test_AC_1282_1_packaged_status_uses_the_job_ledger(home, packaged_devserver):
    summary = {"question": "Ship Status?"}
    put(home, [item(48, "game", "needs-david", question="Private question", status_summary=summary)])
    script = """
import json, sys
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
import looks_api
looks_api.send_json = lambda handler, code, payload: print(json.dumps([code, payload["decisions"]]))
looks_api.handle(SimpleNamespace(path="/__looks/status", headers={"Host": "localhost"}), "GET")
"""
    result = subprocess.run([sys.executable, "-I", "-c", script, str(packaged_devserver)],
                            capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [200, [{"id": 48, "question": "Ship Status?"}]]


# --- per-key blocks ----------------------------------------------------------------------------


@pytest.mark.parametrize("summary", [None, "legacy", {}, {"question": "   "}, {"question": ["invalid"]}])
def test_AC_1282_1_unusable_summary_shows_only_the_decision_id(home, summary):
    private = "Keep input/output aligned with receipts/Owner + Partner.xlsx?"
    put(home, [item(48, "game", "needs-david", title=private, question=private,
                    note=f"Cost: {private}", status_summary=summary)])
    payload = looks_status.build_status(NOW)
    assert payload["decisions"] == [{"id": 48, "question": "Decision #48"}]
    assert keys_of(payload)["game"]["next_ask"] == {
        "id": 48, "title": "Decision #48", "waiting": 1, "href": "#48",
    }
    assert looks_api.build_payload(NOW)["open"][0]["question"] == private


def test_AC_1282_1_authored_summary_controls_both_status_links_and_impact(home):
    summary = dict(question="Ship the input/output checks?", why="Unblocks Node.js review", cost="One day")
    put(home, [item(48, "game", "needs-david", title="Private records (Final).pdf", question="See private data?",
                    note="Cost: Private Returns.xlsx", status_summary=summary)])
    payload = looks_status.build_status(NOW)
    assert payload["decisions"] == [{"id": 48, "question": "Ship the input/output checks?",
                                    "impact": ["Unblocks Node.js review", "One day"]}]
    assert keys_of(payload)["game"]["next_ask"]["title"] == "Ship the input/output checks?"


def test_AC_1282_1_owner_decisions_follow_questions_order_and_show_only_visible_impact(home):
    put(home, [
        item(31, "valley", "needs-david", question="Start now?", note="Cost: ~/private/file.md"),
        item(48, "brawl", "needs-david", question="Ship the preview?", updated=stamp(8),
             note="Evidence: private discussion\nCost: Two days\nWhy: Unblocks art in ~/private/file.md",
             status_summary=dict(question="Ship the preview?", why="Unblocks art", cost="One day")),
        item(19, "game", "running", note="Why: Ask the owner"),
        item(20, "game", "needs-david", question="Answered?", answer="yes"),
    ])
    assert looks_status.build_status(NOW)["decisions"] == [
        {"id": 48, "question": "Ship the preview?", "impact": ["Unblocks art", "One day"]},
        {"id": 31, "question": "Decision #31"},
    ]


def test_AC_1282_1_only_answered_or_agent_work_shows_empty_state(home, page):
    from playwright.sync_api import expect
    put(home, [item(8, "game", "needs-david", answer="yes"), item(9, "game", "running")])
    page.route(FIXTURE_ORIGIN + "/__looks/status", lambda r: r.fulfill(json=looks_status.build_status(NOW)))
    page.get_by_role("button", name="Status").click()
    expect(page.get_by_text("No decisions waiting", exact=True)).to_be_visible()


def test_AC_1282_3_next_ask_fallback_opens_the_exact_legacy_question(home, page):
    from playwright.sync_api import expect
    question = "Keep the details from Owner Payroll (Final).xlsx?"
    put(home, [item(48, "brawl", "needs-david", title="Legacy decision", question=question)])
    page.route(FIXTURE_ORIGIN + "/__looks/status", lambda r: r.fulfill(json=looks_status.build_status(NOW)))
    page.route(FIXTURE_ORIGIN + "/__looks/api", lambda r: r.fulfill(json=looks_api.build_payload(NOW)))
    page.get_by_role("button", name="Status").click()
    next_ask = page.locator('[data-key="brawl"]').get_by_role("link", name="Decision #48")
    expect(next_ask).to_have_attribute("href", "#48")
    next_ask.press("Enter")
    expect(page.get_by_role("heading", name="Legacy decision")).to_be_visible()
    expect(page.get_by_text(question, exact=True)).to_be_visible()


@pytest.mark.parametrize("width,height", [(390, 844), (1500, 920)])
def test_AC_1282_3_status_keyboard_opens_matching_card(home, page, width, height, tmp_path):  # shape: allow responsive journey
    from playwright.sync_api import expect
    original = item(31, "game", "needs-david", question="Start now?")
    put(home, [original])
    page.route(FIXTURE_ORIGIN + "/__looks/status", lambda r: r.fulfill(json=looks_status.build_status(NOW)))
    page.route(FIXTURE_ORIGIN + "/__looks/api", lambda r: r.fulfill(json=looks_api.build_payload(NOW)))
    page.set_viewport_size({"width": width, "height": height})
    page.goto(FIXTURE_ORIGIN + "/flowstate/index.html?visit#31")
    expect(page.get_by_role("heading", name="t31")).to_be_visible()
    put(home, [original, item(48, "game", "needs-david", title="Preview release", question="Ship the preview?",
                              updated=stamp(8), status_summary=dict(question="Ship the preview?", why="Unblocks art"))])
    page.get_by_role("button", name="Status").click()
    region = page.get_by_role("region", name="Owner decisions")
    expect(region.get_by_role("heading", name="Owner decisions")).to_be_visible()
    expect(region.get_by_text("Unblocks art")).to_be_visible()
    evidence = page.get_by_role("link", name="Historical frozen-test review")
    expect(evidence).to_be_visible()
    expect(evidence).to_have_attribute("href", "https://github.com/cylentd/flowstate/tree/main/examples/monitoring")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.keyboard.press("Tab")
    expect(region.get_by_role("link", name="Ship the preview?")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.get_by_role("heading", name="Preview release")).to_be_visible()
    assert page.url.endswith("/48") or page.url.endswith("#48")
    expect(page.locator("#focus")).to_be_focused()
    page.screenshot(path=tmp_path / f"1282-questions-{width}x{height}.png")
    page.get_by_role("button", name="Status").click()
    expect(region.get_by_role("link", name="Ship the preview?")).to_be_visible()


@pytest.fixture
def new_status_decision(page, home):  # shape: allow the original Questions load and delayed ledger update
    from playwright.sync_api import expect
    page.route(FIXTURE_ORIGIN + "/__looks/status", lambda r: r.fulfill(json=looks_status.build_status(NOW)))
    original = item(7, "game", "needs-david", title="Original ask", question="Start now?")
    put(home, [original])
    page.route(FIXTURE_ORIGIN + "/__looks/api", lambda r: r.fulfill(json=looks_api.build_payload(NOW)))
    page.goto(FIXTURE_ORIGIN + "/flowstate/index.html?visit#7")
    expect(page.get_by_role("heading", name="Original ask")).to_be_visible()
    put(home, [original, item(48, "game", "needs-david", title="Preview release", question="Ship the preview?",
                              status_summary=dict(question="Ship the preview?"))])
    page.get_by_role("button", name="Status").click()
    link = page.get_by_role("region", name="Owner decisions").get_by_role("link", name="Ship the preview?")
    expect(link).to_be_visible()
    return original, link


@pytest.mark.parametrize("failure,message", [
    (False, "#48 is no longer waiting"),
    (True, "Can't check decision #48. Trying again in a minute."),
])
def test_AC_1282_3_unavailable_selection_reports_own_outcome(page, home, new_status_decision, failure, message):
    from playwright.sync_api import expect
    original, link = new_status_decision
    put(home, [original])
    if failure:
        page.route(FIXTURE_ORIGIN + "/__looks/api", lambda r: r.abort())
    link.click()
    expect(page.locator("#focus")).to_have_text(message)
    expect(page.locator("#focus")).to_be_focused()
    assert page.url.endswith("#48")


def test_AC_1282_3_stale_poll_cannot_replace_selection(page, new_status_decision):
    from playwright.sync_api import expect
    _, link = new_status_decision
    api = FIXTURE_ORIGIN + "/__looks/api"
    stale = []
    page.route(api, lambda route: stale.append(route), times=1)
    with page.expect_request(api):
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    link.click()
    expect(page.get_by_role("heading", name="Preview release")).to_be_visible()
    with page.expect_request_finished(lambda request: request.url == api):
        stale[0].fulfill(json=QUESTIONS)
    expect(page.get_by_role("heading", name="Preview release")).to_be_visible()


def test_every_key_of_a_project_gets_a_block_in_scope_order_with_its_lead_state(home):
    put(home, [item(1, "brawl", "running")], {"game": {"session": "s1", "seen": stamp(1)},
                                              "brawl": {"session": "s2", "seen": stamp(30)}})
    payload = looks_status.build_status(NOW)
    project = payload["projects"][0]
    assert project["project"] == "game"
    assert [b["key"] for b in project["keys"]] == ["game", "brawl", "valley"]
    assert [b["lead"]["state"] for b in project["keys"]] == ["live", "stale", "none"]
    assert [b["name"] for b in project["keys"]] == ["Game", "Brawl", "Valley"]


def test_running_and_blocked_items_carry_their_state_and_a_blocked_one_its_blocker(home):
    put(home, [
        item(2, "brawl", "blocked", title="Water", note="Water\nWaiting on the art pass. Then retry."),
        item(1, "brawl", "running", title="Arena lights"),
        item(3, "brawl", "queued"), item(4, "brawl", "landed"), item(5, "brawl", "dropped"),
    ])
    running = keys_of(looks_status.build_status(NOW))["brawl"]["running"]
    assert [(r["title"], r["state"], r["blocker"]) for r in running] == [
        ("Arena lights", "running", ""), ("Water", "blocked", "Waiting on the art pass.")]


def test_a_running_item_untouched_past_the_observers_stale_hours_is_marked_stale(home):
    hours = looks_status.po_observe().STALE_HOURS
    put(home, [item(1, "game", "running", updated=stamp(hours + 1)), item(2, "game", "running", updated=stamp(0))])
    running = keys_of(looks_status.build_status(NOW))["game"]["running"]
    assert [(r["id"], r["stale"]) for r in running] == [(1, True), (2, False)]


def test_the_next_ask_is_the_keys_first_open_question_in_page_order(home):
    put(home, [
        item(1, "valley", "needs-david", title="newer", question="Pick?", updated=stamp(1)),
        item(2, "valley", "needs-david", title="older private title", question="Ship?", updated=stamp(5),
             status_summary=dict(question="older")),
        item(3, "valley", "queued", title="answered", question="Done?", answer="a", answered_at=stamp(2)),
    ])
    blocks = keys_of(looks_status.build_status(NOW))
    assert blocks["valley"]["next_ask"] == {"id": 2, "title": "older", "waiting": 2, "href": "#2"}
    assert blocks["brawl"]["next_ask"] is None


def test_flags_are_context_over_the_limit_stale_items_and_idle(home):
    limit = looks_status.po_observe().CONTEXT_LIMIT
    transcripts = looks_status.observer_sources().project_dir(home / "Github" / "game")
    transcripts.mkdir(parents=True)
    turn = {"type": "assistant", "message": {"id": "m1", "model": "claude-x", "usage": {"input_tokens": limit + 1},
            "content": [{"type": "tool_use", "id": "t1", "name": "Bash",
                         "input": {"command": "python flowstate.py list --repo brawl"}}]}}
    (transcripts / "s.jsonl").write_text(json.dumps(turn), encoding="utf-8")
    os.utime(transcripts / "s.jsonl", (NOW.timestamp(), NOW.timestamp()))
    put(home, [item(1, "brawl", "running", updated=stamp(looks_status.po_observe().STALE_HOURS + 1)),
               item(2, "brawl", "needs-david", question="Q?")])
    blocks = keys_of(looks_status.build_status(NOW))
    assert blocks["brawl"]["flags"] == ["Context 150k", "1 stale", "Idle"]
    assert blocks["valley"]["flags"] == []


def test_a_flag_po_observe_adds_reaches_the_status_payload(home, monkeypatch):
    monkeypatch.setattr(looks_status.po_observe(), "flags_for_key", lambda key, row, context, workers: ["new kind"])
    put(home, [item(1, "brawl", "running")])
    assert keys_of(looks_status.build_status(NOW))["brawl"]["flags"] == ["New kind"]


def test_a_key_that_is_a_path_is_named_by_its_last_folder(home):
    put(home, [], {(home / "Comfy" / "Story_Studio").as_posix(): {"session": "s1", "seen": stamp(1)}})
    project = looks_status.build_status(NOW)["projects"][0]
    assert (project["project"], project["keys"][0]["name"]) == ("Story_Studio", "Story_Studio")


def test_story_studio_scopes_have_distinct_names_and_keep_their_work(home):
    path_key = (home / "Comfy" / "story_studio").as_posix()
    Path(path_key).mkdir(parents=True)
    put(home, [item(1, "story_studio", "running"), item(2, path_key, "running")])
    blocks = keys_of(looks_status.build_status(NOW), "story_studio")
    assert {k: (b["name"], [r["id"] for r in b["running"]]) for k, b in blocks.items()} == {
        "story_studio": ("Story_Studio", [1]), path_key: ("Comfy/Story_Studio", [2]),
    }


@pytest.fixture()
def t3_models(home):
    path = home / ".t3" / "userdata" / "statev2.sqlite"
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE orchestration_v2_projection_threads (thread_id, active_provider_thread_id);
            INSERT INTO orchestration_v2_projection_threads VALUES ('mcp:lead', 'active');
            CREATE TABLE orchestration_v2_projection_provider_turns
                (thread_id, provider_thread_id, status, started_at, ordinal, payload_json);
            INSERT INTO orchestration_v2_projection_provider_turns VALUES
                ('mcp:lead', 'active', 'completed', '2026-12-03T10:00:00Z', 1, '{"model":"gpt-6.2-sol"}'),
                ('mcp:lead', 'active', 'completed', '2026-12-03T10:30:00Z', 2, '{"model":"gpt-6.2-astra"}'),
                ('mcp:lead', 'active', 'running', '2026-12-03T11:00:00Z', 3, '{"model":"gpt-6.2-sol"}'),
                ('mcp:lead', 'worker', 'completed', '2026-12-03T11:30:00Z', 4, '{"model":"claude-sonnet-4-6"}');
        """)
    db.close()


def test_lead_model_comes_from_its_latest_completed_active_provider_turn(home, t3_models):
    put(home, [], {"game": {"session": "Lead t3:mcp:lead", "seen": stamp(1)},
                   "brawl": {"session": "t3:mcp:other", "seen": stamp(30)}})
    blocks = keys_of(looks_status.build_status(NOW))
    assert blocks["game"]["lead"] == {"state": "live", "seen_hours": 1.0, "model": "gpt-6.2-astra"}
    assert blocks["brawl"]["lead"] == {"state": "stale", "seen_hours": 30.0, "model": None}
    assert blocks["valley"]["lead"] == {"state": "none", "seen_hours": None, "model": None}


@pytest.mark.parametrize("payload", [{}, {"model": 42}, {"model": ""}], ids=["missing", "numeric", "empty"])
def test_latest_completed_turn_with_unusable_model_does_not_fall_back(home, t3_models, payload):
    with sqlite3.connect(home / ".t3" / "userdata" / "statev2.sqlite") as db:
        db.execute("INSERT INTO orchestration_v2_projection_provider_turns VALUES (?, ?, ?, ?, ?, ?)",
                   ("mcp:lead", "active", "completed", stamp(0), 5, json.dumps(payload)))
    db.close()
    put(home, [], {"game": {"session": "t3:mcp:lead", "seen": stamp(1)}})
    assert keys_of(looks_status.build_status(NOW))["game"]["lead"]["model"] is None


def test_registration_without_a_readable_t3_model_keeps_the_lead_state(home):
    put(home, [], {"game": {"session": "t3:mcp:lead", "seen": stamp(1)}})
    assert keys_of(looks_status.build_status(NOW))["game"]["lead"] == {
        "state": "live", "seen_hours": 1.0, "model": None,
    }


@pytest.mark.parametrize("item_id, reason, refs", [
    (632, "Integrated 9b2b8b9f over 1c910197.", ("9b2b8b9f", "1c910197")),
    (1140, "Lead#112 19:21Z: C round 7 (1140-c-b7, accepted) on 4f82b0d68, edits UNCOMMITTED in "
           "C:/Work/.t3/worktrees/demo-app/t3-fffa0e36-a77f9193a50deea3 "
           "(branch fix-1140-c-creation-scripts-5; report .../captures/demo-app/1140-c/report-c7.txt).",
           ("4f82b0d68", "t3-fffa0e36-a77f9193a50deea3", "report-c7.txt")),
])
def test_blocker_keeps_named_references_when_shortening_loses_its_reason(item_id, reason, refs):
    shown = looks_status.blocker_of(item(item_id, "game", "blocked", note=reason))
    assert shown.endswith("(" + ", ".join(refs) + ")")
    assert ("UNCOMMITTED" if item_id == 1140 else "Integrated") in shown
    assert "/" not in shown


@pytest.mark.parametrize("location", [
    r"C:\Users\Synth Person\private\clientA",
    "git@host.invalid:synth/private-repo.git",
    "https://user:password@private.invalid/run?token=SYNTH_SECRET#fragment",
    "C:/Users/Synthetic/private/clientA/worktree",
    r'"C:\Users\Synthetic Person\private\clientA\worktree"',
    "/home/synthetic/private/clientA/worktree",
])
def test_blocker_redacts_private_locations_but_keeps_actionable_references(location):
    reason = (f"Integrated 9b2b8b9f over 1c910197 via {location} in "
              "C:/Work/.t3/worktrees/game/t3-fffa0e36-a77f9193a50deea3 "
              "(report .../captures/game/report-c7.txt).")
    shown = looks_status.blocker_of(item(632, "game", "blocked", note=reason))
    assert shown == "Integrated (9b2b8b9f, 1c910197, t3-fffa0e36-a77f9193a50deea3, report-c7.txt)"


@pytest.mark.parametrize("note, expected", [
    ("Push to ssh://example.invalid/repo failed.", "Push failed."),
    ("Push to git@host.invalid:private/repo failed.", "Push failed."),
    ("Pick A / B before merge.", "Pick A / B before merge."),
    ("Tests pass on 1000000 rows.", "Tests pass on 1000000 rows."),
    ("Use 20261203 for the defaced sample.", "Use 20261203 for the defaced sample."),
])
def test_blocker_preserves_readable_prose(note, expected):
    assert looks_status.blocker_of(item(632, "game", "blocked", note=note)) == expected


def test_blocker_redacts_spaced_drive_path_with_double_forward_slash():
    note = "Push failed via C://Users/Synth Person/private checkout."
    assert looks_status.blocker_of(item(632, "game", "blocked", note=note)) == "Push failed"


@pytest.mark.parametrize("pattern, expected", [
    ("Integrated {long_ref} over a1b2c3d.", "Integrated. (a1b2c3d)"),
    ("Rebased a1b2c3d onto {long_ref}.", "Rebased. (a1b2c3d)"),
])
def test_blocker_keeps_short_revision_when_other_revision_is_long(pattern, expected):
    note = pattern.format(long_ref="0123456789abcdef" * 2)
    assert looks_status.blocker_of(item(632, "game", "blocked", note=note)) == expected


@pytest.mark.parametrize("token", ["0123456789abcdef" * 2, "89ABCDEF01234567" * 4])
@pytest.mark.parametrize("label", ["Token", "Commit"])
def test_long_hex_and_its_prefix_stay_out_of_blocker_even_in_commit_context(token, label):
    note = f"{label} {token} rejected, commit a1b2c3d accepted."
    shown = looks_status.blocker_of(item(632, "game", "blocked", note=note))
    assert token[:7].casefold() not in shown.casefold()
    assert shown.endswith("(a1b2c3d)")


def test_short_hex_outside_commit_context_is_not_displayed():
    note = "Token d4e5f6a rejected, commit 9b2b8b9f accepted."
    shown = looks_status.blocker_of(item(632, "game", "blocked", note=note))
    assert "d4e5f6a" not in shown
    assert shown.endswith("(9b2b8b9f)")


@pytest.mark.parametrize("note, expected", [
    ("Push to `https://h.invalid/r` failed.", "Push failed."),
    ("Push to <https://h.invalid/r> failed.", "Push failed."),
    ("Push url=https://h.invalid/r failed.", "Push failed."),
    ("Push to [repo](https://h.invalid/r) failed.", "Push failed."),
    (f"Digest `{'0123456789abcdef' * 2 + '01234567'}` mismatched.", "Digest mismatched."),
    (f"key:{'0123456789abcdef' * 2 + '01234567'} mismatched.", "mismatched."),
    (f"Token={'0123456789abcdef' * 2 + '01234567'} leaked, commit a1b2c3d ok.", "leaked, commit ok. (a1b2c3d)"),
    (f"Landed sha256:{'89abcdef01234567' * 4} ok.", "Landed ok."),
])
def test_blocker_removes_attached_urls_and_long_hex_without_leaving_placeholders(note, expected):
    shown = looks_status.blocker_of(item(632, "game", "blocked", note=note))
    assert "location.txt" not in shown
    assert "\x00" not in shown
    assert shown == expected


@pytest.mark.parametrize("past_quiet_hours, quiet", [(1, True), (-1, False)])
def test_a_key_whose_lead_is_stale_past_the_quiet_days_is_marked_quiet(home, past_quiet_hours, quiet):
    put(home, [], {"brawl": {"session": "s2", "seen": stamp(looks_status.QUIET_HOURS + past_quiet_hours)}})
    assert keys_of(looks_status.build_status(NOW))["brawl"]["quiet"] is quiet


def test_a_live_lead_or_a_key_with_no_lead_is_never_quiet(home):
    put(home, [], {"game": {"session": "s1", "seen": stamp(1)}})
    blocks = keys_of(looks_status.build_status(NOW))
    assert (blocks["game"]["quiet"], blocks["valley"]["quiet"]) == (False, False)


def test_a_project_with_nothing_open_and_no_lead_stays_off_the_view(home):
    (home / "Github" / "old").mkdir()
    put(home, [item(1, "old", "landed"), item(2, "brawl", "running")])
    assert [p["project"] for p in looks_status.build_status(NOW)["projects"]] == ["game"]


# --- readability -------------------------------------------------------------------------------


@pytest.mark.parametrize("text, expected", [
    (r"Fails in C:\Users\d\Github\x\run.py on load", "Fails on load"),
    ("See ~/Github\x2fagent-config/TODO.md first", "See first"),
    ("Captures in ./docs/testing/ui/arena-look.", "Captures."),
    ("Attempt 1172-d1 stopped", "Attempt stopped"),
    ("Attempt 1172-c-b6 stopped", "Attempt stopped"),
    ("Rebased on 12ec5a1 then 9cf0da96e", "Rebased then"),
    ("Worktree t3-6fd8a246 has it", "Worktree has it"),
    ("Logs: https://example.test/run/4", "Logs"),
    ("Pick red and/or blue, 56/56 pass", "Pick red and/or blue, 56/56 pass"),
    ("verdict FAIL " + "d0535435" * 8 + ": no ring", "verdict FAIL: no ring"),
    ("Port on world-hud-space-6fd8a246 (base 9cf0da96)", "Port"),
    ("start by profiling run_suites.py next", "start by profiling next"),
    ("Read TODO.md anchors", "Read anchors"),
    ("residentForm (create-form.ts, 136 lines) split", "residentForm split"),
    ("Boss bar (style.css:394, top +50px) covers the chip", "Boss bar covers the chip"),
    ("Camera at play-camera.js:179 skips it", "Camera skips it"),
    ("Parked, option A of fix2g-l80.", "Parked, option A."),
    ("Returns xyz in (spell-direct-939, unlanded).", "Returns xyz."),
    ("Verification complete at 1172-c-b6; verdict FAIL.", "Verification complete; verdict FAIL."),
    (r"Port on world-hud-space-6fd8a246 (checkout C:\w\x, base 9cf0da96): HUD fixed", "Port: HUD fixed"),
    ("Uses three.js at 844x390, top-3 picks, 2-3 frames, e.g. r9", "Uses three.js at 844x390, top-3 picks, 2-3 frames, e.g. r9"),
])
def test_clean_drops_paths_attempt_ids_and_hashes(text, expected):
    assert looks_status.clean(text) == expected


# Real ledger titles QA found broken (#1159, #1140, #1024), and words the cleaner must keep.
@pytest.mark.parametrize("text, expected", [
    ("Land night storms (valley-tinycode 7f1d481f6): rain, zap on the plush; off under ?capture ?bench ?shot",
     "Land night storms: rain, zap on the plush; off under ?capture ?bench ?shot"),
    ("Port gpt-4o to x86-64: top-100 e2e-tests pass on 1000000 rows", "Port gpt-4o to x86-64: top-100 e2e-tests pass on 1000000 rows"),
    ("Three tests red on main (found by #1082 baselines 2026-12-03): stacks-browser.py line 47 no pile forms; "
     "resident_creation_viewports.py 844x390 tray covers blind box; test_ui_gate_storybook.py:76 portrait locator not visible",
     "Three tests red on main (found by #1082 baselines 2026-12-03): no pile forms; 844x390 tray covers blind box; "
     "portrait locator not visible"),
    ("Pop 'F' 4.16:1 over white effects (reduced-motion runs). Captures ~/.agent-land/captures/demo-app/docs/ui/spell-939/",
     "Pop 'F' 4.16:1 over white effects (reduced-motion runs)."),
    ("Say 'see run.py' now", "Say 'see' now"),
])
def test_clean_keeps_ordinary_words_and_spacing_and_leaves_no_label_or_quote_it_cut(text, expected):
    assert looks_status.clean(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("stale Pop/F comments; world LESSONS.md:15; GATE.md hash; Fly-step...", "stale Pop/F comments; Fly-step..."),
    ("Fix title; TODO.md; keep context", "Fix title; keep context"),
    ("Fix title;world LESSONS.md:15;keep context", "Fix title; keep context"),
    ("Fix title; 'label run.py; next steps' today", "Fix title; 'label; next steps' today"),
    ("Fix 'run.py now' today", "Fix now today"),
    ('Fix "run.py now" today', "Fix now today"),
    ("Keep typecheck/boundaries/docs/size 56/56 C:/x/y.md ./a/b.py dir/file.md",
     "Keep typecheck/boundaries/docs/size 56/56"),
    ("See https://x.test/a;b=1 now", "See now"),
    ("Keep this; world LESSONS.md.", "Keep this."),
])
def test_clean_removes_artifacts_without_losing_readable_context(text, expected):
    assert looks_status.clean(text) == expected


def test_blocker_keeps_slash_joined_checks_and_pass_count():
    note = "56/56, typecheck/boundaries/docs/size pass"
    assert looks_status.blocker_of(item(971, "game", "blocked", note=note)) == note


@pytest.mark.parametrize("source, cleaned, expected", [
    ("Keep changes; world LESSONS.md:15; check effects", "Keep changes; world; check effects", {"short_clause"}),
    ("Keep 'run.py now' today", "Keep now' today", {"quotes"}),
    ("Keep changes (check effects)", "Keep changes (check effects", {"brackets"}),
    ("Keep existing words ready to ship", "Keep existing", {"word_loss"}),
    ("Read C:/x/y.md ./a/b.py dir/file.md for details", "Read for details", set()),
    ("Keep changes; world LESSONS.md:15; go", "Keep changes; go", set()),
    ("Keep their notes [draft", "Keep their notes [draft", set()),
])
def test_status_scan_flags_only_regressions(source, cleaned, expected):
    assert check_looks_status.issues(source, cleaned) == expected


@pytest.mark.parametrize("name, shown", [("Art/UI", "Art/UI"), ("V:/Comfy/story_studio", "story_studio"),
                                         ("/srv/game", "game"), ("a/b/c", "c")])
def test_short_name_shortens_only_names_that_look_like_paths(name, shown):
    assert looks_status.short_name(name) == shown


def test_a_scope_title_cut_inside_brackets_shows_without_the_open_bracket(home):
    (home / "Github" / "game" / "flowstate.json").write_text(
        json.dumps({"scopes": {"valley": {"title": "Valley: the land outside combat (terrain, trees)"}}}), encoding="utf-8")
    put(home, [item(1, "valley", "running")])
    assert keys_of(looks_status.build_status(NOW))["valley"]["name"] == "Valley: the land outside combat"


def test_a_blocker_quoting_owner_keeps_the_quote_to_its_close(home):
    note = "Look\nOwner rejected it: 'I didnt mean that. I meant soft.' Felt build parked. Next look soon."
    put(home, [item(1, "valley", "blocked", title="Look", note=note)])
    running = keys_of(looks_status.build_status(NOW))["valley"]["running"]
    assert running[0]["blocker"] == "Owner rejected it: 'I didnt mean that. I meant soft.'"


def test_no_path_attempt_id_or_hash_reaches_the_payload(home):
    note = r"Blocked: C:\Users\d\x.py at 12ec5a1, attempt 1172-d1, see ./docs/testing/ui/a."
    put(home, [item(1, "brawl", "blocked", title="Fix 9cf0da96 in ~/Github/game/a.js", note=note)])
    text = json.dumps(looks_status.build_status(NOW))
    for leak in ("C:", "12ec5a1", "1172-d1", "docs/testing", "9cf0da96", "~/Github", "a.js"):
        assert leak not in text, leak


# --- HTTP --------------------------------------------------------------------------------------


def test_get_status_returns_the_blocks_as_json(server, home):  # noqa: F811
    put(home, [item(1, "brawl", "running")])
    response, data = call(server, "GET", "/__looks/status")
    assert response.status == 200
    assert response.getheader("Content-Type").startswith("application/json")
    assert [b["key"] for b in json.loads(data)["projects"][0]["keys"]] == ["game", "brawl", "valley"]


# --- page --------------------------------------------------------------------------------------


STATUS = {"generated": "2026-12-03T12:00:00Z", "projects": [{"project": "game", "keys": [
    {"key": "brawl", "name": "Brawl", "slot": 1, "lead": {"state": "live", "seen_hours": 0.2},
     "running": [{"id": 4, "title": "Arena lights", "state": "blocked", "blocker": "Waiting on art", "stale": False}],
     "next_ask": {"id": 7, "title": "Pick the arena light", "waiting": 1},
     "flags": ["Context 180k", "Idle"], "quiet": False},
    {"key": "valley", "name": "Valley", "slot": 2, "lead": {"state": "stale", "seen_hours": 400},
     "running": [], "next_ask": None, "flags": [], "quiet": True}]}]}
QUESTIONS = {"open": [{"id": 7, "repo": "brawl", "title": "Pick the arena light", "age_hours": 1, "captures": []}],
             "answered": []}


@pytest.fixture
def page():  # shape: allow browser lifetime and fixture routes
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        with launch_fixture_browser(playwright) as browser:
            with fixture_page(browser, viewport={"width": 390, "height": 800}) as tab:
                tab.route(FIXTURE_ORIGIN + "/__looks/api", lambda route: route.fulfill(json=QUESTIONS))
                tab.route(FIXTURE_ORIGIN + "/__looks/status", lambda route: route.fulfill(json=STATUS))
                origin = FIXTURE_ORIGIN + "/flowstate/"
                serve_assets(tab, origin)
                tab.goto(origin + "index.html")
                yield tab


def test_the_status_view_shows_each_key_and_its_ask_opens_the_card(page):  # shape: allow browser journey
    from playwright.sync_api import expect
    page.get_by_role("button", name="Status").click()
    view = page.locator("#status")
    expect(view.get_by_text("Brawl")).to_be_visible()
    expect(view.get_by_text("Lead live")).to_be_visible()
    expect(view.get_by_text("Arena lights")).to_be_visible()
    expect(view.get_by_text("Waiting on art")).to_be_visible()
    expect(view.get_by_text("Context 180k")).to_be_visible()
    view.get_by_role("link", name="Pick the arena light").click()
    expect(page.locator(".card h1")).to_have_text("Pick the arena light")


def test_quiet_keys_fold_under_one_line_that_opens_them(page):  # shape: allow browser journey
    from playwright.sync_api import expect
    page.get_by_role("button", name="Status").click()
    view = page.locator("#status")
    expect(view.get_by_text("Valley")).to_be_hidden()
    view.get_by_text("Quiet keys (1)").click()
    expect(view.get_by_text("Valley")).to_be_visible()
    later = {**STATUS, "generated": "2026-12-03T13:00:00Z"}
    page.unroute(FIXTURE_ORIGIN + "/__looks/status")
    page.route(FIXTURE_ORIGIN + "/__looks/status", lambda route: route.fulfill(json=later))
    before = page.locator("#status .count").inner_text()
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # a refresh re-renders the view
    expect(page.locator("#status .count")).not_to_have_text(before)
    expect(view.get_by_text("Valley")).to_be_visible()


def test_a_failed_refresh_says_so_and_keeps_the_last_good_time(page):  # shape: allow browser journey
    from playwright.sync_api import expect
    page.get_by_role("button", name="Status").click()
    expect(page.locator("#status .count")).to_contain_text("Updated")
    page.unroute(FIXTURE_ORIGIN + "/__looks/status")
    page.route(FIXTURE_ORIGIN + "/__looks/status", lambda route: route.abort())
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(page.locator("#status .count")).to_contain_text("Refresh failed")
    expect(page.locator("#status .count")).to_contain_text("Last good update")


# --- #1337 U3: prioritized alarms ----------------------------------------------------------------

ALARM_STATUS = {**STATUS, "alarms": [
    {"severity": "urgent", "priority": 20, "kind": "stale_running", "key": "brawl", "name": "Brawl", "item_id": 4,
     "summary": "Running item #4 has had no ledger update for over 12 hours.",
     "next_action": "Check the owner and record the next step for item #4."},
    {"severity": "warning", "priority": 60, "kind": "high_context", "key": "valley", "name": "Valley", "item_id": None,
     "summary": "The Lead is using 300k context tokens.", "next_action": "Prepare a fresh Lead session."}]}
NO_ALARMS = {**STATUS, "alarms": []}


def test_AC_1337_U3_1_payload_lists_prioritized_alarms_with_a_next_action(home):
    put(home, [item(5, "brawl", "running", owner="")])
    alarms = looks_status.build_status(NOW)["alarms"]
    assert [(a["kind"], a["key"], a["name"], a["item_id"], a["severity"]) for a in alarms] == [
        ("unowned_running", "brawl", "Brawl", 5, "urgent")]
    assert alarms[0]["summary"] == "Running item #5 has no recorded owner."
    assert alarms[0]["next_action"] == "Assign an owner or return item #5 to the queue."


def test_AC_1337_U3_1_no_alarm_means_an_empty_list(home):
    put(home, [item(5, "brawl", "running", owner="lead")])
    assert looks_status.build_status(NOW)["alarms"] == []


def test_AC_1337_U3_1_alarm_text_keeps_no_local_path(home, monkeypatch):
    raw = dict(severity="urgent", priority=1, kind="x", key=r"C:\Users\d\Projects\game", item_id=None,
               summary=r"See C:\Users\d\x.py and ~/Github/game/a.js now.", next_action="Open ./docs/testing/ui/a.png then act.")
    monkeypatch.setattr(looks_status.po_observe(), "prioritize_alarms", lambda *a: [raw])
    put(home, [item(5, "brawl", "running", owner="lead")])
    text = json.dumps(looks_status.build_status(NOW)["alarms"])
    for leak in ("C:", "Users", "x.py", "~/Github", "a.js", "docs/testing", "a.png"):
        assert leak not in text, leak


@pytest.mark.parametrize("key", ["~/notes", "../notes", "./notes", "../../notes/deep"])
def test_AC_1337_U3_1_relative_paths_are_redacted_in_key_summary_and_next_action(home, monkeypatch, key):
    raw = dict(severity="warning", priority=1, kind="x", key=key, item_id=None,
               summary="Read ~/notes and ../notes then ./notes/a now.", next_action="Open ../notes or ./notes please.")
    monkeypatch.setattr(looks_status.po_observe(), "prioritize_alarms", lambda *a: [raw])
    put(home, [item(5, "brawl", "running", owner="lead")])
    alarm = looks_status.build_status(NOW)["alarms"][0]
    for field in ("key", "summary", "next_action"):
        for leak in ("~/", "../", "./", "/notes"):
            assert leak not in alarm[field], (field, leak, alarm[field])
    assert "Read" in alarm["summary"] and "Open" in alarm["next_action"]


def test_AC_1337_U3_1_a_normal_repo_key_is_kept(home, monkeypatch):
    raw = dict(severity="warning", priority=1, kind="x", key="brawl", item_id=None,
               summary="Plain words stay.", next_action="Do the thing.")
    monkeypatch.setattr(looks_status.po_observe(), "prioritize_alarms", lambda *a: [raw])
    put(home, [item(5, "brawl", "running", owner="lead")])
    alarm = looks_status.build_status(NOW)["alarms"][0]
    assert (alarm["key"], alarm["summary"], alarm["next_action"]) == ("brawl", "Plain words stay.", "Do the thing.")


def verdict(branch, result, hours_ago):
    return {"by": "reviewer", "branch": branch, "verdict": result, "time": stamp(hours_ago)}


def test_AC_1337_U3_1_project_verdicts_raise_review_alarms(home, monkeypatch):
    verdicts = [verdict("brawl-a1", "fail", 5), verdict("brawl-a1", "fail", 4),
                verdict("valley-b1", "fail", 3), verdict("valley-c1", "fail", 2)]
    monkeypatch.setattr(looks_status.observer_sources(), "read_verdicts", lambda *a, **k: verdicts)
    put(home, [item(5, "brawl", "running", owner="lead"), item(6, "valley", "running", owner="lead")])
    alarms = looks_status.build_status(NOW)["alarms"]
    assert [(a["kind"], a["key"], a["severity"]) for a in alarms] == [
        ("repeated_rework", "brawl", "warning"), ("low_first_review_pass", "valley", "warning")]


def test_AC_1337_U3_4_alarms_are_ordered_by_priority_across_projects(home, monkeypatch):
    rows = [dict(severity="warning", priority=7, kind="low_first_review_pass", key="valley", item_id=None,
                 summary="Low.", next_action="Check."),
            dict(severity="urgent", priority=3, kind="unowned_running", key="brawl", item_id=9,
                 summary="Unowned.", next_action="Assign."),
            dict(severity="urgent", priority=1, kind="idle_ready_work", key="valley", item_id=2,
                 summary="Idle.", next_action="Start."),
            dict(severity="warning", priority=5, kind="high_context", key="brawl", item_id=None,
                 summary="Big.", next_action="Rotate.")]
    monkeypatch.setattr(looks_status.po_observe(), "prioritize_alarms", lambda *a: rows)
    put(home, [item(5, "brawl", "running", owner="lead")])
    alarms = looks_status.build_status(NOW)["alarms"]
    assert [a["kind"] for a in alarms] == ["idle_ready_work", "unowned_running", "high_context", "low_first_review_pass"]
    assert [a["priority"] for a in alarms] == [1, 3, 5, 7]


def alarm_row(key, priority):
    return dict(severity="warning", priority=priority, kind="x", key=key, item_id=None,
                summary=f"{key} {priority}.", next_action="Check.")


@pytest.fixture()
def two_projects(home, monkeypatch):
    """Two project roots (brawl, valley), each its own block; po_observe returns interleaved priorities per project."""
    per_project = {"brawl": [alarm_row("brawl", 20), alarm_row("brawl", 60)],
                   "valley": [alarm_row("valley", 10), alarm_row("valley", 40)]}
    seen = []

    def prioritize(data, work, context, now):  # called once per project; `work` holds that project's keys
        (key,) = work
        seen.append(key)
        return per_project[key]
    monkeypatch.setattr(looks_status.po_observe(), "prioritize_alarms", prioritize)
    for name in per_project:
        (home / "Projects" / name).mkdir()
    put(home, [item(5, "brawl", "running", owner="lead"), item(6, "valley", "running", owner="lead")])
    return seen


def test_AC_1337_U3_4_two_real_projects_merge_into_one_global_priority_order(two_projects):
    alarms = looks_status.build_status(NOW)["alarms"]
    assert sorted(two_projects) == ["brawl", "valley"]
    assert [(a["priority"], a["key"]) for a in alarms] == [(10, "valley"), (20, "brawl"), (40, "valley"), (60, "brawl")]


def test_AC_1337_U3_1_bare_relative_paths_leak_nothing_in_key_summary_or_next_action(home, monkeypatch):
    raw = dict(severity="warning", priority=1, kind="x", key="docs/private.md", item_id=None,
               summary="Read notes/private/secret now, yes/no.", next_action="Open notes/private/secret then act.")
    monkeypatch.setattr(looks_status.po_observe(), "prioritize_alarms", lambda *a: [raw])
    put(home, [item(5, "brawl", "running", owner="lead")])
    alarm = looks_status.build_status(NOW)["alarms"][0]
    text = json.dumps(alarm)
    for leak in ("docs", "private", "notes", "secret"):
        assert leak not in text.lower(), (leak, alarm)
    assert "yes/no" in alarm["summary"]
    assert "Read" in alarm["summary"] and "Open" in alarm["next_action"]


@pytest.mark.parametrize("key", [".env", ".git"])
def test_AC_1337_U3_1_dotfile_keys_and_single_slash_paths_are_redacted_in_alarms(home, monkeypatch, key):
    raw = dict(severity="warning", priority=1, kind="x", key=key, item_id=None,
               summary="Check .git/config, .env and docs/private now, yes/no.",
               next_action="Open .git/config or docs/private then answer yes/no.")
    monkeypatch.setattr(looks_status.po_observe(), "prioritize_alarms", lambda *a: [raw])
    put(home, [item(5, "brawl", "running", owner="lead")])
    alarm = looks_status.build_status(NOW)["alarms"][0]
    text = json.dumps(alarm).lower()
    for leak in (".env", ".git", "config", "docs", "private"):
        assert leak not in text, (leak, alarm)
    assert alarm["key"] == "scope"
    assert "yes/no" in alarm["summary"] and "yes/no" in alarm["next_action"]


def test_AC_1337_U3_3_unmatched_verdict_with_unreadable_scope_config_keeps_status_available(home, monkeypatch):
    root = home / "Github" / "game"
    (root / "flowstate.json").write_text("{not valid json", encoding="utf-8")
    monkeypatch.setattr(looks_status.observer_sources(), "read_verdicts",
                        lambda *a, **k: [verdict("unmatched-branch", "fail", 2)])
    put(home, [item(5, "brawl", "running", owner="lead")],
        {"brawl": {"session": "s1", "seen": stamp(1), "path": str(root)}})
    payload = looks_status.build_status(NOW)
    assert list(keys_of(payload)) == ["brawl"]
    assert [(a["kind"], a["key"]) for a in payload["alarms"]] == [("low_first_review_pass", "game")]


def route_status(page, payload):
    page.unroute(FIXTURE_ORIGIN + "/__looks/status")
    page.route(FIXTURE_ORIGIN + "/__looks/status", lambda route: route.fulfill(json=payload))


def test_AC_1337_U3_2_alarms_sit_between_owner_decisions_and_the_key_board(page):  # shape: allow browser journey
    from playwright.sync_api import expect
    route_status(page, ALARM_STATUS)
    page.get_by_role("button", name="Status").click()
    panel = page.locator("#status .alarms")
    expect(panel.get_by_role("heading", name="Needs attention")).to_be_visible()
    expect(panel.locator("li")).to_have_count(2)
    expect(panel.locator("li").first).to_contain_text("Urgent")
    expect(panel.locator("li").first).to_contain_text("Brawl")
    expect(panel.locator("li").first).to_contain_text("Check the owner and record the next step for item #4.")
    order = page.evaluate("""() => ['.owner-decisions', '.alarms', '.key-grid'].map(
        (s) => document.querySelector('#status ' + s).getBoundingClientRect().top)""")
    assert order == sorted(order)


def test_AC_1337_U3_4_ui_lists_alarms_in_the_payloads_priority_order(page):  # shape: allow browser journey
    from playwright.sync_api import expect
    ordered = [dict(ALARM_STATUS["alarms"][0], priority=1, name="Zeta", summary="Zeta first."),
               dict(ALARM_STATUS["alarms"][1], priority=3, name="Alpha", summary="Alpha second."),
               dict(ALARM_STATUS["alarms"][0], priority=7, name="Mid", summary="Mid third.")]
    route_status(page, {**STATUS, "alarms": ordered})
    page.get_by_role("button", name="Status").click()
    items = page.locator("#status .alarms li")
    expect(items).to_have_count(3)
    for position, name in enumerate(("Zeta", "Alpha", "Mid")):
        expect(items.nth(position)).to_contain_text(name)


def test_AC_1337_U3_2_no_alarms_shows_a_calm_all_clear(page):  # shape: allow browser journey
    from playwright.sync_api import expect
    route_status(page, NO_ALARMS)
    page.get_by_role("button", name="Status").click()
    expect(page.locator("#status .alarms")).to_contain_text("All clear")
    expect(page.locator("#status .alarms li")).to_have_count(0)


@pytest.mark.parametrize("width", [390, 1280])
def test_AC_1337_U3_3_alarm_panel_fits_without_sideways_scroll(page, width):  # shape: allow responsive journey
    from playwright.sync_api import expect
    route_status(page, ALARM_STATUS)
    page.set_viewport_size({"width": width, "height": 800})
    page.get_by_role("button", name="Status").click()
    expect(page.locator("#status .alarms li")).to_have_count(2)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def test_AC_1337_U3_3_alarm_panel_keeps_the_ask_link_working(page):  # shape: allow browser journey
    from playwright.sync_api import expect
    route_status(page, ALARM_STATUS)
    page.get_by_role("button", name="Status").click()
    expect(page.locator("#status .alarms li")).to_have_count(2)
    page.locator("#status").get_by_role("link", name="Pick the arena light").click()
    expect(page.locator(".card h1")).to_have_text("Pick the arena light")


# --- #1436 AC1: Live Lead telemetry, context tokens vs 150k/190k, and active workers ------------


_T3_TELEM_SCHEMA = (
    "CREATE TABLE orchestration_v2_projection_threads (thread_id TEXT, active_provider_thread_id TEXT, updated_at TEXT, payload_json TEXT);"
    "CREATE TABLE orchestration_v2_projection_provider_threads (provider_thread_id TEXT, provider TEXT, thread_id TEXT, status TEXT, updated_at TEXT, payload_json TEXT);"
    "CREATE TABLE orchestration_v2_projection_provider_turns (thread_id TEXT, provider_thread_id TEXT, status TEXT, started_at TEXT, ordinal INTEGER, payload_json TEXT);"
)


_T3_TELEM_ROWS = (
    ("INSERT INTO orchestration_v2_projection_threads VALUES (?, ?, ?, ?)",
     ("mcp:launch:ag1", "pt:ag1", "2026-12-03T11:58:00Z", json.dumps({"modelSelection": {"instanceId": "antigravity", "model": "gemini-4-neon"}}))),
    ("INSERT INTO orchestration_v2_projection_provider_threads VALUES (?, ?, ?, ?, ?, ?)",
     ("pt:ag1", "antigravity", "mcp:launch:ag1", "active", "2026-12-03T11:59:00Z", json.dumps({"contextUsage": {"usedTokens": 162000, "maxTokens": 1048576}}))),
)
_AG_OPEN_ATTEMPT = {"task": "55", "stage": "build", "kind": "build", "provider": "antigravity", "model": "gemini-4-neon",
                    "expected": {"scope": "brawl"}, "observed": {"scope": "brawl"}, "delivered": None, "outcome": "open"}


@pytest.fixture()
def ag_lead_home(home):
    db = home / ".t3/userdata/statev2.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db) as con:
        con.executescript(_T3_TELEM_SCHEMA)
        for sql, params in _T3_TELEM_ROWS:
            con.execute(sql, params)
    (home / "store" / "ledger.json").write_text(json.dumps({
        "items": [item(55, "brawl", "running", title="Fix arena camera in C:/Users/priv/cam.js")],
        "conductors": {"brawl": {"session": "t3:mcp:launch:ag1", "seen": stamp(0.1)}},
        "attempts": {"55-u1-build": {**_AG_OPEN_ATTEMPT, "started": stamp(0.5)}},
    }), encoding="utf-8")
    return home


RICH_LEAD_STATUS = {
    "generated": "2026-12-03T12:00:00Z", "stale_hours": 3, "decisions": [], "alarms": [],
    "projects": [{"project": "game", "keys": [{
        "key": "brawl", "name": "Brawl", "slot": 1,
        "lead": {"state": "live", "seen_hours": 0.1, "model": "gemini-4-neon"},
        "lead_telemetry": {
            "provider": "antigravity", "activity": "running", "context_tokens": 162000,
            "context_max_tokens": 1048576, "warn_tokens": 150000, "rotate_tokens": 190000,
            "updated_at": "2026-12-03T11:59:00Z",
        },
        "active_workers": 1, "queued_count": 2,
        "workers": [{"attempt": "55-u1", "task": "55", "title": "Fix arena camera",
                     "stage": "build", "model": "gemini-4-neon", "started": "2026-12-03T11:30:00Z"}],
        "running": [{"id": 55, "title": "Fix arena camera", "state": "running", "blocker": "", "stale": False}],
        "next_ask": None, "flags": [], "quiet": False,
    }]}],
}


def test_AC_1436_1_lead_telemetry_reads_t3_context_activity_model_and_workers(ag_lead_home):
    brawl = keys_of(looks_status.build_status(NOW))["brawl"]
    telem = brawl["lead_telemetry"]
    assert brawl["lead"]["model"] == "gemini-4-neon"
    assert (telem["provider"], telem["activity"], telem["context_tokens"]) == ("antigravity", "running", 162000)
    assert (telem["warn_tokens"], telem["rotate_tokens"], telem["updated_at"]) == (150000, 190000, "2026-12-03T11:59:00Z")
    assert len(brawl["workers"]) == 1 and brawl["workers"][0]["task"] == "55"
    assert "Fix arena camera" in brawl["workers"][0]["title"] and "C:/Users" not in brawl["workers"][0]["title"]


def test_AC_1436_1_status_ui_renders_context_threshold_activity_and_active_workers(page):
    from playwright.sync_api import expect
    route_status(page, RICH_LEAD_STATUS)
    page.get_by_role("button", name="Status").click()
    card = page.locator('[data-key="brawl"]')
    expect(card.locator(".lead-activity")).to_have_text("Running")
    expect(card.locator(".lead-model")).to_have_text("gemini-4-neon")
    expect(card.locator(".lead-context")).to_contain_text("162k / 150k warn · 190k rotate")
    expect(card.locator(".worker-list")).to_contain_text("#55")
    expect(card.locator(".worker-list")).to_contain_text("Fix arena camera")
