"""The replay runner on fixture pages: a card that covers a button, and a button over a drag zone."""
import json

import pytest
from PIL import Image

import bounty_constants as K
import discovery_constants as D
from replay import replay

CARD_PAGE = """<!doctype html><body style="margin:0"><button id="build" style="position:absolute;left:20px;top:100px;width:50px;height:30px">Build</button>
<div id="card" style="position:absolute;left:10px;top:{card_top}px;width:200px;height:200px">card</div>
<script>localStorage.setItem('visits', String(Number(localStorage.getItem('visits') || 0) + 1));</script></body>"""
PAD_PAGE = """<!doctype html><body style="margin:0;touch-action:none"><div id="zone" style="position:absolute;left:0;top:0;width:200px;height:300px"></div>
@@cover@@<script>window.moved = 0, window.y0 = null;
addEventListener('touchstart', e => { if (!e.target.closest('button')) window.y0 = e.touches[0].clientY; });
addEventListener('touchmove', e => { if (window.y0 !== null) window.moved = Math.abs(e.touches[0].clientY - window.y0); });</script></body>"""
COVER = '<button id="prompt" style="position:absolute;left:10px;top:130px;width:100px;height:44px">Open</button>'
OVERLAP_JS = """() => { const c = document.querySelector('#card').getBoundingClientRect(), b = document.querySelector('#build').getBoundingClientRect();
  const w = Math.min(c.right, b.right) - Math.max(c.left, b.left), h = Math.min(c.bottom, b.bottom) - Math.max(c.top, b.top);
  const hit = w > 0 && h > 0; return {ok: !hit, facts: {sharedPx: hit ? w + 'x' + h : '0x0'}, boxes: [{rect: [b.left, b.top, b.right, b.bottom], label: 'Build'}]}; }"""
DRAG_STEP = {'do': 'touch_drag', 'from': {'x': 100, 'y': 150}, 'dx': 0, 'dy': -60, 'measure': '() => window.moved', 'save': 'drag'}
MOVED_JS = "(saved) => ({ok: saved.drag.after >= 1, facts: {moved: saved.drag.after}})"


def page_url(tmp_path, name, html):
    path = tmp_path / f'{name}.html'
    path.write_text(html)
    return path.as_uri()


def pad_html(cover):
    return PAD_PAGE.replace('@@cover@@', cover)


def overlap_spec(**over):
    spec = {'id': 'card-over-build', 'viewport': {'width': 390, 'height': 844}, 'touch': True, 'checks': [{'id': 'no-overlap', 'js': OVERLAP_JS}]}
    return {**spec, **over}


def test_overlap_reproduces_in_every_fresh_run_and_boxes_the_capture(tmp_path):
    url = page_url(tmp_path, 'broken', CARD_PAGE.format(card_top=90))
    got = replay(overlap_spec(), url, tmp_path / 'out')
    assert (got['verdict'], got['runs']) == (K.REPRODUCED, [True] * K.REPLAY_RUNS)
    assert got['per_run'][0]['facts']['no-overlap']['sharedPx'] == '50x30'
    assert (tmp_path / 'out' / 'card-over-build.png').stat().st_size > 0


MODAL_PAGE = """<!doctype html><body style="margin:0;background:#fff"><dialog id="m" style="margin:0;border:0;padding:0;position:fixed;left:0;top:0;
width:200px;height:200px;background:#fff"></dialog><script>document.querySelector('#m').showModal();</script></body>"""
BOX_AT = [40, 40, 120, 120]


def test_the_red_box_is_drawn_over_a_modal_dialog_in_the_top_layer(tmp_path):
    url = page_url(tmp_path, 'modal', MODAL_PAGE)
    check = {'id': 'c', 'js': f"() => ({{ok: false, facts: {{}}, boxes: [{{rect: {BOX_AT}, label: 'x'}}]}})"}
    replay(overlap_spec(id='modal', checks=[check]), url, tmp_path / 'out')
    shot = Image.open(tmp_path / 'out' / 'modal.png').convert('RGB')
    assert shot.getpixel((BOX_AT[0] + 1, BOX_AT[1] + 40)) == tuple(int(D.BOX_COLOR[i:i + 2], 16) for i in (1, 3, 5))


