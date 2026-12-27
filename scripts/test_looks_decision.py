"""The look page's decision payload (ledger #555, Owner 2026-11-21): structured options, the note's lead
above the options, labelled captures, priority and goal order, and the stale flag.

Run: python -m pytest scripts/test_looks_decision.py
"""
import os
from pathlib import Path
import subprocess
import sys

import pytest
from playwright.sync_api import expect, sync_playwright

import looks_api
import looks_text
from looks_browser_fixture import FIXTURE_ORIGIN, fixture_page, launch_fixture_browser, serve_assets
from test_looks_api import NOW, home, item, make_pngs, put, stamp  # noqa: F401  (home is a fixture)

HOURS_PER_DAY = 24
PLAY_URL = FIXTURE_ORIGIN.replace("http:", "https:", 1) + "/warmer-light"
BRIEF = dict(environment="Preview", build="v17", baseline="Staging unknown", changes="Brighter door",
             excluded="No audio", issues="Flicker", device="Phone", tested="Desktop only",
             checks=[dict(action="Open the door", expect="Hall lights up")])
PARKED_NOTE = (
    "Cost: Another lighting pass.\n"
    "Evidence: scripts/lighting.py:33 ran on attempt 1167-a1 and passed 88% of checks.\n"
    "Risk: The hallway may feel too dark.\n"
    "Why: The doorway is hard to see."
)


def first_open(home):
    return looks_api.build_payload(NOW)["open"][0]


def test_structured_options_replace_the_parsed_ones_and_carry_effect_cost_and_why(home):
    opts = [{"key": "a", "text": "tuned", "effect": "shorter waves", "cost": "3 tests", "recommended": True, "why": "bot wins"},
            {"key": "b", "text": "keep"}]
    put(home, [item(1, question="Land it? a) x b) y c) z", options=opts)])
    assert first_open(home)["options"] == [
        opts[0], {"key": "b", "text": "keep", "effect": "", "cost": "", "recommended": False, "why": ""}]


def test_option_of_validates_without_api_bootstrap():
    code = ("import sys; sys.path.insert(0, 'scripts'); from looks_text import option_of; "
            f"print(option_of(dict(key='a', text='Try', play={PLAY_URL!r}, brief={BRIEF!r}))['brief']['build'])")
    result = subprocess.run([sys.executable, "-I", "-c", code], cwd=Path(__file__).resolve().parents[1],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "v17"


def test_invalid_stored_brief_does_not_leak_extra_fields(home):
    opt = dict(key="a", text="Try", play=PLAY_URL, brief=dict(BRIEF, private="secret"))
    put(home, [item(1, options=[opt])])
    option = first_open(home)["options"][0]
    assert option["play"] == PLAY_URL
    assert "brief" not in option


def test_an_item_with_no_options_field_still_gets_options_parsed_from_its_question(home):
    put(home, [item(1, question="Land it? a) yes b) no")])
    assert [o["text"] for o in first_open(home)["options"]] == ["yes", "no"]


@pytest.fixture
def parked_ask(home, request):  # shape: allow fixture ledger, browser routes and browser lifetime
    options = [{"key": "a", "text": "Try warmer light", "play": PLAY_URL},
               {"key": "b", "text": "Keep the current light"}]
    second_play, question, *extra = getattr(request, "param", (None, "Which light reads better?"))
    if second_play:
        options[0]["brief"] = BRIEF
        options[1]["brief"] = extra[0] if extra else dict(reversed(BRIEF.items()))
        options.extend(extra[1:])
        options[1]["play"] = second_play
    put(home, [item(1, title="Pick the hallway light", question=question,
                    note=PARKED_NOTE, options=options)])
    payload = looks_api.build_payload(NOW)
    with sync_playwright() as playwright:
        with launch_fixture_browser(playwright) as browser:
            with fixture_page(browser, viewport={"width": 900, "height": 800}) as page:
                serve_assets(page, FIXTURE_ORIGIN + "/")
                page.route(FIXTURE_ORIGIN + "/__looks/api", lambda route: route.fulfill(json=payload))
                page.goto(FIXTURE_ORIGIN + "/index.html")
                expect(page.get_by_role("heading", name="Pick the hallway light")).to_be_visible()
                yield page


@pytest.mark.parametrize("parked_ask,last_detail", [
    ((PLAY_URL, "Choose", dict(BRIEF, build="v18")), "Keep"),
    ((PLAY_URL.replace("/warmer", "/./warmer"), "Choose", dict(BRIEF, environment="Live"),
      dict(key="c", text="Third", play=PLAY_URL + "?other", brief=dict(BRIEF, build="v19"))), "v19"),
], indirect=["parked_ask"])
def test_historical_conflict_warns_without_claiming_a_build(parked_ask, last_detail):
    card = parked_ask.locator("article")
    expect(card).to_contain_text("Conflicting playtest details")
    expect(card).not_to_contain_text("v17")
    expect(card).not_to_contain_text("v18")
    expect(card.locator(f'a[href="{PLAY_URL}"]')).to_have_count(1)
    expect(card.locator(".answer-choice").last).to_contain_text(last_detail)


@pytest.mark.parametrize("parked_ask", [(PLAY_URL, "Choose", dict(BRIEF, checks=[dict(action="Turn", expect="Dark")]))],
                         indirect=True)
def test_shared_build_keeps_choice_specific_checks(parked_ask):
    briefs = parked_ask.locator("article .links .play-brief")
    expect(briefs).to_contain_text(["Try warmer light", "Keep the current light"])
    expect(briefs).to_contain_text(["Open the door", "Turn"])
    expect(parked_ask.locator("article a.go")).to_have_count(1)


@pytest.mark.parametrize("parked_ask", [("http://example.test", "Choose", BRIEF,
                                         dict(key="c", text="Third", play=PLAY_URL + "/other", brief=BRIEF))],
                         indirect=True)
def test_invalid_legacy_play_has_no_orphan_brief(parked_ask):
    row = parked_ask.locator("article .answer-choice").nth(1)
    expect(row.locator("a, .play-brief")).to_have_count(0)


def test_options_have_one_bullet_per_choice_and_the_play_link_opens(parked_ask):
    page = parked_ask
    bullets = page.get_by_role("article").get_by_role("list").filter(has_text="Try warmer light").get_by_role("listitem")
    expect(bullets).to_have_count(2)
    link = page.locator("article .links").get_by_role("link")
    expect(link).to_be_visible()
    expect(link).to_have_attribute("href", PLAY_URL)
    page.context.route(PLAY_URL, lambda route: route.fulfill(body="Warmer light demo"))
    with page.expect_popup() as opened:
        link.click()
    expect(opened.value.get_by_text("Warmer light demo")).to_be_visible()
    expect(bullets.get_by_role("link")).to_have_count(0)


@pytest.mark.parametrize("parked_ask", [(PLAY_URL, f"Review {PLAY_URL}")], indirect=True)
def test_AC_1307_1_repeated_preview_has_one_link_before_choices(parked_ask):
    page = parked_ask
    link = page.locator(f'article a[href="{PLAY_URL}"]')
    expect(link).to_have_count(1)
    expect(page.locator("article .links")).to_contain_text("v17")
    expect(page.locator("article .links .play-brief")).to_have_count(1)
    link.focus()
    page.keyboard.press("Tab")
    choice = page.get_by_role("button", name="a Try warmer light")
    expect(choice).to_be_focused()
    page.keyboard.press("Enter")
    page.reload()
    expect(choice).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_text("Draft, not sent", exact=True)).to_be_visible()


