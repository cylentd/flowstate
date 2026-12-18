"""PageWorld: where the walker's thumb goes down."""
import pytest

from page_world import PageWorld

RECORDER = '<body style="margin:0"><div id="zone" style="position:absolute;left:20px;top:700px;width:100px;height:100px"></div><script>window.starts = []; addEventListener("touchstart", (e) => starts.push([e.touches[0].clientX, e.touches[0].clientY]));</script></body>'
PROBE = '() => [0, 0]'


@pytest.fixture(scope='module')
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


@pytest.fixture
def page(browser):
    context = browser.new_context(viewport={'width': 400, 'height': 800}, has_touch=True)
    page = context.new_page()
    page.set_content(RECORDER)
    yield page
    context.close()


def start_of(page, move):
    PageWorld(page, {**move, 'probe': PROBE}).drag(10, 0, 50)
    return page.evaluate('starts[0]')


def test_a_drawn_zone_is_touched_at_its_centre(page):
    assert start_of(page, {'selector': '#zone'}) == [70, 750]


def test_a_pad_drawn_nowhere_is_touched_at_its_point(page):
    assert start_of(page, {'at': [0.25, 0.5]}) == [100, 400]


def test_the_walker_starts_where_the_map_says_when_the_rest_point_is_covered(page):
    assert start_of(page, {'at': [0.25, 0.9], 'walk_from': [0.5, 0.25]}) == [200, 200]
