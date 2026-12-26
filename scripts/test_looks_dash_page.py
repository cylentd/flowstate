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
# The page hides its art when the computer asks for less transparency, which GitHub's Mac runner does.
HOST_MEDIA = {"features": [{"name": "prefers-reduced-transparency", "value": "no-preference"}]}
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
            page.context.new_cdp_session(page).send("Emulation.setEmulatedMedia", HOST_MEDIA)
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
    expect(page.locator("#refresh")).to_have_text("Refresh")  # the first live feed resets the picked item
    page.locator("#toggle-g1").click()
    page.locator("#item-2").click()
    page.locator("#lead-2").click()
    expect(page.locator(".leadBlock.current .worker")).to_contain_text("#2 \u00b7 Running \u00b7 flowstate")
    expect(page.locator(".leadBlock.current .worker")).to_contain_text("Machine unknown")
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
    expect(page.locator("#refresh")).to_have_text("Refresh")  # a finished refresh closes the goal pop-up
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
    expect(page.locator("#refresh")).to_have_text("Refresh")  # a finished refresh closes the goal pop-up
    page.locator("#toggle-g1").click()
    expect(page.locator("#goal-modal")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#goal-modal")).to_be_hidden()
    expect(page.locator("#toggle-g1")).to_be_focused()
    page.locator('.bar[aria-label^="flowstate"]').last.click()
    expect(page.locator(".receipts")).to_be_visible()


def test_the_questions_stylesheet_does_not_crush_the_landed_chart(opened):
    from playwright.sync_api import expect
    page = opened()
    # The live feed replaces the snapshot bars. Read styles on the final chart.
    expect(page.locator("#refresh")).to_have_text("Refresh")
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
    expect(page.locator("#refresh")).to_have_text("Refresh")  # the first live feed resets the picked item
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
    page = opened("?view=status", bodies=worker_feeds(local=True))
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


def worker_feeds(**worker):
    bodies = feeds()
    bodies["live"]["keys"][0]["workers"][0].update(worker)
    return bodies


@pytest.mark.parametrize("machine,shown", [("Mac", "Mac"), ("unknown", "Machine unknown")])
def test_a_worker_row_names_its_recorded_machine(opened, machine, shown):
    from playwright.sync_api import expect
    page = opened("?view=status", bodies=worker_feeds(machine=machine))
    expect(page.locator(".worker .machine-name")).to_have_text(shown)


def test_a_lead_that_cannot_dispatch_says_why_beside_its_state(opened):
    from playwright.sync_api import expect
    bodies = feeds()
    bodies["live"]["keys"][0]["lead"]["blocked"] = ["checkpoint not restored", HOSTILE]
    page = opened("?view=status", bodies=bodies)
    expect(page.locator(".leadBlock.current .heading .cannot")).to_have_text("Cannot dispatch · checkpoint not restored")


def running_feeds():
    bodies = feeds()
    snap, live = bodies["snapshot"], bodies["live"]
    snap["items"].extend(item(n, "running", snap["at"], parent=1) for n in (6, 7))
    live["keys"][0]["running"].extend(dict(id=n, state="running") for n in (1, 6, 7))
    live["alarms"] = [dict(kind="stale_running", item_id=6), dict(kind="unowned_running", item_id=7)]
    return bodies


def test_goal_rows_and_bottlenecks_count_the_same_three_running_groups(opened):
    from playwright.sync_api import expect
    page = opened(bodies=running_feeds())
    for words in ("1 moving", "1 silent", "1 no owner"):
        expect(page.locator("#toggle-g1")).to_contain_text(words)
        expect(page.locator(".issues .running-split")).to_contain_text(words)


@pytest.mark.parametrize("group,title,number", [("moving", "Moving · 1", 2), ("silent", "Silent · 1", 6),
                                                ("no-owner", "No owner · 1", 7)])
def test_the_lead_row_lists_each_running_item_under_its_group(opened, group, title, number):
    from playwright.sync_api import expect
    page = opened("?view=status", bodies=running_feeds())
    box = page.locator(".leadBlock.current .run-" + group)
    expect(box.locator("h4")).to_have_text(title)
    expect(box).to_contain_text(f"#{number} ")


@pytest.mark.parametrize("stopped, started", [([6], []), ([], [8])],
                         ids=["stopped_after_the_snapshot", "started_after_the_snapshot"])
def test_a_scope_whose_feeds_disagree_on_running_work_shows_no_split(opened, stopped, started):
    from playwright.sync_api import expect
    bodies = running_feeds()
    running = bodies["live"]["keys"][0]["running"]
    for number in stopped:
        running.remove(dict(id=number, state="running"))
    for number in started:
        bodies["snapshot"]["items"].append(item(number, "queued", bodies["snapshot"]["at"], parent=1))
        running.append(dict(id=number, state="running"))
    page = opened(bodies=bodies)
    expect(page.locator("#toggle-g1")).to_contain_text("Running unavailable")
    expect(page.locator(".issues .running-split")).to_have_text("Running: unavailable while the feeds differ")
    page.locator("#nav-status").click()
    expect(page.locator(".leadBlock.current .summary>div").first).to_have_text("In progressUnavailable")


def test_the_dashboard_summary_line_counts_remote_workers_only(opened):
    from playwright.sync_api import expect
    bodies = worker_feeds(machine="Mac")
    block = bodies["live"]["keys"][0]
    block["workers"].append(dict(task=2, stage="qa", started=block["workers"][0]["started"], machine="unknown"))
    block["lead"]["blocked"] = ["retired"]
    page = opened(bodies=bodies)
    expect(page.locator(".issues .fleet")).to_have_text("Workers: 1 on Mac · 1 machine unknown")


def blocked_feeds(bodies=None):
    bodies = bodies or feeds()
    bodies["live"]["keys"][0]["lead"]["blocked"] = ["checkpoint not restored"]
    return bodies


def test_a_lead_that_cannot_dispatch_is_its_own_warning_bottleneck(opened):
    from playwright.sync_api import expect
    page = opened(bodies=blocked_feeds(running_feeds()))
    row = page.locator(".issues li.stuck")
    expect(row.locator(".identity")).to_have_text("flowstate Lead · Cannot dispatch")
    expect(row.locator("small")).to_have_text("checkpoint not restored")
    expect(row.locator(".identity use")).to_have_attribute("href", "#glyph-warning")
    amber = page.locator(".running-split .warn").first.evaluate("e => getComputedStyle(e).color")
    expect(row.locator(".identity")).to_have_css("color", amber)


@pytest.mark.parametrize("viewport", [DESKTOP, PHONE])
def test_the_cannot_dispatch_bottleneck_opens_that_lead_status(opened, viewport):
    from playwright.sync_api import expect
    page = opened(bodies=blocked_feeds(), viewport=viewport)
    page.get_by_role("button", name="Open flowstate Lead Status").click()
    expect(page.locator("#dash h1")).to_have_text("Lead Status")
    expect(page.locator(".leadBlock.current")).to_be_focused()


def test_the_bottleneck_count_includes_the_cannot_dispatch_row(opened):
    from playwright.sync_api import expect
    page = opened(bodies=blocked_feeds())
    expect(page.locator(".issues li")).to_have_count(3)
    expect(page.locator("#jump-issues")).to_have_text("Bottlenecks · 3")


def test_a_cannot_dispatch_row_alone_is_not_called_no_bottlenecks(opened):
    from playwright.sync_api import expect
    bodies = blocked_feeds()
    bodies["snapshot"]["items"] = bodies["snapshot"]["items"][:2]
    bodies["live"]["open"] = bodies["api"]["open"] = []
    bodies["live"]["keys"][0]["next_ask"] = None
    page = opened(bodies=bodies)
    expect(page.locator(".issues li")).to_have_count(1)
    expect(page.locator(".issues ol")).not_to_contain_text("No bottlenecks")


@pytest.mark.parametrize("number", [6, 7, 2])
def test_a_delivered_worker_says_only_that_its_report_arrived(opened, number):
    from playwright.sync_api import expect
    bodies = running_feeds()
    bodies["live"]["keys"][0]["workers"][0].update(task=number, delivered=True)
    page = opened("?view=status", bodies=bodies)
    expect(page.locator(".worker .state")).to_have_text("Report delivered")
    expect(page.locator(".worker .state")).to_have_class("state")


@pytest.mark.parametrize("number", [6, 7])
def test_a_worker_row_item_line_keeps_the_ledger_state(opened, number):
    from playwright.sync_api import expect
    bodies = running_feeds()
    bodies["live"]["keys"][0]["workers"][0].update(task=number)
    page = opened("?view=status", bodies=bodies)
    expect(page.locator(".worker strong")).to_contain_text(f"Item #{number} · Running")
    expect(page.locator(".worker .state")).to_have_class("state")


@pytest.mark.parametrize("group,number,word", [("silent", 6, "Silent"), ("no-owner", 7, "No owner")])
def test_quiet_item_lines_name_their_group_instead_of_running(opened, group, number, word):
    from playwright.sync_api import expect
    page = opened(bodies=running_feeds())
    line = f"Item #{number} · {word} · flowstate"
    expect(page.locator(f"#issue-{number} .identity")).to_contain_text(f"Item #{number} · {word}")
    page.locator("#toggle-g1").click()
    expect(page.locator(f"#goal-modal #item-{number} span").nth(1)).to_have_text(word)
    page.locator("#close-goal").click()
    page.locator("#nav-status").click()
    expect(page.locator(f".leadBlock.current .run-{group} p")).to_contain_text(line)


DOT_DROPS = """e => { const text = e.firstChild, dot = text.data.indexOf('·')
  const top = at => { const range = document.createRange(); range.setStart(text, at); range.setEnd(text, at + 1)
    return range.getBoundingClientRect().top }
  return top(dot) - top(text.data.lastIndexOf('record', dot) + 5) }"""


@pytest.mark.parametrize("width", [1280, 390])
def test_the_no_owner_reason_never_starts_a_line_with_its_dot(opened, width):
    page = opened("?view=status", bodies=running_feeds(), viewport={"width": width, "height": 900})
    reason = page.locator(".leadBlock.current .run-no-owner .signal")
    assert reason.evaluate(DOT_DROPS) == 0


def test_the_phone_cannot_dispatch_title_never_starts_a_line_with_its_dot(opened):
    page = opened(bodies=blocked_feeds(), viewport=PHONE)
    title = page.locator(".issues li.stuck .identity")
    assert title.evaluate("""e => { const text = [...e.childNodes].find(n => n.textContent.includes('·'))
      const at = text.data.indexOf('·'), range = document.createRange()
      const top = i => { range.setStart(text, i); range.setEnd(text, i + 1); return range.getBoundingClientRect().top }
      return top(at) - top(text.data.lastIndexOf('Lead', at) + 3) }""") == 0


def test_the_phone_waiting_line_stays_with_its_item(opened):
    page = opened(viewport=PHONE)
    context = page.locator("#issue-3 .context").bounding_box()
    waiting = page.locator("#issue-3 small").bounding_box()
    assert waiting["y"] - (context["y"] + context["height"]) <= 8


def test_a_live_pc_lead_reads_lead_on_pc_and_its_block_is_a_warning(opened):
    from playwright.sync_api import expect
    bodies = feeds()
    bodies["live"]["keys"][0]["lead"]["blocked"] = ["retired"]
    page = opened("?view=status", bodies=bodies)
    expect(page.locator(".leadBlock.current .lead-where")).to_have_text("Lead on PC")
    expect(page.locator(".leadBlock.current .cannot use")).to_have_attribute("href", "#glyph-warning")


@pytest.mark.parametrize("words,icon", [("1 moving", "running"), ("1 silent", "clock"), ("1 no owner", "no-owner")])
def test_silent_and_ownerless_work_never_wear_the_moving_icon(opened, words, icon):
    from playwright.sync_api import expect
    page = opened(bodies=running_feeds())
    expect(page.locator(f'#toggle-g1 .state-count[title="{words}"] use')).to_have_attribute("href", "#glyph-" + icon)


PHONE_PICKER = """() => {
  const select = document.querySelector('#scope'), probe = select.cloneNode(true)
  probe.style.cssText = 'width:max-content;min-width:0;flex:none;position:absolute'
  select.parentElement.append(probe)
  const needed = probe.offsetWidth
  probe.remove()
  return {cut: needed - select.offsetWidth, gutter: innerWidth - select.getBoundingClientRect().right}
}"""


@pytest.mark.parametrize("view", ["dashboard", "status"])
def test_the_phone_scope_picker_shows_all_scopes_inside_the_gutter(opened, view):
    page = opened("?view=" + view, viewport=PHONE)
    page.locator("#scope").select_option("All scopes")
    layout = page.evaluate(PHONE_PICKER)
    assert layout["cut"] <= 0
    assert layout["gutter"] >= 16


def test_a_phone_worker_card_adds_no_separator_after_its_goal(opened):
    from playwright.sync_api import expect
    page = opened("?view=status", viewport=PHONE)
    context = page.locator(".worker .context")
    expect(context).to_be_visible()
    assert context.evaluate("e => getComputedStyle(e, '::after').content") == "none"


def test_a_worker_start_time_stays_on_one_line(opened):
    from playwright.sync_api import expect
    page = opened("?view=status", viewport={"width": 1280, "height": 900})
    started = page.locator(".worker .started")
    expect(started).to_be_visible()
    assert started.evaluate("e => e.getClientRects().length === 1 && e.offsetHeight < 30")
