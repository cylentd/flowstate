"""The Timetable at the real page's routes, over invented feeds and an offline browser (#2333).

Run: python -m pytest scripts/test_looks_timetable.py
"""
import copy
import json
import re
import time
from contextlib import ExitStack
from datetime import datetime

import pytest
from playwright.sync_api import expect

import test_looks_timetable_feeds as made
from looks_browser_fixture import FIXTURE_ORIGIN, fixture_page, launch_fixture_browser, serve_assets
from test_looks_timetable_feeds import HOUR, MINUTE, ask, feed, row, run

PAGE = FIXTURE_ORIGIN + "/flowstate/index.html"
TIMETABLE = "?view=timetable"
DESKTOP, PHONE = {"width": 1500, "height": 920}, {"width": 390, "height": 844}
SIZES = pytest.mark.parametrize("viewport", [DESKTOP, PHONE], ids=["desktop", "phone"])
HOSTILE = '<img src=x onerror="window.pwned=1">'
CARD_TEXT = ("Which light?", "Warm", "Make it blue")  # the Questions card's own words, apart from its title
QUESTIONS = dict(generated="2026-12-04T18:00:00Z", answered=[], open=[dict(
    id=3, repo="orchard", project="orchard", title="Pick the arena light", question="Which light?",
    game=dict(key="orchard", name="Orchard", slot=0), updated="2026-12-04T18:00:00Z", age_hours=1, captures=[],
    options=[dict(key="a", text="Warm", effect="", cost="", recommended=True, why="")])])


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright, launch_fixture_browser(playwright) as running:
        yield running


@pytest.fixture
def now():
    return int(time.time())


@pytest.fixture
def opened(browser, now):
    with ExitStack() as pages:
        def make(query=TIMETABLE, snapshot=None, viewport=DESKTOP, motion="reduce", timezone_id=None):
            page = pages.enter_context(fixture_page(browser, viewport=viewport, reduced_motion=motion,
                                                    timezone_id=timezone_id))
            page.bodies = {"api": QUESTIONS, "snapshot": copy.deepcopy(snapshot or feed(now, [
                ask(3, now - HOUR, "Pick the arena light")]))}
            page.asked = []
            page.on("request", lambda request: page.asked.append(request.url.rpartition("/")[2]))
            page.route(re.compile("/__looks/(api|snapshot)$"), lambda route: route.fulfill(
                body=json.dumps(page.bodies[route.request.url.rpartition("/")[2]]), content_type="application/json"))
            serve_assets(page, FIXTURE_ORIGIN + "/flowstate/")
            page.goto(PAGE + query)
            return page

        yield make


def refresh(page, snapshot):
    page.bodies["snapshot"] = snapshot
    page.get_by_role("button", name="Refresh").click()


def reopened(page, at=None):
    """Loads the Timetable again with a clock the test moves by hand, starting at `at` or now."""
    page.clock.install(**({"time": at} if at else {}))
    page.asked.clear()
    page.goto(PAGE + TIMETABLE)
    expect(page.locator("#updated")).to_contain_text("Updated")
    return page


# --- routes ------------------------------------------------------------------------------------


def test_questions_stays_the_default_and_reads_no_timetable_feed(opened):
    page = opened("#3")
    expect(page.get_by_role("heading", name="Pick the arena light")).to_be_visible()
    expect(page.locator("#timetable")).to_be_hidden()
    assert "snapshot" not in page.asked


@pytest.mark.parametrize("query", [TIMETABLE, "?view=dashboard", "?view=status", "#dashboard", "#status"])
def test_new_and_old_links_open_the_timetable(opened, query):
    page = opened(query)
    expect(page.locator("#timetable h1")).to_contain_text("1 thing waits on you")
    expect(page.locator("header.top")).to_be_hidden()
    assert page.url == PAGE + TIMETABLE


@pytest.mark.parametrize("alias", ["#status", "#dashboard"])
def test_an_old_link_followed_in_place_opens_the_timetable_with_data(opened, alias):
    page = opened("")
    expect(page.locator(".card h1")).to_be_visible()
    page.evaluate("hash => { location.hash = hash }", alias)
    expect(page.locator(".row[data-id='3']")).to_be_visible()
    assert page.url == PAGE + TIMETABLE


@pytest.mark.parametrize("query", ["?mock&view=timetable", "?mock#dashboard"])
def test_mock_questions_never_reach_the_timetable_feed(opened, query):
    page = opened(query)
    expect(page.locator("header.top")).to_be_visible()
    expect(page.locator("#view-timetable")).to_be_hidden()
    assert "snapshot" not in page.asked


def test_a_waiting_card_opens_that_exact_question_and_back_returns(opened):
    page = opened()
    page.get_by_role("link", name=re.compile("Pick the arena light")).click()
    expect(page.locator(".card h1")).to_have_text("Pick the arena light")
    assert page.url == PAGE + "#3"
    page.go_back()
    expect(page.locator("#timetable h1")).to_be_visible()


@pytest.mark.parametrize("held", [".decision", ".row[data-id='3']"], ids=["card", "row"])
def test_back_from_a_question_hands_focus_to_what_opened_it(opened, held):
    page = opened()
    page.locator(held).press("Enter")
    for answer in page.get_by_role("button", name="Answer in Questions").all():  # a row opens its dialog first
        answer.press("Enter")
    expect(page.locator(".card h1")).to_have_text("Pick the arena light")
    page.go_back()
    expect(page.locator(held)).to_be_focused()


def test_back_after_the_question_was_answered_still_leaves_focus_on_the_page(opened, now):
    page = opened()
    page.locator(".decision").press("Enter")
    expect(page.locator(".card h1")).to_be_visible()
    page.bodies["snapshot"] = feed(now)
    page.go_back()
    expect(page.locator(".row[data-id='3']")).to_have_count(0)
    expect(page.locator("#nav-timetable")).to_be_focused()


