"""Offline tests of the dashboard's one-shot decorative intro."""
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from test_looks_dash_page import browser, opened, PHONE  # noqa: F401


def test_ribbon_plays_once_and_returns_to_the_still(opened):
    page = opened()
    video = page.locator(".ribbon video")
    expect(video).to_be_visible()
    page.wait_for_function("document.querySelector('.ribbon video').currentTime > 0")
    assert abs(video.evaluate("v=>v.duration") - 10) < .1
    video.evaluate("v=>v.addEventListener('ended',()=>window.endedAt=v.currentTime,true)")
    page.get_by_role("button", name="Pause Ribbon").press("Space")
    expect(video).to_have_js_property("paused", True)
    page.get_by_role("button", name="Play Ribbon").press("Enter")
    expect(video).to_have_js_property("paused", False)
    expect(video).to_have_count(0, timeout=12000)
    assert page.evaluate("window.endedAt") >= 9.9
    page.locator("#refresh").click()
    expect(page.locator(".ribbon span")).to_be_visible()
    expect(video).to_have_count(0)


def test_reduced_motion_uses_only_the_static_art(opened):
    page = opened("?view=status", viewport=PHONE)
    page.emulate_media(reduced_motion="reduce")
    requests = []
    page.on("request", lambda req: requests.append(req.url))
    expect(page.locator(".ribbon")).to_have_count(0)
    page.goto(page.url.replace("view=status", "view=dashboard"))
    expect(page.locator(".ribbon span")).to_be_visible()
    assert page.evaluate("""async ()=>{ // finds the span here: a load redraws twice, and a replaced span has no style
        const image = new Image()
        image.src = getComputedStyle(document.querySelector('.ribbon span')).backgroundImage.slice(5,-2)
        await image.decode()
        return image.naturalWidth > 0
    }""")
    expect(page.locator(".ribbon video")).to_have_count(0)
    assert not any(urlsplit(url).path.endswith(".webm") for url in requests)


@pytest.mark.parametrize("failure", ["network", "autoplay"])
def test_intro_failure_leaves_usable_scope_and_still(opened, failure):
    page = opened("?view=status")
    if failure == "network":
        page.route("**/ribbon.webm", lambda route: route.abort())
    else:
        page.evaluate("()=>{HTMLMediaElement.prototype.play=()=>Promise.reject(new Error('denied'))}")
    page.locator("#nav-dashboard").click()
    expect(page.locator(".ribbon span")).to_be_visible()
    expect(page.locator(".ribbon video, .ribbon button")).to_have_count(0)
    expect(page.locator(".dashboard-filter select")).to_be_enabled()
    assert page.locator(".scope-tools").evaluate("e=>e.offsetHeight") <= 100


def test_motion_preference_change_stops_current_playback(opened):
    page = opened()
    expect(page.locator(".ribbon video")).to_be_visible()
    page.emulate_media(reduced_motion="reduce")
    expect(page.locator(".ribbon video, .ribbon button")).to_have_count(0)
    expect(page.locator(".ribbon span")).to_be_visible()


def test_ribbon_suspends_offscreen_and_keeps_user_pause_on_return(opened):
    page = opened(viewport=PHONE)
    video = page.locator(".ribbon video")
    expect(video).to_have_js_property("paused", False)
    page.evaluate("scrollTo(0,document.body.scrollHeight)")
    expect(video).to_have_js_property("paused", True)
    page.evaluate("scrollTo(0,0)")
    expect(video).to_have_js_property("paused", False)
    page.get_by_role("button", name="Pause Ribbon").click()
    page.locator("#nav-status").click()
    expect(page.locator(".ribbon")).to_have_count(0)
    page.locator("#nav-dashboard").click()
    expect(page.get_by_role("button", name="Play Ribbon")).to_be_visible()
    expect(video).to_have_js_property("paused", True)