def test_a_fixed_page_does_not_reproduce(tmp_path):
    url = page_url(tmp_path, 'fixed', CARD_PAGE.format(card_top=400))
    got = replay(overlap_spec(), url, tmp_path / 'out')
    assert (got['verdict'], got['per_run'][0]['facts']['no-overlap']['sharedPx']) == (K.NOT_REPRODUCED, '0x0')


def test_every_run_starts_from_empty_storage(tmp_path):
    url = page_url(tmp_path, 'broken', CARD_PAGE.format(card_top=90))
    visits = {'id': 'visits', 'js': "() => ({ok: localStorage.getItem('visits') !== '1', facts: {visits: localStorage.getItem('visits')}})"}
    got = replay(overlap_spec(checks=[visits]), url, tmp_path / 'out')
    assert got['per_run'][0]['facts']['visits'] == {'visits': '1'}
    assert got['runs'] == [True] * K.REPLAY_RUNS


@pytest.mark.parametrize('cover,verdict', [(COVER, K.REPRODUCED), ('', K.NOT_REPRODUCED)])
def test_a_drag_from_the_zone_centre_is_delivered_only_when_nothing_covers_it(tmp_path, cover, verdict):
    url = page_url(tmp_path, 'pad', pad_html(cover))
    spec = overlap_spec(id='pad', steps=[DRAG_STEP], checks=[{'id': 'moved', 'js': MOVED_JS}])
    assert replay(spec, url, tmp_path / 'out')['verdict'] == verdict


def test_the_finger_stays_down_until_the_page_reports_it_has_seen_the_drag(tmp_path):
    url = page_url(tmp_path, 'pad', pad_html(''))
    held = {**DRAG_STEP, 'hold_until': '(saved) => false', 'timeout_ms': 300}
    spec = overlap_spec(id='pad', steps=[held], checks=[{'id': 'moved', 'js': MOVED_JS}])
    with pytest.raises(TimeoutError, match='never held'):
        replay(spec, url, tmp_path / 'out')


def test_a_drag_can_start_where_the_page_says_the_control_is(tmp_path):
    url = page_url(tmp_path, 'pad', pad_html(COVER))
    step = {**DRAG_STEP, 'from': None, 'from_js': '() => [100, 150]'}
    spec = overlap_spec(id='pad', steps=[step], checks=[{'id': 'moved', 'js': MOVED_JS}])
    assert replay(spec, url, tmp_path / 'out')['verdict'] == K.REPRODUCED


def test_a_key_press_step_reaches_the_page(tmp_path):
    html = "<!doctype html><body><script>addEventListener('keydown', e => { window.key = e.key; });</script></body>"
    url = page_url(tmp_path, 'key', html)
    check = {'id': 'key', 'js': '() => ({ok: window.key !== "Escape", facts: {key: window.key}})'}
    got = replay(overlap_spec(id='key', steps=[{'do': 'press', 'key': 'Escape'}], checks=[check]), url, tmp_path / 'out')
    assert (got['verdict'], got['per_run'][0]['facts']['key']) == (K.REPRODUCED, {'key': 'Escape'})


def test_an_input_spec_keeps_a_clip(tmp_path):
    url = page_url(tmp_path, 'pad', pad_html(COVER))
    spec = overlap_spec(id='pad', clip=True, steps=[DRAG_STEP], checks=[{'id': 'moved', 'js': MOVED_JS}])
    got = replay(spec, url, tmp_path / 'out')
    assert got['clip'].endswith('pad.webm')
    assert json.loads((tmp_path / 'out' / 'pad.json').read_text())['verdict'] == K.REPRODUCED