def test_navigation_goes_both_ways_from_the_keyboard(opened):
    page = opened("")
    page.locator("#view-timetable").press("Enter")
    expect(page.locator("#nav-timetable")).to_be_focused()
    page.locator("#nav-questions").press("Enter")
    expect(page.locator("#view-questions")).to_be_focused()
    expect(page.locator("#timetable")).to_be_hidden()


# --- privacy -----------------------------------------------------------------------------------


HELD = """() => document.body.textContent + [...document.querySelectorAll('textarea,input')].map(e => e.value).join()
  + [...document.querySelectorAll('[aria-label],[alt],[title]')].map(e => e.ariaLabel + e.alt + e.title).join()"""


def test_leaving_questions_drops_its_text_and_coming_back_restores_it(opened):
    page = opened("")
    page.get_by_role("button", name="Something else").click()
    page.locator(".other textarea").fill("Make it blue")
    page.locator("#view-timetable").click()
    expect(page.locator(".row[data-id='3']")).to_be_visible()
    held = page.evaluate(HELD)
    assert [text for text in CARD_TEXT if text in held] == []
    page.locator("#nav-questions").click()
    expect(page.locator(".other textarea")).to_have_value("Make it blue")


def test_the_timetable_reads_only_the_snapshot(opened):
    page = opened()
    expect(page.locator(".row[data-id='3']")).to_be_visible()
    assert {"api", "live", "usage"}.isdisjoint(page.asked)


def test_a_row_shows_title_number_and_project_and_no_other_ledger_text(opened, now):
    secret = {name: "hunter2" for name in ("note", "question", "goal", "owner", "answer")}
    page = opened(snapshot=feed(now, [row(7, "blocked", now - 2 * HOUR, "Tide table export", "harbor", **secret)]))
    expect(page.locator(".row[data-id='7']")).to_contain_text("Tide table export")
    expect(page.locator(".row[data-id='7']")).to_contain_text("#7 harbor")
    page.locator(".row[data-id='7']").click()
    expect(page.get_by_role("dialog")).to_contain_text("Tide table export")
    assert "hunter2" not in page.content()


def test_a_hostile_title_or_project_stays_text(opened, now):
    page = opened(snapshot=feed(now, [ask(7, now - HOUR, HOSTILE, HOSTILE)]))
    expect(page.locator(".row[data-id='7'] b")).to_have_text(HOSTILE)
    page.locator(".row[data-id='7']").click()
    expect(page.get_by_role("dialog")).to_contain_text(HOSTILE)
    assert page.evaluate("window.pwned") is None


def test_an_item_without_a_title_is_named_by_its_number(opened, now):
    page = opened(snapshot=feed(now, [row(7, "blocked", now - HOUR, "")]))
    expect(page.locator(".row[data-id='7'] b")).to_have_text("Item 7")


# --- states ------------------------------------------------------------------------------------


@pytest.mark.parametrize("over, band, meta", [
    ({"state": "needs-david", "asked": 1}, "owner", "#7 harbor"),
    ({"state": "needs-david"}, "queued", "Answered"),
    ({"state": "blocked"}, "stuck", "Blocked"),
    ({"state": "running", "quiet": "silent"}, "stuck", "Silent"),
    ({"state": "running", "quiet": "no-owner"}, "stuck", "No owner"),
    ({"state": "running"}, "progress", "#7 harbor"),
    ({"state": "queued"}, "queued", "#7 harbor"),
    ({"state": "queued", "asked": None}, "queued", "#7 harbor"),
    ({"state": "running", "asked": None}, "progress", "#7 harbor"),
])
def test_each_ledger_state_has_its_own_band(opened, now, over, band, meta):
    page = opened(snapshot=feed(now, [{**row(7, "queued", now - HOUR, scope="harbor"), **over}]))
    shown = page.locator(f"[data-band='{band}'] .row[data-id='7']")
    expect(shown).to_contain_text(meta)
    expect(page.locator(".row[data-id]")).to_have_count(1)


@pytest.mark.parametrize("ended, band", [(None, "worker"), (-MINUTE, "progress")])
def test_running_work_is_with_a_worker_only_until_the_worker_reports(opened, now, ended, band):
    worker = run(7, "build", now - HOUR, ended and now + ended)
    page = opened(snapshot=feed(now, [row(7, "running", now - 2 * HOUR)], [worker]))
    expect(page.locator(f"[data-band='{band}'] .row[data-id='7']")).to_be_visible()


@pytest.mark.parametrize("state", ["running", "blocked", "queued"])
@pytest.mark.parametrize("kind", ["epic", "goal"])
def test_a_goal_or_epic_is_not_work_on_the_board(opened, now, state, kind):
    page = opened(snapshot=feed(now, [row(7, state, now - HOUR, kind=kind)]))
    expect(page.locator("#timetable h1")).to_have_text("Nothing waits on you. Nothing is stuck. Nothing is moving.")
    expect(page.locator(".row[data-id]")).to_have_count(0)


def test_the_headline_counts_waiting_stuck_and_moving(opened, now):
    page = opened(snapshot=made.light(now))
    expect(page.locator("#timetable h1")).to_have_text("2 things wait on you. 2 stuck. 3 moving.")


# The colour a token resolves to on this page.
TOKEN = """name => { const probe = document.body.appendChild(document.createElement('i'));
  probe.style.color = `var(${name})`; return getComputedStyle(probe).color }"""


