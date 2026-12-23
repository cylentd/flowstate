"""The Questions view says when an answer did not arrive, or may not start a turn (#2116).

Run: python -m pytest scripts/test_looks_notices_browser.py
"""
from playwright.sync_api import expect, sync_playwright
import pytest

from looks_browser_fixture import FIXTURE_ORIGIN, fixture_page, launch_fixture_browser, serve_assets

PROBLEM = "Not delivered to the Lead: the wake relay could not be reached. Retrying."
UNBOUND = "No wake is bound to the current Lead thread: an answer may not start its turn."
SENT = {"id": 8, "repo": "fixture", "title": "Merge the dock", "age_hours": 1, "answer": "approve: Merge it",
        "answered_at": "2026-12-22T06:15:00Z", "delivery_problem": [PROBLEM]}
OPEN = {"id": 7, "repo": "fixture", "title": "Pick a dock", "age_hours": 1, "wake_note": UNBOUND}


@pytest.fixture
def page_with():
    """page_with(open, answered) opens the page on that feed; every page closes with the test."""
    with sync_playwright() as playwright:
        browser = launch_fixture_browser(playwright)
        with fixture_page(browser, viewport={"width": 420, "height": 800}) as page:
            def show(opened, answered):
                base = FIXTURE_ORIGIN + "/notices/"
                page.route(FIXTURE_ORIGIN + "/__looks/api",
                           lambda route: route.fulfill(json={"open": opened, "answered": answered}))
                serve_assets(page, base)
                page.goto(base + "index.html")
                return page
            yield show
        browser.close()


@pytest.mark.parametrize("text", [PROBLEM, "#8 Merge the dock"])
def test_a_sent_answer_that_is_stuck_is_listed_above_the_card(page_with, text):
    page = page_with([OPEN], [SENT])

    expect(page.get_by_role("region", name="Answers that need you")).to_contain_text(text)


def test_an_open_card_says_what_its_answer_will_not_do(page_with):
    page = page_with([OPEN], [])

    expect(page.get_by_role("article")).to_contain_text(UNBOUND)


def test_a_delivered_answer_shows_no_notice(page_with):
    page = page_with([OPEN], [dict(SENT, delivery_problem=[])])

    expect(page.get_by_role("article")).to_be_visible()
    expect(page.get_by_role("region", name="Answers that need you")).to_be_hidden()
