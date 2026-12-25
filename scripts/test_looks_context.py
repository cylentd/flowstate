"""Offline checks for the dashboard's public context and shared navigation."""
import json
from datetime import datetime, timezone

import pytest
from playwright.sync_api import expect

from test_looks_dash_page import browser, feeds, item, opened, FIXTURE_ORIGIN, PHONE  # noqa: F401


def wait_for_live(page):
    # The live feed replaces the snapshot render; Refresh only exists once it has.
    expect(page.locator("#refresh")).to_have_text("Refresh")


def box_of(locator):
    # bounding_box() answers None for an element that is attached but not yet visible.
    expect(locator).to_be_visible()
    return locator.bounding_box()


@pytest.fixture
def two_landed_today(opened):
    bodies = feeds()
    snap = bodies["snapshot"]
    snap["items"].extend(item(n, "landed", snap["at"]) for n in (6, 7))
    return opened(bodies=bodies)


@pytest.mark.parametrize("width, shortcut", [(1280, []), (320, ["#panel-Activity"])])
def test_daily_landings_share_a_baseline_and_identify_the_partial_day(two_landed_today, width, shortcut):
    page = two_landed_today
    page.set_viewport_size(dict(width=width, height=850))
    list(map(page.click, shortcut))
    bars = page.locator('.bar[aria-label^="flowstate"]')
    expect(bars).to_have_count(7)
    expect(bars.last).to_be_visible()
    rects = bars.locator("i").evaluate_all("els => els.map(e => e.getBoundingClientRect())")
    assert len({r["bottom"] for r in rects}) == 1
    assert [r["height"] for r in rects[:-1]] == [0] * 6 and rects[-1]["height"] >= 90
    assert "2 landed, partial day" in bars.last.get_attribute("aria-label")
    assert "partial day" not in bars.first.get_attribute("aria-label")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.fixture
def two_goals(opened):
    bodies = feeds()
    snap = bodies["snapshot"]
    for goal in (10, 20):
        snap["items"].append(item(goal, "running", snap["at"], kind="goal"))
        snap["items"].extend(item(goal+n, state, snap["at"], parent=goal)
                             for n, state in enumerate(("landed", "queued", "running"), 1))
        bodies["live"]["keys"][0]["running"].append(dict(id=goal+3, state="running"))
    return opened(bodies=bodies)


def test_each_goal_shows_its_scope_and_counts_before_unmapped_work(two_goals):
    rows = two_goals.locator(".progress .goal")
    expect(rows).to_have_count(4)
    expect(rows.last).to_contain_text("Unmapped work")
    expect(rows.first).to_contain_text("1 waiting on Owner")
    for text in ("Goal #10", "flowstate", "1 moving", "1 / 3", "33%"):
        expect(rows.nth(1)).to_contain_text(text)


def test_a_goal_opens_its_items_from_the_keyboard_and_closes_back(two_goals):
    wait_for_live(two_goals)
    goal = two_goals.locator(".progress .goal").nth(1)
    goal.press("Enter")
    expect(two_goals.locator("#item-13")).to_be_visible()
    two_goals.keyboard.press("Escape")
    expect(goal).to_be_focused()
    expect(two_goals.locator("#item-13")).to_be_hidden()


def test_goal_status_key_and_named_counts(opened):
    page = opened()
    key = page.locator(".state-key")
    for label in ("Running", "Waiting on Owner", "Queued", "Blocked"):
        expect(key).to_contain_text(label)
    goal = page.locator(".goal").first
    expect(goal.locator("[title='1 waiting on Owner']")).to_be_visible()
    assert "1 waiting on Owner" in goal.get_attribute("aria-label")


def test_progress_explains_the_denominator_and_missing_goal(opened):
    bodies = feeds()
    bodies["snapshot"]["items"].append(item(6, "landed", bodies["snapshot"]["at"], parent=1))
    page = opened(bodies=bodies)
    expect(page.locator(".goal").first).to_contain_text("Goal #1")
    expect(page.locator(".goal").first).to_contain_text("1 / 3")
    expect(page.locator(".goal").first).to_contain_text("33%")
    expect(page.locator(".progress")).to_contain_text("No goal link")
    expect(page.locator(".progress")).to_contain_text("without children")


def test_unowned_work_has_context_in_both_views(opened):
    bodies = feeds()
    bodies["live"]["alarms"] = [dict(kind="unowned_running", item_id=2)]
    page = opened(bodies=bodies)
    expect(page.locator("#issue-2")).to_contain_text("Item #2")
    expect(page.locator("#issue-2")).to_contain_text("Goal #1")
    page.locator("#nav-status").click()
    expect(page.locator(".worker")).to_contain_text("Goal #1")
    expect(page.locator(".summary")).to_contain_text("Running without an owner")