def test_the_headline_colours_what_waits_and_what_is_stuck(opened, now):
    page = opened(snapshot=made.light(now))
    colour = "e => getComputedStyle(e).color"
    expect(page.locator("#timetable h1 .owner")).to_have_text("2 things wait on you.")
    expect(page.locator("#timetable h1 .stuck")).to_have_text("2 stuck.")
    assert page.locator("#timetable h1 .owner").evaluate(colour) == page.evaluate(TOKEN, "--owner")
    assert page.locator("#timetable h1 .stuck").evaluate(colour) == page.evaluate(TOKEN, "--stuck")


def test_a_headline_with_nothing_held_is_not_coloured(opened, now):
    page = opened(snapshot=feed(now))
    expect(page.locator("#timetable h1")).to_contain_text("Nothing is stuck.")
    expect(page.locator("#timetable h1 :is(.owner, .stuck)")).to_have_count(0)


def test_an_empty_ledger_says_nothing_waits(opened, now):
    page = opened(snapshot=feed(now))
    expect(page.locator("#timetable h1")).to_have_text("Nothing waits on you. Nothing is stuck. Nothing is moving.")
    expect(page.locator(".row")).to_have_text(["None"] * 6)
    expect(page.locator(".quota")).to_have_text("Codex quota unavailable")


def test_work_quiet_for_two_days_is_set_aside_but_a_question_never_is(opened, now):
    old = now - 49 * HOUR
    page = opened(snapshot=feed(now, [ask(3, old, "Pick the arena light"), row(7, "blocked", old, "Tide table export"),
                                      row(8, "blocked", now - 47 * HOUR)]))
    expect(page.locator(".row[data-id='3'], .row[data-id='8']")).to_have_count(2)
    expect(page.locator(".row[data-id='7']")).to_have_count(0)
    page.get_by_role("button", name="1 item quiet for two days").click()
    expect(page.get_by_role("dialog")).to_contain_text("Tide table export")


def test_only_landings_inside_the_day_are_counted(opened, now):
    page = opened(snapshot=feed(now, [row(7, "landed", now - 23 * HOUR), row(8, "landed", now - 25 * HOUR),
                                      row(9, "landed", None)]))
    expect(page.locator("[data-band='landed'] .row")).to_contain_text("1 landed")


def test_the_sheet_lists_the_recorded_times_only(opened, now):
    page = opened(snapshot=feed(now, [row(7, "blocked", now - 2 * HOUR, filed=now - 9 * HOUR)],
                                [run(7, "review", now - 6 * HOUR, now - 5 * HOUR)]))
    page.locator(".row[data-id='7']").click()
    expect(page.locator(".times li b")).to_have_text(["Filed", "Review worker, on this PC", "Last update"])


def test_a_question_without_a_recorded_time_shows_none(opened, now):
    page = opened(snapshot=feed(now, [{**ask(7, None, "Pick the lamp colour"), "at": now - 5 * HOUR}]))
    expect(page.locator("[data-band='owner'] .row[data-id='7'] time")).to_have_text("")
    expect(page.locator(".decision small")).to_have_text("#7 orchard")
    page.locator(".row[data-id='7']").click()
    expect(page.get_by_role("dialog")).to_contain_text("Pick the lamp colour")
    expect(page.locator(".times li")).to_have_count(0)


def test_a_worker_run_borrows_no_other_runs_item_or_machine(opened, now):
    page = opened(snapshot=feed(now, [row(6, "blocked", None), row(7, "blocked", None)], [
        run(6, "build", now - 3 * HOUR, now - 2 * HOUR), run(6, "review", now - HOUR, now - MINUTE, local=False),
        run(7, "qa", now - HOUR, now - MINUTE, local=False)]))
    page.locator(".row[data-id='6']").click()
    expect(page.locator(".times li b")).to_have_text(["Build worker, on this PC", "Review worker"])


# --- feed health -------------------------------------------------------------------------------


def test_a_failed_feed_says_so_and_refresh_recovers(opened):
    page = opened("")
    page.route("**/__looks/snapshot", lambda route: route.abort(), times=1)
    page.locator("#view-timetable").click()
    expect(page.get_by_role("alert")).to_have_text("The timetable did not load. Press Refresh.")
    page.get_by_role("button", name="Refresh").click()
    expect(page.locator(".row[data-id='3']")).to_be_visible()
    expect(page.get_by_role("alert")).to_have_count(0)


def windows(*rows):
    return {"items": [], "quota": {"at": 1, "windows": list(rows)}}


@pytest.mark.parametrize("bad", [
    {"items": None}, {"items": [{"id": 1}]}, {"at": "today"}, {"workers": None}, windows(None), windows(["62", None, 300]),
    windows([162, None, 300]), {"items": [], "quota": {"at": 1}}, {"items": [], "quota": {"at": None, "windows": []}},
], ids=["no-items", "odd-item", "no-time", "no-workers", "null-window", "text-left", "over-full", "no-windows", "no-seen"])
def test_a_feed_of_the_wrong_shape_keeps_the_last_good_board(opened, now, bad):
    page = opened()
    expect(page.locator(".row[data-id='3']")).to_be_visible()
    refresh(page, {**feed(now), **bad})
    expect(page.get_by_role("alert")).to_contain_text("Refresh failed. Showing")
    expect(page.locator(".row[data-id='3']")).to_be_visible()
    expect(page.locator("#timetable h1")).to_contain_text("1 thing waits on you.")
    page.locator(".row[data-id='3']").click()
    expect(page.get_by_role("dialog")).to_contain_text("Pick the arena light")


def test_a_refresh_that_cannot_be_drawn_puts_the_last_good_board_back(opened, now):
    page = opened()
    expect(page.locator(".row[data-id='3']")).to_be_visible()
    page.evaluate("""() => { const draw = Timetable.drawChart
      Timetable.drawChart = () => { Timetable.drawChart = draw; throw new Error('broken drawing') } }""")
    refresh(page, feed(now))
    expect(page.get_by_role("alert")).to_contain_text("Refresh failed. Showing")
    expect(page.locator(".row[data-id='3']")).to_be_visible()
    expect(page.locator("#timetable h1")).to_contain_text("1 thing waits on you.")


