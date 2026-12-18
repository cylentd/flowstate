"""The generic detectors, run on small pages. They know no control by name: a card over a button, a button over the pad."""
import pytest

import discovery_constants as D
from detectors import detect

BUTTON = '<button id="build" style="position:absolute;left:316px;top:673px;width:60px;height:40px">Build</button>'
CARD = '<dialog open class="welcome-card" style="position:absolute;left:24px;top:141px;width:342px;height:562px;margin:0;padding:0;border:0;box-sizing:border-box"></dialog>'
PAD = '<div id="pad" style="position:absolute;left:20px;top:700px;width:120px;height:120px"></div>'
SURFACE = '<canvas id="world" style="position:absolute;left:0;top:0;width:390px;height:844px"></canvas>'
MOVE = {'selector': '#pad', 'surface': '#world'}


@pytest.fixture(scope='module')
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def page(browser):
    page = browser.new_page(viewport={'width': 390, 'height': 844})
    yield page
    page.close()


def found(page, html, **options):
    page.set_content(f'<body style="margin:0">{html}</body>')
    return detect(page, **options)


def test_a_card_over_the_corner_of_a_button_is_a_partial_cover_with_its_measured_overlap(page):
    got = found(page, BUTTON + CARD)
    assert [(f['rule'], f['controls']) for f in got] == [(D.RULE_PARTIAL_COVER, ['build', 'welcome-card'])]
    assert got[0]['measured']['coveredPx'] == '50x30'


def test_the_finding_boxes_both_the_control_and_what_covers_it(page):
    labels = {box['label'] for box in found(page, BUTTON + CARD)[0]['boxes']}
    assert labels == {'build', 'welcome-card'}


def test_a_button_clear_of_every_overlay_is_not_flagged(page):
    assert found(page, BUTTON) == []


def test_an_overlay_that_lets_clicks_through_covers_nothing(page):
    assert found(page, BUTTON + CARD.replace('margin:0', 'margin:0;pointer-events:none')) == []


def test_a_hidden_button_is_not_flagged(page):
    assert found(page, BUTTON.replace('<button', '<button hidden') + CARD) == []


def test_a_full_screen_scrim_is_not_a_cover(page):
    scrim = '<div style="position:fixed;inset:0;background:#0006"></div>'
    assert found(page, BUTTON + scrim) == []


def test_the_backdrop_of_a_modal_dialog_is_not_a_cover(page):
    page.set_content('<body style="margin:0">' + BUTTON + '<dialog id="d" style="margin:0;left:24px;top:141px;width:200px;height:200px"></dialog></body>')
    page.evaluate("document.getElementById('d').showModal()")
    assert detect(page) == []


def test_a_button_inside_the_thing_that_holds_it_is_not_covered_by_it(page):
    html = '<div style="position:absolute;left:0;top:0;width:200px;height:200px"><button style="width:80px;height:40px">ok</button></div>'
    assert found(page, html) == []


def test_a_strip_thinner_than_the_minimum_is_not_a_cover(page):
    thin = CARD.replace('width:342px', f'width:{316 - 24 + D.DETECTOR_MIN_OVERLAP_PX - 1}px')
    assert found(page, BUTTON + thin) == []


def test_a_button_over_the_move_zone_is_an_intercepted_input(page):
    prompt = '<button id="cafe" style="position:absolute;left:10px;top:690px;width:300px;height:140px">Cafe</button>'
    got = found(page, SURFACE + PAD + prompt, move=MOVE)
    assert [(f['rule'], f['controls']) for f in got] == [(D.RULE_INPUT_INTERCEPTED, ['pad', 'cafe'])]


def test_the_move_zone_that_receives_its_own_touch_is_fine(page):
    assert found(page, SURFACE + PAD, move=MOVE) == []


def test_the_declared_surface_receiving_the_touch_is_fine(page):
    assert found(page, SURFACE + PAD.replace('width:120px', 'width:120px;pointer-events:none'),
                 move=MOVE) == []


def test_a_move_zone_that_is_not_on_screen_is_skipped(page):
    assert found(page, SURFACE + PAD.replace('width:120px', 'display:none;width:120px'), move=MOVE) == []


AT = {'at': [0.25, 0.85], 'surface': '#world'}  # a drawn-nowhere pad: the thumb starts a quarter across, 85% down


def test_a_button_over_the_point_where_the_pad_starts_is_an_intercepted_input(page):
    prompt = '<button id="cafe" style="position:absolute;left:10px;top:690px;width:300px;height:140px">Cafe</button>'
    got = found(page, SURFACE + prompt, move=AT)
    assert [(f['rule'], f['controls']) for f in got] == [(D.RULE_INPUT_INTERCEPTED, [D.MOVE_ZONE_NAME, 'cafe'])]


def test_a_pad_start_point_that_reaches_the_surface_is_fine(page):
    assert found(page, SURFACE, move=AT) == []


def test_only_the_asked_rule_and_controls_are_rechecked(page):
    got = found(page, BUTTON + CARD, rule=D.RULE_PARTIAL_COVER, controls=['other', 'thing'])
    assert got == []


def test_a_recheck_with_the_same_rule_and_controls_finds_the_same_cover(page):
    got = found(page, BUTTON + CARD, rule=D.RULE_PARTIAL_COVER, controls=['build', 'welcome-card'])
    assert [f['controls'] for f in got] == [['build', 'welcome-card']]