@pytest.mark.parametrize("parked_ask", [
    (PLAY_URL, f"Review {PLAY_URL} then {PLAY_URL.replace('/warmer-light', '/./warmer-light')}"),
], indirect=True)
def test_AC_1307_1_equivalent_preview_urls_keep_the_first_card_link(parked_ask):
    links = parked_ask.locator("article .links").get_by_role("link")
    expect(links).to_have_text(["Open warmer-light"])
    expect(links).to_have_attribute("href", PLAY_URL)


@pytest.mark.parametrize("parked_ask", [(PLAY_URL + "/cool", "Which light reads better?",
                                           dict(BRIEF, build="v18", changes="Cooler light"))], indirect=True)
def test_distinct_previews_stay_with_their_choices(parked_ask):
    rows = parked_ask.locator("article .answer-choice")
    expect(rows.nth(0).get_by_role("link", name="Play Try warmer light")).to_have_attribute("href", PLAY_URL)
    expect(rows.nth(1).get_by_role("link", name="Play Keep the current light")).to_have_attribute("href", PLAY_URL + "/cool")
    expect(parked_ask.locator("article .links a")).to_have_count(0)
    expect(rows.nth(0)).to_contain_text("Brighter door")
    expect(rows.nth(0)).not_to_contain_text("v18")
    expect(rows.nth(1)).to_contain_text("Cooler light")
    expect(rows.nth(1)).not_to_contain_text("v17")
    for detail in ("Preview", "Staging unknown", "No audio", "Flicker", "Phone", "Desktop only",
                   "Open the door", "Hall lights up", "Other feedback"):
        expect(rows.nth(0)).to_contain_text(detail)


@pytest.mark.parametrize("note, lead, rest", [
    ("one\ntwo\nthree\nfour", "one\ntwo", "three\nfour"),
    ("First. Second? Third! Fourth.", "First. Second?", "Third! Fourth."),
    ("Only line.", "Only line.", ""),
    ("", "", ""),
])
def test_the_note_splits_into_a_two_line_lead_and_a_folded_rest(home, note, lead, rest):
    put(home, [item(1, note=note)])
    out = first_open(home)
    assert (out["note_lead"], out["note_rest"]) == (lead, rest)


def test_a_labelled_capture_carries_its_label_and_others_keep_the_file_caption(home):
    folder = home / "caps"
    make_pngs(folder, ["now.png", "oak-close.png"])
    labels = {str(folder / "now.png"): "now"}
    put(home, [item(1, captures=[str(folder / "now.png"), str(folder / "oak-close.png")], capture_labels=labels)])
    caps = first_open(home)["captures"]
    assert [(c["label"], c["labelled"]) for c in caps] == [("now", True), ("Oak close", False)]