def one(**over):
    return {"items": [{**row(7, "queued", 1), **over}]}


def one_run(**over):
    return {"workers": [{**run(3, "build", 1), **over}]}


@pytest.mark.parametrize("bad", [
    {"items": [ask(7, 1, "Pick the lamp colour"), row(7, "queued", 1)]}, one(state="running", quiet=True),
    one(state="running", quiet="asleep"), one(kind=True), one(at=9999999999999), one(filed=9999999999999),
    one(state="needs-david", asked=9999999999999), one_run(started=9999999999999), one_run(ended=9999999999999),
    one_run(stage="deploy"), one_run(local="no"), {"at": 9999999999999}, {"hours": 10 ** 9}, {"hours": 1.5},
    windows([60, 9999999999999, 300]), {"quota": {"at": 9999999999999, "windows": []}},
], ids=["one-id-twice", "quiet-true", "quiet-word", "kind-true", "at", "filed", "asked", "started", "ended", "stage",
        "local-word", "now", "hours", "half-hours", "reset", "seen"])
def test_a_feed_with_a_value_the_page_cannot_show_keeps_the_last_good_board(opened, now, bad):
    page = opened()
    expect(page.locator(".row[data-id='3']")).to_be_visible()
    refresh(page, {**feed(now), **bad})
    expect(page.get_by_role("alert")).to_contain_text("Refresh failed. Showing")
    expect(page.locator(".row[data-id]")).to_have_attribute("data-id", "3")


def held_refresh(page, snapshot):
    """Presses Refresh, leaves for Questions while the read is out, then lets it land with `snapshot`."""
    held = []
    page.route("**/__looks/snapshot", lambda route: held.append(route), times=1)
    with page.expect_request("**/__looks/snapshot"):
        page.get_by_role("button", name="Refresh").click()
    page.locator("#nav-questions").click()
    with page.expect_response("**/__looks/snapshot"):
        held[0].fulfill(body=json.dumps(snapshot), content_type="application/json")


def test_a_bad_read_that_lands_behind_questions_keeps_the_board_and_reads_again(opened, now):
    page = opened()
    expect(page.locator(".row[data-id='3']")).to_be_visible()
    held_refresh(page, {**feed(now), **windows([60, 9999999999999, 300])})
    with page.expect_response("**/__looks/snapshot"):
        page.locator("#view-timetable").click()
    expect(page.locator("#timetable h1")).to_contain_text("1 thing waits on you.")
    expect(page.locator(".row[data-id='3']")).to_be_visible()


def test_a_board_read_behind_questions_that_cannot_be_drawn_gives_way_to_the_last_one(opened, now):
    page = opened()
    expect(page.locator(".row[data-id='3']")).to_be_visible()
    held_refresh(page, feed(now))
    page.evaluate("""() => { const draw = Timetable.drawChart
      Timetable.drawChart = () => { Timetable.drawChart = draw; throw new Error('broken drawing') } }""")
    page.route("**/__looks/snapshot", lambda route: route.abort())
    with page.expect_request("**/__looks/snapshot"):
        page.locator("#view-timetable").click()
    expect(page.get_by_role("alert")).to_contain_text("Refresh failed. Showing")
    expect(page.locator("#timetable h1")).to_contain_text("1 thing waits on you.")
    expect(page.locator(".row[data-id='3']")).to_be_visible()


@pytest.mark.parametrize("state", ["queued", "needs-david"])
def test_only_running_work_is_stuck_for_being_quiet(opened, now, state):
    page = opened(snapshot=feed(now, [row(7, state, now - HOUR, quiet="silent")]))
    expect(page.locator("[data-band='queued'] .row[data-id='7']")).to_be_visible()


def test_an_open_timetable_reads_the_feed_again_each_minute(opened):
    page = opened("")
    page.clock.install()
    page.goto(PAGE + TIMETABLE)
    expect(page.locator(".row[data-id='3']")).to_be_visible()
    page.bodies["snapshot"]["items"][0]["title"] = "Pick the lamp colour"
    page.clock.run_for(61_000)
    expect(page.locator(".row[data-id='3'] b")).to_have_text("Pick the lamp colour")


SEEN = """state => { Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => state})
  document.dispatchEvent(new Event('visibilitychange')) }"""


def test_a_hidden_tab_stops_reading_and_reads_once_when_it_is_seen_again(opened):
    page = reopened(opened())
    page.evaluate(SEEN, "hidden")
    page.clock.run_for(181_000)
    assert page.asked.count("snapshot") == 1
    with page.expect_response("**/__looks/snapshot"):
        page.evaluate(SEEN, "visible")
    assert page.asked.count("snapshot") == 2


def test_only_the_view_on_screen_reads_its_feed(opened):
    page = reopened(opened())
    with page.expect_response("**/__looks/snapshot"):
        page.clock.run_for(61_000)
    assert (page.asked.count("snapshot"), page.asked.count("api")) == (2, 0)
    page.locator("#nav-questions").click()
    expect(page.locator(".card h1")).to_be_visible()
    page.asked.clear()
    with page.expect_response("**/__looks/api"):
        page.clock.run_for(61_000)
    with page.expect_response("**/__looks/api"):
        page.evaluate(SEEN, "visible")
    assert (page.asked.count("snapshot"), page.asked.count("api")) == (0, 2)


@pytest.mark.parametrize("seen_at, reset", [("2031-06-10T12:00", "14:00"), ("2031-06-10T23:00", "Wed 01:00")],
                         ids=["later-today", "tomorrow"])
