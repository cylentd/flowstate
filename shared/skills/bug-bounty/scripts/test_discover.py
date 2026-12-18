"""Blind discovery: ordinary user journeys on a fresh page, generic detectors, no control named anywhere."""
import pytest
from playwright.sync_api import sync_playwright

import bounty_constants as K
import discovery_constants as D
import discover_pages as P
from discover import run_journey
from journey import provisional_map

SHOP_JOURNEY = {'id': 'visit-shop', 'screen': 'main', 'steps': [{'do': 'walk_to', 'place': 'shop'}]}
SHOP_ITEM = {'journey': 'visit-shop', 'viewport': 'phone'}
FIRST_ITEM = {'journey': D.PROVISIONAL_JOURNEY_ID, 'viewport': 'phone'}


@pytest.fixture(scope='module')
def browser():
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


def page_url(tmp_path, html):
    path = tmp_path / 'page.html'
    path.write_text(html)
    return path.as_uri()


def shop_map(journey=SHOP_JOURNEY, move=P.MOVE):
    return {'version': D.JOURNEY_MAP_VERSION, 'project': 'toy', 'page': '', 'viewports': [P.VIEWPORT], 'places': {'shop': {'x': 20, 'z': 0}},
            'inputs': {'move': move}, 'journeys': [journey]}


def first_visit(browser, tmp_path, card_top, journey_map=None):
    url = page_url(tmp_path, P.CARD_PAGE.format(card_top=card_top))
    return run_journey(browser, journey_map or provisional_map('toy', '', [P.VIEWPORT]), FIRST_ITEM, url, tmp_path)


def shop_visit(browser, tmp_path, prompt_left, html=P.PAD_PAGE, **over):
    url = page_url(tmp_path, html.format(prompt_left=prompt_left))
    return run_journey(browser, shop_map(**over), SHOP_ITEM, url, tmp_path)


def test_a_card_over_a_button_is_found_on_first_visit_with_no_steps(browser, tmp_path):
    found = first_visit(browser, tmp_path, card_top=110)['findings']
    assert [(item['rule'], item['state'], item['priority']) for item in found] == [('partial-cover', D.STATE_FIRST_VISIT, 'P2')]
    assert (found[0]['needs_input'], found[0]['method'], found[0]['seed']) == (False, K.METHOD_DETERMINISTIC, 'empty-storage')


def test_setup_steps_run_before_the_first_look_so_a_dismissed_card_is_not_a_finding(browser, tmp_path):
    clear = {**provisional_map('toy', '', [P.VIEWPORT]), 'setup': [{'do': 'eval', 'js': "() => document.querySelector('.welcome').remove()"}]}
    assert first_visit(browser, tmp_path, 110, clear)['findings'] == []


def test_the_map_context_applies_to_the_page_and_to_the_replay_spec(browser, tmp_path):
    reduced = "() => { if (matchMedia('(prefers-reduced-motion: reduce)').matches) document.querySelector('.welcome').remove(); }"
    context = {'reduced_motion': 'reduce'}
    journey_map = {**provisional_map('toy', '', [P.VIEWPORT]), 'setup': [{'do': 'eval', 'js': reduced}], 'context': context}
    assert first_visit(browser, tmp_path, 110, journey_map)['findings'] == []
    plain = first_visit(browser, tmp_path, 110, {**journey_map, 'context': {}})
    assert [spec['context'] for spec in plain['specs'].values()] == [{}]


def test_a_finding_after_setup_replays_the_setup_first(browser, tmp_path):
    ready = {**shop_map(), 'setup': [{'do': 'wait', 'js': '() => window.world !== undefined'}]}
    url = page_url(tmp_path, P.PAD_PAGE.format(prompt_left=P.BROKEN_LEFT))
    got = run_journey(browser, ready, SHOP_ITEM, url, tmp_path)
    assert [step['do'] for step in next(iter(got['specs'].values()))['steps']] == ['wait', 'walk_to']
    assert [entry['step'] for entry in got['notes']] == [1]


def test_a_clear_first_visit_finds_nothing(browser, tmp_path):
    assert first_visit(browser, tmp_path, card_top=400)['findings'] == []


def test_a_journey_on_the_main_route_raises_a_cover_to_p1(browser, tmp_path):
    main = {**provisional_map('toy', '', [P.VIEWPORT])['journeys'][0], 'main_route': True}
    found = first_visit(browser, tmp_path, 110, shop_map(main))['findings']
    assert [item['priority'] for item in found] == [D.MAIN_ROUTE_PRIORITY]


def test_walking_to_the_shop_finds_the_prompt_over_the_pad_without_naming_either(browser, tmp_path):
    found = shop_visit(browser, tmp_path, P.BROKEN_LEFT)['findings']
    assert [(item['rule'], item['state'], item['priority']) for item in found] == [('input-intercepted', 'at-shop', 'P1')]
    assert found[0]['controls'] == ['pad', 'prompt'] and found[0]['needs_input'] is True


def test_a_pad_drawn_nowhere_is_walked_and_checked_by_where_the_thumb_starts_it(browser, tmp_path):
    found = shop_visit(browser, tmp_path, P.BROKEN_LEFT, P.NOWHERE_PAGE, move=P.AT_MOVE)['findings']
    assert [(item['rule'], item['state'], item['controls']) for item in found] == [('input-intercepted', 'at-shop', [D.MOVE_ZONE_NAME, 'prompt'])]
    assert 'walk to shop' in found[0]['steps'][-1]


def test_the_fixed_page_with_a_pad_drawn_nowhere_walks_the_same_route_and_finds_nothing(browser, tmp_path):
    result = shop_visit(browser, tmp_path, P.FIXED_LEFT, P.NOWHERE_PAGE, move=P.AT_MOVE)
    assert (result['findings'], [note['status'] for note in result['notes']]) == ([], ['arrived'])


def test_a_place_that_asks_for_a_closer_arrival_is_walked_that_close(browser, tmp_path):
    close = {**shop_map(), 'places': {'shop': {'x': 20, 'z': 0, 'arrive': D.WALK_ARRIVE_UNITS / 4}}}
    url = page_url(tmp_path, P.PAD_PAGE.format(prompt_left=P.FIXED_LEFT))
    note = run_journey(browser, close, SHOP_ITEM, url, tmp_path)['notes'][0]
    assert (note['status'], note['distance'] <= D.WALK_ARRIVE_UNITS / 4) == ('arrived', True)


def test_the_found_state_says_how_the_user_got_there(browser, tmp_path):
    found = shop_visit(browser, tmp_path, P.BROKEN_LEFT)['findings'][0]
    assert any('walk' in step and 'shop' in step for step in found['steps'])
    assert found['viewport'] == {'width': P.VIEWPORT['width'], 'height': P.VIEWPORT['height']}


def test_the_fixed_page_walks_the_same_route_and_finds_nothing(browser, tmp_path):
    result = shop_visit(browser, tmp_path, P.FIXED_LEFT)
    assert result['findings'] == []
    assert [(note['place'], note['status']) for note in result['notes']] == [('shop', 'arrived')]


def test_a_move_zone_that_is_not_on_the_page_is_reported_not_raised(browser, tmp_path):
    result = shop_visit(browser, tmp_path, P.BROKEN_LEFT, move={**P.MOVE, 'selector': '.nothing'})
    assert [note['status'] for note in result['notes']] == ['error'] and result['findings'] == []