def test_a_labelled_folder_labels_each_image_with_the_folder_label_and_its_caption(home):
    folder = home / "after"
    make_pngs(folder, ["oak.png", "pine.png"])
    put(home, [item(1, captures=[str(folder)], capture_labels={str(folder): "a"})])
    assert [c["label"] for c in first_open(home)["captures"]] == ["a · Oak", "a · Pine"]


def test_a_label_matches_a_path_in_another_case_only_where_paths_ignore_case(home):
    folder = home / "caps"
    make_pngs(folder, ["now.png"])
    put(home, [item(1, captures=[str(folder / "now.png")], capture_labels={str(folder / "NOW.png").upper(): "now"})])
    expected = "now" if os.name == "nt" else "Now"   # Windows paths ignore case; elsewhere the file caption stays
    assert first_open(home)["captures"][0]["label"] == expected


def test_a_label_follows_its_capture_into_the_store_after_the_worktree_goes(home):
    gone = home / ".claude" / "worktrees" / "wt" / "docs" / "ui" / "now.png"
    make_pngs(home / ".agent-land" / "captures" / "demo-app" / "docs" / "ui", ["now.png"])
    put(home, [item(1, captures=[str(gone)], capture_labels={str(gone): "now"})])
    assert [(c["name"], c["label"]) for c in first_open(home)["captures"]] == [("now.png", "now")]


def test_open_items_sort_by_priority_then_goal_then_oldest_first(home):
    put(home, [
        item(1, updated=stamp(9)),
        item(2, updated=stamp(1), priority=1),
        item(3, updated=stamp(5), goal="G6"),
        item(4, updated=stamp(8), priority=3),
        item(5, updated=stamp(2), goal="G6"),
    ])
    assert [i["id"] for i in looks_api.build_payload(NOW)["open"]] == [2, 3, 5, 1, 4]


@pytest.mark.parametrize("extra_hours, stale", [(1, True), (-1, False)])
def test_an_item_untouched_past_stale_days_is_flagged(home, extra_hours, stale):
    hours = looks_api.STALE_DAYS * HOURS_PER_DAY + extra_hours
    put(home, [item(1, updated=stamp(hours))])
    assert first_open(home)["stale"] is stale


def test_priority_and_goal_reach_the_page_and_default_when_absent(home):
    put(home, [item(1, priority=1, goal="G6"), item(2, updated=stamp(1))])
    got = [(i["priority"], i["goal"]) for i in looks_api.build_payload(NOW)["open"]]
    assert got == [(1, "G6"), (looks_api.DEFAULT_PRIORITY, "")]


# --- which answer approves (#2120) ----------------------------------------------------------------

RELEASE = {"kind": "prod-release", "candidate": "a" * 40, "round": 1}
YES_NO = [{"key": "approve", "text": "Release this commit"}, {"key": "reject", "text": "Do not release it"}]


def test_a_hard_gate_ask_with_an_approve_option_names_it_as_the_page_writes_it(home):
    put(home, [item(1, decision=RELEASE, options=YES_NO)])
    assert first_open(home)["approve_hint"] == looks_text.APPROVE_BY_OPTION.format(
        option="approve: Release this commit")


@pytest.mark.parametrize("over, line", [
    ({}, looks_text.APPROVE_BY_BUTTON),
    ({"question": "Merge it? a) merge b) hold"}, looks_text.APPROVE_BY_TYPING),
    ({"options": [{"key": "yes", "text": "Merge it"}]}, looks_text.APPROVE_BY_TYPING),
])
def test_a_hard_gate_ask_without_an_approve_option_names_the_answer_that_approves(home, over, line):
    put(home, [item(1, decision=RELEASE, **over)])
    assert first_open(home)["approve_hint"] == line


@pytest.mark.parametrize("decision", [None, {"kind": "priority"}, {"kind": "engineering"}])
def test_an_ask_that_is_not_a_hard_gate_names_no_approving_answer(home, decision):
    put(home, [item(1, decision=decision, options=YES_NO)])
    assert first_open(home)["approve_hint"] == ""


@pytest.fixture
def release_card(home):
    put(home, [item(1, decision=RELEASE, options=YES_NO)])
    payload = looks_api.build_payload(NOW)
    with sync_playwright() as playwright:
        with launch_fixture_browser(playwright) as browser:
            with fixture_page(browser, viewport={"width": 390, "height": 844}) as page:
                serve_assets(page, FIXTURE_ORIGIN + "/")
                page.route(FIXTURE_ORIGIN + "/__looks/api", lambda route: route.fulfill(json=payload))
                page.goto(FIXTURE_ORIGIN + "/index.html")
                yield page


def test_a_hard_gate_card_shows_the_line_naming_the_approving_answer(release_card):
    line = looks_text.APPROVE_BY_OPTION.format(option="approve: Release this commit")
    expect(release_card.get_by_role("article").get_by_text(line)).to_be_visible()