def test_phone_summary_and_question_navigation_in_dark_mode(opened):
    page = opened("", viewport=PHONE)
    page.emulate_media(color_scheme="dark")
    style = "e => getComputedStyle(e).backgroundColor"
    paper = page.locator("html").evaluate(style)
    expect(page.locator(".views button").first).to_have_text("Questions")
    page.locator("#view-dashboard").press("Enter")
    expect(page.locator(".overview")).to_contain_text("1 decision")
    expect(page.locator(".overview")).to_contain_text("1 blocked")
    assert page.locator("html").evaluate(style) == paper


def test_missing_goal_and_unowned_next_step_are_explicit(opened):
    bodies = feeds()
    bodies["snapshot"]["items"][1].update(parent=None, goal=758)
    bodies["live"]["alarms"] = [dict(kind="unowned_running", item_id=2)]
    page = opened(bodies=bodies)
    expect(page.locator("#issue-2")).to_contain_text("Assign an owner or requeue")
    expect(page.locator("#issue-2")).to_contain_text("Goal #758")
    expect(page.locator(".goal").filter(has_text="Goal #758")).to_contain_text("Goal record unavailable")


def test_epic_reference_is_not_presented_as_a_goal(opened):
    bodies = feeds()
    bodies["snapshot"]["items"][0].update(kind="epic")
    bodies["snapshot"]["items"][2].update(parent=None, goal=1)
    page = opened(bodies=bodies)
    expect(page.locator("#issue-3")).to_contain_text("Epic #1")
    expect(page.locator(".progress")).not_to_contain_text("Goal #1")


def test_one_item_shows_its_state_once_and_only_groups_show_percentages(opened):
    page = opened(viewport={"width": 360, "height": 800})
    wait_for_live(page)
    page.locator("#issue-3").click()
    selected = page.locator(".picked article.selected")
    expect(selected).to_contain_text("Waiting on Owner")
    expect(selected).not_to_contain_text("%")
    assert selected.inner_text().count("Waiting on Owner") == 1
    expect(page.locator(".progress .goal").first).to_contain_text("%")
    expect(page.locator("#answer-3-rank")).to_be_visible()
    expect(page.locator("#dash a.solid:visible")).to_have_count(1)


def test_one_visible_answer_per_decision_across_layouts(opened):
    page = opened()
    expect(page.locator("#answer-3-rank")).to_be_visible()
    expect(page.locator("#dash a.solid:visible")).to_have_count(1)
    page.set_viewport_size(PHONE)
    expect(page.locator("#answer-3-rank")).to_be_visible()
    page.locator("#panel-Bottlenecks").click()
    expect(page.locator("#answer-3-rank")).to_be_visible()
    expect(page.locator("#dash a.solid:visible")).to_have_count(1)


def test_desktop_leads_with_goals_and_jumps_to_the_selected_work(opened):
    page = opened()
    expect(page.locator("#answer-3-rank")).to_be_visible()
    expect(page.locator(".overview")).to_be_hidden()
    expect(page.locator("#selected-3")).to_be_hidden()
    assert page.locator(".grid section").first.inner_text().startswith("Goal progress")
    page.locator("#jump-issues").press("Enter")
    expect(page.locator(".issues")).to_be_focused()
    page.locator("#issue-3").press("Enter")
    expect(page.locator("#selected-3")).to_be_focused()
    expect(page.locator("#lead-3")).to_be_visible()


def test_goal_header_is_a_full_width_dialog_control(opened):
    page = opened()
    wait_for_live(page)
    goal = page.locator("#toggle-g1")
    expect(goal).to_have_attribute("aria-haspopup", "dialog")
    box = box_of(goal)
    assert box["height"] >= 64
    assert box["width"] >= box_of(page.locator(".progress .heading"))["width"] - 1


def test_goal_header_opens_from_the_right_edge_and_close_returns_focus(opened):
    page = opened()
    wait_for_live(page)
    goal = page.locator("#toggle-g1")
    goal.click(position=dict(x=box_of(goal)["width"] - 6, y=12))
    expect(page.locator("#item-2")).to_be_visible()
    modal = page.get_by_role("dialog", name="Goal #1 · flowstate")
    expect(modal).to_be_visible()
    close = modal.get_by_role("button", name="Close")
    expect(close).to_be_focused()
    close.press("Enter")
    expect(goal).to_be_focused()


