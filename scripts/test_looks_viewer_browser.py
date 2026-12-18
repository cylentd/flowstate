"""Exercise the checkout's viewer in offline Chromium using synthetic images."""

from io import BytesIO
import os
from urllib.parse import urlsplit

from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright
import pytest
from looks_browser_fixture import verify_denied_sink
from looks_browser_fixture import FIXTURE_ORIGIN, fixture_page, fixture_url, launch_fixture_browser, serve_assets


FEATURE = (750, 450)
ORIGINAL = (1200, 1200)


def capture(size, color, feature=None):
    image = Image.new("RGB", size, color)
    if feature:
        x, y = feature
        ImageDraw.Draw(image).rectangle((x - 12, y - 12, x + 12, y + 12), fill="red")
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


@pytest.fixture
def capture_data():
    original = capture(ORIGINAL, "white", FEATURE)
    thumbnail = capture((120, 120), "white")
    captures = [
        {"name": "Detail", "url": "/__looks/img?n=0", "thumbnail_url": "/__looks/img?n=thumb"},
        {"name": "Next", "url": "/__looks/img?n=1"},
        {"name": "Last", "url": "/__looks/img?n=2"},
    ]
    item = {"id": 7, "repo": "fixture", "title": "Review capture", "age_hours": 1, "captures": captures,
            "lead_points": [{"text": "Keep the existing note point."}]}
    images = {"n=0": original, "n=1": thumbnail, "n=2": thumbnail, "n=thumb": thumbnail}
    return {"open": [item], "answered": []}, images


@pytest.fixture
def card(request, capture_data):  # shape: allow browser lifetime, fixture routes, and opening the real card
    payload, images = capture_data
    with sync_playwright() as playwright:
        base = FIXTURE_ORIGIN + "/viewer/"
        url = fixture_url(os.environ.get("LOOKS_TEST_URL") or base + "index.html#7")
        browser = launch_fixture_browser(playwright)
        viewport = {"width": 480, "height": 700} if request.param else {"width": 900, "height": 800}
        with fixture_page(browser, viewport=viewport, has_touch=request.param, is_mobile=request.param) as page:
            page.route(FIXTURE_ORIGIN + "/__looks/api", lambda route: route.fulfill(json=payload))
            page.route(FIXTURE_ORIGIN + "/__looks/img?*", lambda route: route.fulfill(
                content_type="image/png", body=images[urlsplit(route.request.url).query]))
            serve_assets(page, base)
            page.goto(url)
            opener = page.get_by_role("button", name="Open Detail full size")
            opener.click()
            picture = page.get_by_role("dialog").get_by_role("img", name="Detail")
            picture.evaluate("(img) => img.decode()")
            yield page, picture, opener
        browser.close()


@pytest.mark.parametrize("card", [False], indirect=True)
def test_viewer_denies_other_origins_media_and_redirects(card):
    verify_denied_sink(card[0])


@pytest.mark.parametrize("card", [False], indirect=True)
def test_viewer_serves_only_exact_asset_paths_with_query_strings(card):
    page = card[0]

    outcomes = page.evaluate("""async () => Promise.all(
      ['looks.css?version=fixture', 'looks.css.missing'].map(
        name => fetch(name).then(response => response.ok, () => false)
      )
    )""")

    assert outcomes == [True, False]


@pytest.mark.parametrize("card", [False], indirect=True)
def test_keyboard_zoom_pan_reset_and_return(card):  # shape: allow browser journey
    page, picture, opener = card
    fit = picture.bounding_box()
    page.keyboard.press("+")
    zoomed = picture.bounding_box()
    assert zoomed["width"] > fit["width"]
    page.keyboard.press("ArrowRight")
    assert picture.bounding_box()["x"] < zoomed["x"]
    zoom_in = page.get_by_role("button", name="Zoom in")
    zoom_out = page.get_by_role("button", name="Zoom out")
    zoom_in.focus()
    page.keyboard.press("Enter")
    assert picture.bounding_box()["width"] > zoomed["width"]
    zoom_out.click()
    assert picture.bounding_box()["width"] == pytest.approx(zoomed["width"])
    page.get_by_role("button", name="Reset zoom").click()
    assert picture.bounding_box() == fit
    page.keyboard.press("ArrowRight")
    expect(page.get_by_role("img", name="Next")).to_be_visible()
    page.keyboard.press("+")
    page.get_by_role("button", name="Previous screenshot").click()
    assert picture.bounding_box() == fit
    page.keyboard.press("ArrowRight")
    page.keyboard.press("Escape")
    expect(opener).to_be_focused()
    expect(page.get_by_text("Keep the existing note point.")).to_be_visible()


def touch(session, event, *positions):
    session.send("Input.dispatchTouchEvent", {"type": event, "touchPoints": [
        {"id": identifier, "x": x, "y": y} for identifier, x, y in positions
    ]})
    # Chromium can deliver coalesced pointer moves at the next rendering frame.
    session.send("Runtime.evaluate", {"expression": "new Promise(resolve => requestAnimationFrame(() => "
                  "requestAnimationFrame(resolve)))", "awaitPromise": True})


def feature_position(picture):
    box = picture.bounding_box()
    return tuple(box[origin] + box[extent] * coordinate / natural for origin, extent, coordinate, natural in
                 zip(("x", "y"), ("width", "height"), FEATURE, ORIGINAL))


@pytest.mark.parametrize("card", [True], indirect=True)
def test_touch_original_anchor_pan_and_swipe(card):  # shape: allow browser journey
    page, picture, _ = card
    assert picture.evaluate("(img) => [img.naturalWidth, img.naturalHeight]") == list(ORIGINAL)
    session = page.context.new_cdp_session(page)
    fit = picture.bounding_box()
    x, y = feature_position(picture)
    touch(session, "touchStart", (0, x - 40, y), (1, x + 40, y))
    touch(session, "touchMove", (0, x - 65, y + 20), (1, x + 105, y + 20))
    assert picture.bounding_box()["width"] > fit["width"]
    assert feature_position(picture) == pytest.approx((x + 20, y + 20), abs=2)
    assert Image.open(BytesIO(page.screenshot())).getpixel((round(x + 20), round(y + 20)))[:3] == (255, 0, 0)
    touch(session, "touchEnd", (1, x + 105, y + 20))
    touch(session, "touchMove", (0, x - 130, y + 40))
    assert feature_position(picture) == pytest.approx((x - 45, y + 40), abs=2)
    touch(session, "touchMove", (0, 5, y + 40))
    bounded = picture.bounding_box()
    assert bounded["x"] + bounded["width"] == pytest.approx(472, abs=1)
    touch(session, "touchMove", (0, x - 130, y + 40))
    touch(session, "touchStart", (0, x - 130, y + 40), (1, x + 40, y + 40))
    touch(session, "touchMove", (0, x - 73, y + 40), (1, x - 17, y + 40))
    assert picture.bounding_box() == fit
    touch(session, "touchEnd", (1, x - 17, y + 40))
    touch(session, "touchMove", (0, x - 155, y + 40))
    touch(session, "touchEnd")
    expect(picture).to_be_visible()
    assert page.evaluate("visualViewport.scale") == 1
    touch(session, "touchStart", (0, x, y))
    touch(session, "touchMove", (0, x - 110, y))
    touch(session, "touchEnd")
    expect(page.get_by_role("img", name="Next")).to_be_visible()
    expect(page.get_by_text("2 of 3")).to_be_visible()