def test_quota_is_one_line_with_what_is_left(opened, seen_at, reset):
    at = int(datetime.fromisoformat(seen_at + "+00:00").timestamp())
    page = opened(snapshot=feed(at, quota={"at": at, "windows": [[62, at + 2 * HOUR, 300]]}), timezone_id="UTC")
    reopened(page, datetime.fromtimestamp(at))
    expect(page.locator(".quota")).to_have_text(re.compile(f"^Codex 62% left, resets {reset}$"))


@pytest.mark.parametrize("seen, resets, shown", [(0, -MINUTE, "Codex quota unavailable"),
                                                 (-5 * HOUR, HOUR, r"Codex 62% left, resets .+ \(seen .+\)")],
                         ids=["window-over", "old-reading"])
def test_a_quota_reading_that_is_over_or_old_says_so(opened, now, seen, resets, shown):
    page = opened(snapshot=feed(now, quota={"at": now + seen, "windows": [[62, now + resets, 300]]}))
    expect(page.locator(".quota")).to_have_text(re.compile(f"^{shown}$"))


def test_an_unknown_quota_reads_unavailable_and_never_zero(opened, now):
    page = opened(snapshot=feed(now, quota={"at": now, "windows": [[None, None, 300]]}))
    expect(page.locator(".quota")).to_have_text("Codex quota unavailable")


def test_an_empty_quota_reads_zero_beside_an_unknown_one(opened, now):
    page = opened(snapshot=feed(now, quota={"at": now, "windows": [[None, None, 300], [0, None, 10080]]}))
    expect(page.locator(".quota")).to_have_text("Codex 0% left")


def test_a_quota_window_that_ended_after_the_snapshot_is_over(opened, now):
    then = now - 2 * HOUR
    page = opened(snapshot=feed(then, quota={"at": then, "windows": [[62, now - HOUR, 300]]}))
    expect(page.locator(".quota")).to_have_text("Codex quota unavailable")


def test_a_quota_window_ends_on_screen_without_another_read(opened, now):
    page = opened(snapshot=feed(now, quota={"at": now, "windows": [[62, now + 40, 300]]}))
    reopened(page, datetime.fromtimestamp(now))
    expect(page.locator(".quota")).to_contain_text("62% left")
    page.clock.run_for(50_000)
    expect(page.locator(".quota")).to_have_text("Codex quota unavailable")
    assert page.asked.count("snapshot") == 1


def test_the_repeated_clock_hour_names_its_zone_in_viewer_time(opened):
    before = int(datetime.fromisoformat("2031-11-02T05:30:00+00:00").timestamp())
    page = opened(snapshot=feed(before, quota={"at": before, "windows": [[71, before + HOUR, 300]]}),
                  timezone_id="America/New_York")
    reopened(page, datetime.fromtimestamp(before))
    expect(page.locator("#updated")).to_have_text("Updated 01:30 EDT")
    expect(page.locator(".quota")).to_have_text("Codex 71% left, resets 01:30 EST")


# --- one age for one question ------------------------------------------------------------------


@pytest.mark.parametrize("held, short, long", [
    (9 * HOUR + 30 * MINUTE, "10h", "10 hours"), (9 * HOUR + 12 * MINUTE, "9h", "9 hours"),
    (30 * HOUR, "1d", "1 day"), (50 * MINUTE, "50m", "just now"), (59 * MINUTE, "1h", "1 hour"),
    (87 * MINUTE, "1h", "1 hour"),  # 1.45 h: the server's tenth is 1.4
], ids=["half-hour-up", "under-half", "over-a-day", "under-an-hour", "nearly-an-hour", "binary-tenth"])
def test_the_timetable_and_questions_round_a_questions_age_alike(opened, now, held, short, long):
    page = opened(snapshot=feed(now, [ask(3, now - held, "Pick the arena light")]))
    page.bodies["api"] = {**QUESTIONS, "open": [{**QUESTIONS["open"][0], "age_hours": round(held / HOUR, 1)}]}
    expect(page.locator(".row[data-id='3'] time")).to_have_text(short)
    page.locator("#nav-questions").click()
    expect(page.locator(".card .meta")).to_contain_text(long)


# --- the EA question ---------------------------------------------------------------------------


EA_QUESTION = "What is stuck across my projects, which goal does each one hold up, and what should I decide first?"


def test_the_question_for_the_ea_is_copied(opened):
    page = opened()
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.get_by_role("button", name="Copy a question for the EA").click()
    expect(page.locator("#said")).to_have_text("Copied. Paste it to the EA.")
    assert page.evaluate("navigator.clipboard.readText()") == EA_QUESTION


def test_a_refused_clipboard_shows_the_question_to_copy_by_hand(opened):
    page = opened()
    page.evaluate("() => { navigator.clipboard.writeText = () => Promise.reject(new Error('denied')) }")
    page.get_by_role("button", name="Copy a question for the EA").click()
    expect(page.locator("#said")).to_contain_text(EA_QUESTION)


# --- fit and motion ----------------------------------------------------------------------------


OVERLAPS = """selector => { const boxes = [...document.querySelectorAll(selector)].map(e => [e.textContent, e.getBoundingClientRect()])
  return boxes.flatMap(([a, p], n) => boxes.slice(n + 1).filter(([, q]) => p.left < q.right - 1 && q.left < p.right - 1
    && p.top < q.bottom - 1 && q.top < p.bottom - 1).map(([b]) => a + ' / ' + b)) }"""


@SIZES
def test_no_words_overlap_at_the_busiest_load(opened, now, viewport):
    page = opened(snapshot=made.busy(now), viewport=viewport)
    expect(page.locator("#timetable h1")).to_have_text("3 things wait on you. 15 stuck. 17 moving.")
    assert page.evaluate(OVERLAPS, "#timetable .row") == []
    assert page.evaluate(OVERLAPS, "#timetable :is(.row > *, .band-name, .hour-text)") == []