def test_goal_header_opens_from_the_left_edge_and_escape_returns_focus(opened):
    page = opened()
    wait_for_live(page)
    goal = page.locator("#toggle-g1")
    goal.click(position=dict(x=6, y=12))
    expect(page.get_by_role("dialog", name="Goal #1 · flowstate")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#item-2")).to_be_hidden()
    expect(goal).to_be_focused()


def test_phone_can_open_quota_and_landings_from_progress(opened):
    bodies = feeds()
    at = bodies["snapshot"]["at"]
    bodies["snapshot"]["quota"] = dict(at=at, windows=[[62, at + 3600, 300]])
    bodies["snapshot"]["items"].append(item(6, "landed", at))
    page = opened(bodies=bodies, viewport=PHONE)
    wait_for_live(page)
    expect(page.locator("#activity-summary")).to_contain_text("62%")
    expect(page.locator("#activity-summary")).to_contain_text("1 landed")
    page.locator("#activity-summary").press("Enter")
    expect(page.locator(".quota")).to_be_focused()
    expect(page.locator(".window")).to_be_visible()
    expect(page.locator(".activity")).to_be_visible()


def test_phone_summary_does_not_fill_gaps_in_quota_or_history(opened):
    bodies = feeds()
    bodies["snapshot"]["items"].append(item(6, "landed", None))
    page = opened(bodies=bodies, viewport=PHONE)
    expect(page.locator("#activity-summary")).to_contain_text("Codex unavailable")
    expect(page.locator("#activity-summary")).to_contain_text("Landings unavailable")


def test_single_scope_uses_one_project_label_and_leads_with_the_alarm(opened):
    bodies = feeds()
    bodies["live"]["alarms"] = [dict(kind="unowned_running", item_id=2)]
    page = opened(bodies=bodies)
    expect(page.locator("#issue-2 .identity")).to_contain_text("Item #2 · No owner")
    assert page.locator(".issues").inner_text().count("flowstate") == 0
    picker = page.get_by_role("combobox", name="Dashboard scope")
    expect(picker).to_have_value("flowstate")
    assert box_of(picker)["width"] >= 240
    assert box_of(picker)["y"] < box_of(page.locator(".issues"))["y"]
    picker.press("a")
    expect(picker).to_be_focused()
    expect(picker).to_have_value("All scopes")
    page.locator("#scope").select_option("All scopes")
    expect(page.locator("#issue-2")).to_contain_text("flowstate")


def test_other_providers_stay_open_through_refresh(opened):
    page = opened()
    expect(page.locator("#refresh")).to_have_text("Refresh")
    expect(page.locator(".quota details")).to_have_count(0)
    expect(page.locator(".unavailable").filter(has_text="Antigravity")).to_be_visible()
    provider = page.locator(".unavailable").filter(has_text="Claude")
    expect(provider).to_be_visible()
    page.locator("#refresh").click()
    expect(page.locator("#refresh")).to_have_text("Refresh")
    expect(provider).to_be_visible()


def test_dashboard_icons_name_the_action_and_its_target(opened):
    page = opened()
    expect(page.locator("#refresh")).to_have_accessible_name("Refresh")
    nudge = page.locator("#nudge-4-rank")
    expect(nudge).to_have_accessible_name("Nudge flowstate Lead about item #4")
    nudge.focus()
    expect(nudge.get_by_text("Nudge", exact=True)).to_be_visible()
    expect(page.locator("#answer-3-rank")).to_have_accessible_name("Answer question #3")


def test_goal_count_explanation_is_available_from_the_keyboard(opened):
    page = opened(viewport=PHONE)
    help_button = page.get_by_role("button", name="How goal progress is counted")
    expect(page.locator(".guide")).to_be_hidden()
    help_button.press("Enter")
    expect(page.locator(".guide")).to_be_visible()
    expect(page.locator(".guide")).to_contain_text("without children")
    help_button.press("Space")
    expect(page.locator(".guide")).to_be_hidden()

def test_even_pace_compares_remaining_time_at_observation_with_quota(opened):
    bodies = feeds()
    at = bodies["snapshot"]["at"] - 120
    bodies["snapshot"]["quota"] = dict(at=at, windows=[[0, at+9000, 300], [62, at+3600, None]])
    page = opened(bodies=bodies, timezone_id="Asia/Tokyo")
    expect(page.locator(".stamp:visible")).to_contain_text("Local · GMT+9")
    expect(page.locator(".stamp:visible .local-zone")).to_have_attribute("title", "Asia/Tokyo")
    expect(page.locator(".quota")).not_to_contain_text("GMT+9")
    rows = page.locator(".quota .window")
    expect(rows.first).to_contain_text("0%")
    expect(rows.first.get_by_role("img")).to_have_accessible_name("0% quota left · 50% of window left at observation")
    assert rows.first.locator(".tick").evaluate("e => e.style.left") == "50%"
    expect(rows.last).to_contain_text("Pace unavailable")
    expect(rows.last.locator(".tick")).to_have_count(0)


@pytest.fixture
def weekly_quota(opened):
    bodies = feeds()
    at = bodies["snapshot"]["at"]
    reset = at + 84 * 3600
    bodies["snapshot"]["quota"] = dict(at=at, windows=[[72, reset, 10080], [31, at+9000, 300]])
    rows = opened(bodies=bodies, timezone_id="UTC").locator(".quota .window")
    return rows, datetime.fromtimestamp(reset, timezone.utc)


def test_weekly_label_keeps_the_reported_reset_pace_and_other_windows(weekly_quota):
    rows, stamp = weekly_quota
    expect(rows).to_have_count(2)
    expect(rows.first.locator("span").first).to_have_text("5h")
    expect(rows.last.locator("span").first).to_have_text("Weekly")
    expect(rows.last.locator(".reset")).to_have_text(
        f"Reset {stamp:%b} {stamp.day}, {stamp.hour % 12 or 12}:{stamp:%M %p}")
    expect(rows.last.get_by_role("img")).to_have_accessible_name(
        "72% quota left · 50% of window left at observation")


def test_missing_invalid_or_stale_pace_never_creates_a_marker(opened):
    for age, reset, minutes in [(0, None, 300), (0, 40000, 300), (0, 100, 0), (3600, 7200, 300)]:
        bodies = feeds()
        at = bodies["snapshot"]["at"] - age
        bodies["snapshot"]["quota"] = dict(at=at, windows=[[62, at+reset if reset else None, minutes]])
        page = opened(bodies=bodies)
        expect(page.locator(".quota")).to_contain_text("Pace unavailable")
        expect(page.locator(".tick")).to_have_count(0)

def test_window_expires_and_removes_its_marker_without_another_read(opened):
    bodies = feeds()
    at = bodies["snapshot"]["at"]
    bodies["snapshot"]["quota"] = dict(at=at, windows=[[61, at+60, 300]])
    page = opened(bodies=bodies)
    page.clock.install()
    page.reload()
    expect(page.locator(".tick")).to_have_count(1)
    page.clock.run_for(61000)
    expect(page.locator(".tick")).to_have_count(0)
    expect(page.locator(".quota")).to_contain_text("Codex · Unavailable")
    expect(page.locator(".quota")).to_contain_text("Observed")

def test_goal_dialog_preserves_epic_progress_and_suppresses_private_fields(opened):
    bodies = feeds()
    snap = bodies["snapshot"]
    snap["items"][1].update(parent=8, title="private work")
    snap["items"].extend([item(8, "running", snap["at"], kind="epic", parent=1),
                          item(9, "landed", snap["at"], parent=8)])
    page = opened(bodies=bodies)
    wait_for_live(page)
    page.locator("#toggle-g1").press("Space")
    modal = page.locator("#goal-modal")
    expect(modal).to_contain_text("1 of 3 landed")
    expect(modal.locator("#item-8")).to_contain_text("1 / 2 landed · 50%")
    expect(modal.locator("#item-2")).to_contain_text("Epic #8")
    expect(modal).not_to_contain_text("private work")
    expect(modal.locator("#item-9")).to_be_visible()


def test_a_goal_opened_during_a_refresh_closes_when_new_data_arrives(opened):
    page = opened()
    expect(page.locator("#refresh")).to_have_text("Refresh")
    held = []
    page.route(FIXTURE_ORIGIN + "/__looks/live", lambda route: held.append(route))
    with page.expect_request(FIXTURE_ORIGIN + "/__looks/live"):
        page.locator("#refresh").click()
    page.locator("#toggle-g1").click()
    expect(page.locator("#goal-modal")).to_be_visible()
    held[0].fulfill(body=json.dumps(page.bodies["live"]), content_type="application/json")
    expect(page.locator("#goal-modal")).to_be_hidden()
    expect(page.locator("#toggle-g1")).to_be_focused()


def test_phone_summary_marks_an_old_quota_reading_as_stale(opened):
    bodies = feeds()
    at = bodies["snapshot"]["at"]
    bodies["snapshot"]["quota"] = dict(at=at-86400, windows=[[62, at+3600, 10080]])
    page = opened(bodies=bodies, viewport=PHONE)
    expect(page.locator("#activity-summary")).to_contain_text("Codex 62% left · Stale")


def test_goal_dialog_returns_focus_after_the_layout_changes_under_it(opened):
    page = opened()
    wait_for_live(page)
    page.locator("#toggle-g1").click()
    page.set_viewport_size(PHONE)
    expect(page.locator(".tabs.panel")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#toggle-g1")).to_be_focused()
