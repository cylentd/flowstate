"""The approved Project Dashboard and Lead Status at the real page's routes (#1721). Offline fixtures.

Run: python -m pytest scripts/test_looks_dash_page.py
"""
import copy
import json
import time
from contextlib import ExitStack
from datetime import datetime, timezone

import pytest

from looks_browser_fixture import FIXTURE_ORIGIN, fixture_page, launch_fixture_browser, serve_assets

PAGE = FIXTURE_ORIGIN + "/flowstate/index.html"
DESKTOP, PHONE = {"width": 1500, "height": 920}, {"width": 390, "height": 844}
HOSTILE = '<img src=x onerror="window.pwned=1">'
# Every visible control under the 44px touch target, by id.
SMALL = """() => [...document.querySelectorAll('#dash :is(button,a,select,summary)')]
  .filter(e => e.offsetHeight && (e.offsetWidth < 44 || e.offsetHeight < 44)).map(e => e.id || e.outerHTML)"""


def iso(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat()


def item(item_id, state, at, **more):
    return dict(scope="flowstate", at=at, id=item_id, state=state, **more)


def feeds(age=0):
    at = int(time.time()) - age
    then = at - 3600
    items = [item(1, "running", then, kind="goal"), item(2, "running", then, parent=1),
             item(3, "needs-david", then, parent=1, updated=then, asked=then),
             item(4, "blocked", then), dict(item(5, "queued", then), scope="calendar")]
    block = dict(key="flowstate", lead=dict(state="live"), running=[dict(id=2, state="running")], queued_count=0,
                 next_ask=dict(id=3, waiting=1), workers=[dict(task=2, stage="build", started=at - 600)])
    card = dict(id=3, repo="flowstate", project="flowstate", title="Pick the arena light", question="Which light?",
                game=dict(key="flowstate", name="Flowstate", slot=0), updated=iso(then), age_hours=1, captures=[],
                options=[dict(key="a", text="Warm", effect="", cost="", recommended=True, why="")])
    live = dict(generated=iso(at), keys=[block], alarms=[], answered=[], review=None,
                open=[dict(id=3, repo="flowstate", updated=then, stale=False)])
    return dict(snapshot=dict(at=at, items=items, machines=dict(flowstate="PC"), workers=[], quota=None),
                live=live, api=dict(generated=iso(at), open=[card], answered=[]))


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        with launch_fixture_browser(playwright) as running:
            yield running


def answering(bodies, name):
    return lambda route: route.fulfill(body=json.dumps(bodies[name]), content_type="application/json")


@pytest.fixture
def opened(browser):
    with ExitStack() as pages:
        def make(query="?view=dashboard", bodies=None, viewport=DESKTOP, timezone_id=None):
            page = pages.enter_context(fixture_page(browser, viewport=viewport, timezone_id=timezone_id))
            page.bodies = copy.deepcopy(bodies or feeds())
            for name in page.bodies:
                page.route(FIXTURE_ORIGIN + "/__looks/" + name, answering(page.bodies, name))
            serve_assets(page, FIXTURE_ORIGIN + "/flowstate/")
            page.goto(PAGE + query)
            return page

        yield make


def test_questions_stays_the_default_and_reads_no_dashboard_feed(opened):
    from playwright.sync_api import expect
    asked = []
    page = opened("#3")
    page.on("request", lambda request: asked.append(request.url))
    page.goto(PAGE + "#3")
    page.reload()
    expect(page.get_by_role("heading", name="Pick the arena light")).to_be_visible()
    expect(page.locator("#dash")).to_be_hidden()
    assert not [url for url in asked if url.endswith("/__looks/snapshot")]


@pytest.mark.parametrize("query,heading", [("?view=dashboard", "Project Dashboard"), ("?view=status", "Lead Status"),
                                           ("#dashboard", "Project Dashboard"), ("#status", "Lead Status")])
def test_new_and_old_links_open_their_view(opened, query, heading):
    from playwright.sync_api import expect
    page = opened(query)
    expect(page.locator("#dash h1")).to_have_text(heading)
    expect(page.locator("header.top")).to_be_hidden()
    assert page.url.startswith(PAGE + "?view=")


def test_answer_opens_that_exact_question_and_back_returns_to_it(opened):
    from playwright.sync_api import expect
    page = opened()
    answer = page.locator("#answer-3-rank")
    expect(answer).to_have_attribute("href", "/flowstate/index.html#3")
    answer.click()
    expect(page.locator("body")).to_have_attribute("data-view", "questions")
    expect(page.locator(".card h1")).to_have_text("Pick the arena light")
    assert page.url == PAGE + "#3"
    page.go_back()
    expect(page.locator("#answer-3-rank")).to_be_focused()


def test_navigation_goes_both_ways_from_the_keyboard(opened):
    from playwright.sync_api import expect
    page = opened("")
    page.locator("#view-status").press("Enter")
    expect(page.locator("#nav-status")).to_be_focused()
    page.locator("#nav-dashboard").press("Enter")
    expect(page.locator("#dash h1")).to_have_text("Project Dashboard")
    page.locator("#nav-questions").press("Enter")
    expect(page.locator("#view-questions")).to_be_focused()
    expect(page.locator("#dash")).to_be_hidden()


def test_picking_a_scope_shows_its_work_only(opened):
    from playwright.sync_api import expect
    page = opened()
    page.locator("#scope").select_option("calendar")
    expect(page.locator(".progress")).to_contain_text("Unmapped work")
    expect(page.locator(".progress")).not_to_contain_text("#1")
    expect(page.locator("#scope")).to_be_focused()


def test_a_nested_pick_keeps_its_goal_and_reaches_its_lead_and_back(opened):
    from playwright.sync_api import expect
    page = opened()
    page.locator("#toggle-g1").click()
    page.locator("#item-2").click()
    page.locator("#lead-2").click()
    expect(page.locator(".leadBlock.current .worker")).to_contain_text("#2 \u00b7 Running \u00b7 flowstate")
    expect(page.locator(".leadBlock.current .worker")).to_contain_text("Unavailable")
    page.locator("#return-2").click()
    expect(page.locator("#selected-2")).to_be_focused()


def test_nudge_only_drafts_and_sends_nothing(opened):
    from playwright.sync_api import expect
    posted = []
    page = opened()
    page.on("request", lambda request: posted.append(request.method) if request.method != "GET" else None)
    page.locator("#nudge-4-rank").click()
    assert "#4" in page.locator("dialog #draft").input_value()
    page.keyboard.press("Escape")
    expect(page.locator("#nudge-4-rank")).to_be_focused()
    assert posted == []


def test_waiting_on_owner_names_a_decision_by_number_status_and_repo(opened):
    from playwright.sync_api import expect
    bodies = feeds()
    bodies["snapshot"]["items"][2].update(title="Pick the arena light", question="Which light?")
    page = opened("?view=status", bodies)
    waiting = page.locator(".leadBlock.current .summary .rust")
    expect(waiting).to_contain_text("#3 \u00b7 Waiting on Owner \u00b7 flowstate")
    expect(page.locator("#dash")).not_to_contain_text("Pick the arena light")
    expect(page.locator("#dash")).not_to_contain_text("Which light?")


def test_ledger_text_is_not_drawn_and_a_hostile_repo_name_stays_text(opened):
    from playwright.sync_api import expect
    bodies = feeds()
    bodies["snapshot"]["items"][3].update(scope=HOSTILE, title="Hostile title")
    page = opened(bodies=bodies)
    page.locator("#scope").select_option(HOSTILE)
    expect(page.locator("#scope option:checked")).to_have_text(HOSTILE)
    expect(page.locator(".goal-scope")).to_have_text(HOSTILE)
    expect(page.locator("#dash")).not_to_contain_text("Hostile title")
    assert page.evaluate("window.pwned") is None
    assert page.locator("#dash img").count() == 0


def test_old_feeds_are_called_stale_and_stop_answers_and_nudges(opened):
    from playwright.sync_api import expect
    page = opened(bodies=feeds(age=3600))
    expect(page.locator("#dash aside[role=alert]")).to_have_text("Live feeds stale")
    expect(page.locator("#refresh")).to_have_text("Retry")
    expect(page.locator("#paused-3-rank")).to_be_disabled()
    expect(page.locator("#nudge-4-rank")).to_be_disabled()


def test_a_failed_feed_says_unavailable_and_retry_recovers(opened):
    from playwright.sync_api import expect
    page = opened(bodies=feeds())
    page.unroute(FIXTURE_ORIGIN + "/__looks/live")
    page.locator("#refresh").click()
    expect(page.locator("#dash aside[role=alert]")).to_contain_text("Refresh failed")
    page.route(FIXTURE_ORIGIN + "/__looks/live", answering(page.bodies, "live"))
    page.locator("#refresh").click()
    expect(page.locator("#dash aside[role=alert]")).to_have_count(0)
    expect(page.locator("#refresh")).to_be_focused()


def test_quota_that_is_not_observed_reads_unavailable(opened):
    from playwright.sync_api import expect
    page = opened()
    expect(page.locator(".quota")).to_contain_text("Codex · Unavailable")
    expect(page.locator(".quota")).to_contain_text("Claude · Unavailable")


@pytest.mark.parametrize("view,words", [("dashboard", "No work in scope"), ("status", "No work in scope")])
def test_an_empty_ledger_says_so(opened, view, words):
    from playwright.sync_api import expect
    at = int(time.time())
    bodies = {"snapshot": dict(at=at, items=[], machines={}, workers=[], quota=None),
              "live": dict(generated=iso(at), keys=[], alarms=[], open=[], answered=[], review=None),
              "api": dict(generated=iso(at), open=[], answered=[])}
    page = opened("?view=" + view, bodies=bodies)
    expect(page.locator("#dash")).to_contain_text(words)
    expect(page.locator("#dash")).not_to_contain_text("undefined")


@pytest.mark.parametrize("viewport", [DESKTOP, PHONE], ids=["desktop", "phone"])
@pytest.mark.parametrize("view", ["dashboard", "status"])
def test_each_view_fits_with_full_size_targets(opened, viewport, view):
    from playwright.sync_api import expect
    page = opened("?view=" + view, viewport=viewport)
    expect(page.locator("#refresh")).to_have_text("Refresh")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.evaluate(SMALL) == []


def test_resizing_across_the_breakpoint_rerenders_without_a_reload(opened):
    from playwright.sync_api import expect
    page = opened()
    expect(page.locator("#toggle-g1")).to_have_attribute("aria-haspopup", "dialog")
    page.evaluate("window.kept = 1")
    page.set_viewport_size(PHONE)
    expect(page.locator(".tabs.panel")).to_be_visible()
    expect(page.locator("#toggle-alltoggle-g1")).to_have_count(0)
    page.locator("#toggle-g1").click()
    expect(page.locator("#goal-modal #item-2")).to_contain_text("Running")
    expect(page.locator("#goal-modal")).to_contain_text("flowstate")
    assert page.evaluate("window.kept") == 1


def test_switching_views_adds_no_second_listener(opened):
    from playwright.sync_api import expect
    page = opened()
    for target in ("#nav-status", "#nav-questions", "#view-dashboard"):
        page.locator(target).click()
    page.locator("#toggle-g1").click()
    expect(page.locator("#goal-modal")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#goal-modal")).to_be_hidden()
    expect(page.locator("#toggle-g1")).to_be_focused()
    page.locator('.bar[aria-label^="flowstate"]').last.click()
    expect(page.locator(".receipts")).to_be_visible()


def test_the_questions_stylesheet_does_not_crush_the_landed_chart(opened):
    page = opened()
    day = page.locator("#dash .bar").first
    day.wait_for(state="attached")
    style = "e => [getComputedStyle(e).overflow, getComputedStyle(e).backgroundColor]"
    assert day.evaluate(style) == ["visible", "rgba(0, 0, 0, 0)"]


def test_a_selected_goal_with_no_children_renders_on_desktop(opened):
    from playwright.sync_api import expect
    bodies, errors = feeds(), []
    bodies["snapshot"]["items"].append(item(9, "blocked", bodies["snapshot"]["at"] - 60, kind="goal"))
    page = opened(bodies=bodies)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.locator("#issue-9").click()
    expect(page.locator("#selected-9")).to_contain_text("#9 \u00b7 Blocked \u00b7 flowstate")
    assert errors == []


@pytest.mark.parametrize("start,alias,heading", [("", "#status", "Lead Status"), ("", "#dashboard", "Project Dashboard"),
                                                 ("?view=dashboard", "#status", "Lead Status")])
def test_an_old_link_followed_in_place_renders_its_view_with_data(opened, start, alias, heading):
    from playwright.sync_api import expect
    page = opened(start)
    page.wait_for_load_state("networkidle")
    page.evaluate("hash => { location.hash = hash }", alias)
    expect(page.locator("#dash h1")).to_have_text(heading)
    expect(page.locator("#refresh")).to_have_text("Refresh")  # the live feed has landed and re-rendered
    expect(page.locator("#dash")).to_contain_text("#3 \u00b7 Waiting on Owner")


def test_mock_questions_never_reach_live_dashboard_data(opened):
    from playwright.sync_api import expect
    asked = []
    page = opened("?mock&view=dashboard")
    page.on("request", lambda request: asked.append(request.url))
    page.reload()
    page.wait_for_load_state("networkidle")
    expect(page.locator("#view-dashboard")).to_be_hidden()
    expect(page.locator("#view-status")).to_be_hidden()
    expect(page.locator("#dash")).to_be_hidden()
    assert not [url for url in asked if "/__looks/" in url]


def test_quota_shows_what_is_left_its_reset_and_drops_passed_windows(opened):
    from playwright.sync_api import expect
    bodies = feeds()
    bodies["snapshot"]["quota"] = dict(at=bodies["snapshot"]["at"], windows=[[62, 2000000000, 300], [5, 1000, 300]])
    page = opened(bodies=bodies, timezone_id="America/Los_Angeles")
    expect(page.locator(".quota .window")).to_contain_text("62%")
    expect(page.locator(".quota .window")).to_contain_text("May 17, 8:33 PM")
    assert "PDT" in page.locator(".quota .window").inner_text() + page.locator(".local-zone:visible").inner_text()
    expect(page.locator(".quota")).to_contain_text("Observed")
    expect(page.locator(".quota")).not_to_contain_text("5%")


def test_quota_distinguishes_the_repeated_hour_in_viewer_time(opened):
    from datetime import datetime
    from playwright.sync_api import expect
    before = int(datetime.fromisoformat("2031-11-02T05:30:00+00:00").timestamp())
    bodies = feeds()
    bodies["snapshot"]["quota"] = dict(at=before, windows=[[71, before+3600, 300]])
    page = opened(bodies=bodies, timezone_id="America/New_York")
    expect(page.locator(".quota")).to_contain_text("Observed Nov 2, 1:30 AM EDT")
    expect(page.locator(".quota")).to_contain_text("Nov 2, 1:30 AM EST")


def test_a_worker_and_lead_seen_on_this_pc_say_so(opened):
    from playwright.sync_api import expect
    bodies = feeds()
    started = bodies["snapshot"]["at"] - 600
    bodies["snapshot"]["workers"] = [dict(scope="flowstate", id=2, started=started, local=True)]
    page = opened("?view=status", bodies=bodies)
    expect(page.locator(".worker")).to_contain_text("PC \u00b7 checkout")
    expect(page.locator(".leadBlock .heading").first).to_contain_text("PC")


def test_bottlenecks_rank_owner_then_alarms_then_blocked(opened):
    from playwright.sync_api import expect
    bodies = feeds()
    bodies["live"]["alarms"] = [dict(kind="idle_ready_work", item_id=2)]
    page = opened(bodies=bodies)
    expect(page.locator(".issues .issue")).to_have_count(3)
    ids = page.locator(".issues .issue").evaluate_all("rows => rows.map(e => e.id)")
    assert ids == ["issue-3", "issue-2", "issue-4"]


def test_a_landed_bar_opens_its_receipts(opened):
    from playwright.sync_api import expect
    bodies = feeds()
    bodies["snapshot"]["items"].append(item(6, "landed", bodies["snapshot"]["at"] - 1))
    page = opened(bodies=bodies)
    expect(page.locator("#refresh")).to_have_text("Refresh")  # the live refresh has finished re-rendering the chart
    page.locator('#dash .bar[aria-label^="flowstate"]').last.press("Enter")
    expect(page.locator(".receipts")).to_contain_text("#6 \u00b7 Landed \u00b7 flowstate")


@pytest.mark.parametrize("view", ["dashboard", "status"])
def test_the_dashboard_reads_only_the_snapshot_and_the_text_free_live_feed(opened, view):
    from playwright.sync_api import expect
    asked = []
    page = opened("?view=" + view)
    expect(page.locator("#refresh")).to_have_text("Refresh")
    page.on("request", lambda request: asked.append(request.url.split("/__looks/")[-1]))
    page.locator("#refresh").click()
    expect(page.locator("#refresh")).to_have_text("Refresh")
    assert [name for name in asked if name in ("snapshot", "live", "status", "dashboard")] == ["snapshot", "live"]


def test_closing_a_nudge_from_the_keyboard_returns_focus(opened):
    from playwright.sync_api import expect
    page = opened()
    expect(page.locator("#nudge-4-rank")).to_be_enabled()
    page.locator("#nudge-4-rank").press("Enter")
    expect(page.locator("dialog #draft")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#nudge-4-rank")).to_be_focused()


def test_a_failed_refresh_keeps_the_last_good_work_on_screen(opened):
    from playwright.sync_api import expect
    page = opened()
    expect(page.locator(".issues")).to_contain_text("#3 \u00b7 Waiting on Owner")
    page.unroute(FIXTURE_ORIGIN + "/__looks/live")
    page.locator("#refresh").click()
    expect(page.locator("#dash aside[role=alert]")).to_contain_text("Showing stale data")
    expect(page.locator(".issues")).to_contain_text("#3 \u00b7 Waiting on Owner")
    expect(page.locator(".progress")).to_contain_text("#1 \u00b7 Running \u00b7 flowstate")


# The fixture card's free text, and everywhere a page can hold it: hidden elements, form values, labels.
ITEM_TEXT = ("Pick the arena light", "Which light?", "Warm", "Make it blue")
HELD = """() => document.body.textContent + [...document.querySelectorAll('textarea,input')].map(e => e.value).join()
  + [...document.querySelectorAll('[aria-label],[alt]')].map(e => e.getAttribute('aria-label') + e.alt).join()"""


def holds(page):
    held = page.evaluate(HELD)
    return [text for text in ITEM_TEXT if text in held]


def questions_reads(page):
    """Requests to the Questions feed past one refresh interval, plus the tab becoming visible again."""
    asked = []
    page.on("request", lambda request: asked.append(request.url))
    page.clock.run_for(61000)
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_load_state("networkidle")
    return [url for url in asked if url.endswith("/__looks/api")]


@pytest.mark.parametrize("view", ["dashboard", "status"])
def test_a_dashboard_view_never_asks_for_the_questions_feed_or_holds_its_text(opened, view):
    asked = []
    page = opened("?view=" + view)
    page.clock.install()
    page.on("request", lambda request: asked.append(request.url))
    page.reload()
    assert questions_reads(page) == []
    assert not [url for url in asked if url.endswith("/__looks/api")]
    assert holds(page) == []


def typing_an_answer(opened):
    page = opened("")
    page.clock.install()
    page.reload()
    page.get_by_role("button", name="Something else").click()
    page.locator(".other textarea").fill("Make it blue")
    return page


def test_leaving_questions_drops_its_text_and_stops_reading_its_feed(opened):
    page = typing_an_answer(opened)
    page.locator("#view-dashboard").click()
    assert questions_reads(page) == []
    assert holds(page) == []


def test_coming_back_to_questions_restores_the_card_and_typed_answer(opened):
    from playwright.sync_api import expect
    page = typing_an_answer(opened)
    page.locator("#view-dashboard").click()
    page.locator("#nav-questions").click()
    expect(page.locator(".card h1")).to_have_text("Pick the arena light")
    expect(page.locator(".other textarea")).to_have_value("Make it blue")
    page.go_back()
    expect(page.locator("#dash")).to_be_visible()
    assert holds(page) == []