@SIZES
@pytest.mark.parametrize("load", [made.light, made.busy])
def test_nothing_runs_past_the_side_of_the_screen(opened, now, viewport, load):
    page = opened(snapshot=load(now), viewport=viewport)
    expect(page.locator(".row").first).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") == viewport["width"]


@SIZES
@pytest.mark.parametrize("load", [made.light, made.busy])
def test_every_control_is_full_size(opened, now, viewport, load):
    page = opened(snapshot=load(now), viewport=viewport)
    small = """[...document.querySelectorAll('#timetable :is(button,a)')].filter(e => e.offsetHeight
      && !e.disabled && (e.offsetHeight < 44 || e.offsetWidth < 44)).map(e => e.textContent)"""
    expect(page.locator(".row").first).to_be_visible()
    assert page.evaluate(small) == []


@pytest.mark.parametrize("viewport", [DESKTOP, {"width": 1100, "height": 800}, PHONE], ids=["wide", "laptop", "phone"])
def test_header_buttons_stay_at_the_right_edge_with_and_without_questions(opened, now, viewport):
    page = opened(snapshot=made.busy(now), viewport=viewport)
    gap = "innerWidth - document.querySelector('.tools').getBoundingClientRect().right - parseFloat(getComputedStyle(document.querySelector('.head')).paddingRight)"
    expect(page.locator(".decision")).not_to_have_count(0)
    assert abs(page.evaluate(gap)) < 1
    refresh(page, feed(now))
    expect(page.locator(".decision")).to_have_count(0)
    assert abs(page.evaluate(gap)) < 1


FOOT = """() => { const list = document.querySelector('dialog .scroll'), close = document.querySelector('dialog footer button')
  const edge = list.getBoundingClientRect().bottom, shut = close.getBoundingClientRect()
  const cut = [...list.querySelectorAll('li')].some(e => { const r = e.getBoundingClientRect(); return r.top < edge - 8 && r.bottom > edge + 8 })
  return {overflows: list.scrollHeight > list.clientHeight, cut, faded: getComputedStyle(list).maskImage !== 'none',
          below: shut.top >= edge, inside: shut.bottom <= innerHeight} }"""


def test_the_phone_stuck_list_pins_close_and_shows_that_it_scrolls(opened, now):
    page = opened(snapshot=made.busy(now), viewport=PHONE)
    page.get_by_role("button", name=re.compile("more stuck")).click()
    expect(page.locator("dialog li")).to_have_count(15)
    foot = page.evaluate(FOOT)
    assert (foot["overflows"], foot["below"], foot["inside"]) == (True, True, True)
    assert foot["cut"] or foot["faded"]
    page.locator("dialog .scroll").evaluate("e => e.scrollTo(0, e.scrollHeight)")
    expect(page.locator("dialog .scroll")).to_have_css("mask-image", "none")


def test_closing_a_list_hands_focus_back(opened, now):
    page = opened(snapshot=made.busy(now))
    page.get_by_role("button", name=re.compile("more stuck")).press("Enter")
    page.keyboard.press("Escape")
    expect(page.get_by_role("button", name=re.compile("more stuck"))).to_be_focused()


def test_closing_an_item_hands_focus_to_the_row_it_folded_into(opened, now):
    page = opened(snapshot=made.busy(now))
    page.locator("[data-band='stuck'] .row[data-id]").last.press("Enter")
    page.set_viewport_size(PHONE)
    expect(page.locator("[data-band='stuck'] .row[data-id]")).to_have_count(4)
    page.keyboard.press("Escape")
    expect(page.get_by_role("button", name=re.compile("more stuck"))).to_be_focused()


def test_an_open_dialog_stops_offering_an_answer_once_its_item_is_gone(opened, now):
    page = opened()
    page.locator(".row[data-id='3']").press("Enter")
    page.get_by_role("button", name="Answer in Questions").focus()
    page.bodies["snapshot"] = feed(now)
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("No longer on the timetable")
    expect(dialog.get_by_role("button")).to_have_text(["Close"])
    expect(dialog.get_by_role("button", name="Close")).to_be_focused()


def test_an_open_dialog_follows_its_item_to_another_state(opened, now):
    page = opened()
    page.locator(".row[data-id='3']").press("Enter")
    page.bodies["snapshot"] = feed(now, [row(3, "landed", now - MINUTE, "Pick the arena light")])
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(page.locator("dialog .sheet-state")).to_have_text("Landed")
    expect(page.get_by_role("button", name="Answer in Questions")).to_have_count(0)


@pytest.mark.parametrize("held, opener, shown, gap, texts", [
    (2 * HOUR, ".row[data-id='7']", "dialog .times li:last-child time", HOUR, ("2h", "3h")),
    (49 * HOUR, "#aside", "dialog li time", 24 * HOUR, ("2d", "3d")),
], ids=["item", "list"])
def test_an_open_dialog_counts_elapsed_time_to_the_newest_read(opened, now, held, opener, shown, gap, texts):
    page = opened(snapshot=feed(now, [row(7, "blocked", now - held)]))
    page.locator(opener).press("Enter")
    expect(page.locator(shown)).to_have_text(texts[0])
    page.bodies["snapshot"] = feed(now + gap, [row(7, "blocked", now - held)])
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(page.locator(shown)).to_have_text(texts[1])


def test_a_redraw_keeps_what_the_dialog_last_said(opened, now):
    page = opened()
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.locator(".row[data-id='3']").press("Enter")
    page.get_by_role("dialog").get_by_role("button", name="Copy a question for the EA").click()
    page.bodies["snapshot"] = feed(now + HOUR, [ask(3, now - HOUR, "Pick the arena light")])
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(page.locator("dialog .times li:last-child time")).to_have_text("2h")
    expect(page.locator("dialog [role=status]")).to_have_text("Copied. Paste it to the EA.")


def test_an_open_list_drops_an_item_that_is_gone_and_keeps_focus(opened, now):
    old = [row(n, "blocked", now - (50 + n) * HOUR, f"Crate label {n}") for n in (7, 8)]
    page = opened(snapshot=feed(now, old))
    page.get_by_role("button", name="2 items quiet for two days").press("Enter")
    page.get_by_role("button", name="Crate label 7").focus()
    page.bodies["snapshot"] = feed(now, old[:1])
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(page.locator("dialog li")).to_have_count(1)
    expect(page.get_by_role("button", name="Crate label 7")).to_be_focused()


@pytest.mark.parametrize("held", [".decision", ".row[data-id='3']"], ids=["card", "row"])
def test_a_refresh_leaves_keyboard_focus_where_it_was(opened, held):
    page = opened()
    page.locator(held).focus()
    page.bodies["snapshot"]["items"][0]["title"] = "Pick the lamp colour"
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # reads the feed as the poll does
    expect(page.locator(held)).to_contain_text("Pick the lamp colour")
    expect(page.locator(held)).to_be_focused()


def test_turning_a_phone_redraws_the_board_without_another_read(opened, now):
    page = opened(snapshot=made.busy(now), viewport=PHONE)
    expect(page.locator("[data-band='stuck'] .row[data-id]")).to_have_count(4)
    page.set_viewport_size(DESKTOP)
    expect(page.locator("[data-band='stuck'] .row[data-id]")).to_have_count(10)
    assert page.asked.count("snapshot") == 1


def moved(now):
    before = [row(7, "running", now - HOUR, "Tide table export"), row(8, "blocked", now - 2 * HOUR), row(9, "queued", now)]
    return feed(now, before), feed(now, [{**before[0], "state": "queued", "at": now}, *before[1:]])


def test_reduced_motion_moves_nothing(opened, now):
    before, after = moved(now)
    page = opened(snapshot=before)
    expect(page.locator("[data-band='progress'] .row[data-id='7']")).to_be_visible()
    refresh(page, after)
    expect(page.locator("[data-band='queued'] .row[data-id='7']")).to_be_visible()
    expect(page.locator(".drop")).to_have_count(0)
    assert page.evaluate("document.getAnimations().length") == 0


def waiting(now, count):
    return feed(now, [ask(n, now - n * HOUR, f"Pick lamp colour {n}") for n in range(1, count + 1)])


@SIZES
def test_three_waiting_questions_each_have_a_card(opened, now, viewport):
    page = opened(snapshot=waiting(now, 3), viewport=viewport)
    expect(page.locator(".decision")).to_have_count(3)
    expect(page.locator(".more-cards")).to_have_count(0)


@SIZES
def test_more_waiting_questions_than_cards_shows_how_many_and_lists_them(opened, now, viewport):
    page = opened(snapshot=waiting(now, 5), viewport=viewport)
    expect(page.locator("a.decision")).to_have_count(3)
    page.get_by_role("button", name="+2 more waiting").press("Enter")
    expect(page.locator("dialog li")).to_have_count(5)
    page.keyboard.press("Escape")
    expect(page.get_by_role("button", name="+2 more waiting")).to_be_focused()


def test_a_long_card_title_takes_two_lines_on_a_phone(opened, now):
    page = opened(snapshot=feed(now, [ask(3, now - HOUR, made.LONG_TITLE)]), viewport=PHONE)
    lines = """e => Math.round(e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight))"""
    assert page.locator(".decision b").evaluate(lines) == 2


@pytest.mark.parametrize("viewport, thin", [(DESKTOP, 1), (PHONE, 0)], ids=["desktop", "phone"])
def test_the_footnote_speaks_of_thin_lines_only_where_they_are_drawn(opened, viewport, thin):
    page = opened(viewport=viewport)
    note = page.locator("#timetable .note p")
    expect(note).to_contain_text("A line starts at your question", use_inner_text=True)
    assert note.inner_text().count("Point at an item for a thin line") == thin


# The items whose thin joining line is drawn right now.
JOINED = """() => [...new Set([...document.querySelectorAll('#chart .trail')]
  .filter(path => getComputedStyle(path).display !== 'none').map(path => path.dataset.id))].join()"""


def joined(page, ids):
    page.wait_for_function(f"ids => ({JOINED})() === ids", arg=ids, timeout=5000)


def test_a_joining_line_is_drawn_only_while_its_row_is_hovered(opened, now):
    page = opened(snapshot=made.light(now))
    expect(page.locator(".row[data-id='14']")).to_be_visible()
    joined(page, "")
    page.locator(".row[data-id='14']").hover()
    joined(page, "14")
    page.mouse.move(0, 0)
    joined(page, "")


def test_a_joining_line_stays_while_its_row_has_focus_and_through_a_redraw(opened, now):
    page = opened(snapshot=made.light(now))
    page.locator(".row[data-id='14']").focus()
    joined(page, "14")
    drawn = page.locator("#chart").get_attribute("viewBox")
    page.set_viewport_size({"width": 1400, "height": 920})
    expect(page.locator("#chart")).not_to_have_attribute("viewBox", drawn)
    joined(page, "14")
    page.locator("#refresh").focus()
    joined(page, "")


def test_a_joining_line_stays_while_its_item_is_open(opened, now):
    page = opened(snapshot=made.light(now))
    page.locator(".row[data-id='14']").press("Enter")
    page.mouse.move(0, 0)
    expect(page.locator("dialog")).to_be_visible()
    joined(page, "14")
    page.keyboard.press("Escape")
    page.locator("#refresh").focus()
    joined(page, "")


def test_a_late_dialog_close_keeps_focus_on_refresh_and_the_joining_line_off(opened, now):
    page = opened(snapshot=made.light(now))
    page.locator(".row[data-id='14']").press("Enter")
    page.mouse.move(0, 0)
    expect(page.locator("dialog")).to_be_visible()
    joined(page, "14")
    # Force the order where focus moves after Escape but before the sheet handles close.
    refresh_button = page.locator("#refresh")
    refresh_button.evaluate("""button => document.addEventListener('close',
        () => button.focus(), {capture: true, once: true})""")
    page.keyboard.press("Escape")
    joined(page, "")
    expect(refresh_button).to_be_focused()


# Item 14's joining line: a point each px, its filing mark if it has one, and the height of its row, all in chart px.
ROUTE = """() => { const group = document.querySelector('#chart .trail[data-id="14"]'), path = group.querySelector('path')
  const mark = group.querySelector('circle'), row = document.querySelector('.row[data-id="14"]').getBoundingClientRect()
  const points = [], end = path.getTotalLength()
  for (let at = 0; at <= end; at++) { const p = path.getPointAtLength(at); points.push([p.x, p.y]) }
  return {points, mark: mark && [+mark.getAttribute('cx'), +mark.getAttribute('cy')],
          row: row.top + row.height / 2 - document.getElementById('board').getBoundingClientRect().top} }"""


def route(page):
    page.locator(".row[data-id='14']").hover()
    joined(page, "14")
    return page.evaluate(ROUTE)


def test_a_joining_line_starts_at_a_filing_mark_on_its_own_row(opened, now):
    drawn = route(opened(snapshot=made.light(now)))
    assert drawn["mark"] == pytest.approx(drawn["points"][0], abs=.1)
    assert drawn["mark"][1] == pytest.approx(drawn["row"], abs=.1)


def test_a_joining_line_runs_only_across_and_down(opened, now):
    points = route(opened(snapshot=made.light(now)))["points"]
    # One px along the path moves in x or in y; only the px that rounds a corner moves in both.
    slanted = [a for a, b in zip(points, points[1:]) if abs(a[0] - b[0]) > .01 and abs(a[1] - b[1]) > .01]
    assert len({y for _, y in points}) > 1
    assert len(slanted) <= 4  # item 14 has one worker run: two corners on the step to it, two on the step back


def test_an_item_filed_before_the_day_has_no_filing_mark_and_starts_at_its_worker(opened, now):
    items = [row(14, "blocked", now - 9 * HOUR, filed=now - 30 * HOUR)]
    drawn = route(opened(snapshot=feed(now, items, [run(14, "build", now - 19 * HOUR, now - 12 * HOUR)])))
    assert drawn["mark"] is None
    assert drawn["points"][0][1] > drawn["row"] + 1


def test_the_key_names_a_handoff_only_while_one_is_on_the_board(opened, now):
    before, after = moved(now)
    page = opened(snapshot=before, motion="no-preference")
    entry = page.locator("#timetable .key li", has_text="a handoff")
    expect(page.locator("[data-band='progress'] .row[data-id='7']")).to_be_visible()
    expect(entry).to_be_hidden()
    refresh(page, after)
    expect(entry).to_be_visible()
    expect(page.locator(":is(.drop, .row.hot)")).to_have_count(0)
    expect(entry).to_be_hidden()


# One look at the falling drop: how far it is from the nearest row, and whether its own row still waits for it.
FALLING = """() => { const drop = document.querySelector('.drop')
  if (!drop) return false
  const edge = drop.getBoundingClientRect().right, rows = [...document.querySelectorAll('.row')]
  return {clear: rows.every(e => e.getBoundingClientRect().left >= edge),
          chip: getComputedStyle(document.querySelector('.row[data-id="7"]')).visibility} }"""


def test_a_handoff_falls_beside_the_rows_and_its_row_appears_once_it_lands(opened, now):
    before, after = moved(now)
    page = opened(snapshot=before, motion="no-preference")
    expect(page.locator("[data-band='progress'] .row[data-id='7']")).to_be_visible()
    refresh(page, after)
    assert page.wait_for_function(FALLING).json_value() == {"clear": True, "chip": "hidden"}
    expect(page.locator("[data-band='queued'] .row[data-id='7']")).to_be_visible()
    expect(page.locator(".drop")).to_have_count(0)


# The lowest contrast ratio (WCAG 2) between a row's background and any of its words.
CONTRAST = """row => { const light = colour => colour.match(/[\\d.]+/g).slice(0, 3).map(n => n / 255)
    .map(n => n <= .04045 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4).reduce((sum, n, i) => sum + n * [.2126, .7152, .0722][i], 0)
  const chip = light(getComputedStyle(row).backgroundColor)
  return Math.min(...[...row.children].map(part => light(getComputedStyle(part).color))
    .map(word => (Math.max(chip, word) + .05) / (Math.min(chip, word) + .05))) }"""


@pytest.mark.parametrize("state, asked", [("needs-david", 1), ("blocked", None), ("queued", None)])
def test_a_landed_row_keeps_every_word_readable_on_its_colour(opened, now, state, asked):
    before = row(7, "running", now - HOUR, "Tide table export")
    page = opened(snapshot=feed(now, [before]), motion="no-preference")
    expect(page.locator("[data-band='progress'] .row[data-id='7']")).to_be_visible()
    refresh(page, feed(now, [{**before, "state": state, "at": now, "asked": asked and now}]))
    landed = page.locator(".row.hot[data-id='7']")
    landed.hover()
    landed.evaluate("e => Promise.all(e.getAnimations({subtree: true}).map(move => move.finished)).then(() => true)")
    assert landed.evaluate(CONTRAST) >= 4.5  # WCAG AA for text this size
