"""Replay a repro spec in fresh, empty-storage browser contexts and report a verdict.

A spec is JSON-shaped: id, viewport, touch, steps, checks, clip. A check is a JS function
returning {ok, facts, boxes}; ok false means the defect is present. Every run is a new
context, so no cookie, storage or service worker carries over. Playwright is imported lazily so
the pure modules stay importable without it.
"""
import contextlib
import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path

import bounty_constants as K
import discovery_constants as D
from bounty_triage import replay_verdict
from page_world import touch_point, walk_page

OVERLAY_JS = """([id, color, width, boxes]) => {
  // A manual popover lives in the top layer, so the boxes show above an open modal dialog too.
  const root = document.createElement('div'); root.id = id; root.popover = 'manual';
  root.style.cssText = 'position:fixed;inset:0;width:100vw;height:100vh;margin:0;padding:0;border:0;background:transparent;'
    + 'overflow:visible;pointer-events:none';
  for (const b of boxes) {
    const d = document.createElement('div'), r = b.rect;
    d.style.cssText = `position:absolute;left:${r[0]}px;top:${r[1]}px;width:${r[2] - r[0]}px;height:${r[3] - r[1]}px;`
      + `border:${width}px solid ${color};box-sizing:border-box`;
    d.title = b.label || ''; root.append(d);
  }
  document.body.append(root); root.showPopover();
}"""


def trace(message):
    """Progress on stderr when BOUNTY_TRACE is set, so a slow or stuck step is visible."""
    if os.environ.get(D.TRACE_ENV):
        print(f'[{time.strftime("%H:%M:%S")}] {message}', file=sys.stderr, flush=True)


@contextlib.contextmanager
def default_launcher(playwright, base_url):
    browser = playwright.chromium.launch()
    try:
        yield browser
    finally:
        browser.close()


def touch_drag(page, step, saved):
    """A real touch drag through CDP, so the page's own hit-testing decides who receives it."""
    cdp = page.context.new_cdp_session(page)
    measure = step.get('measure', '() => null')
    x, y = page.evaluate(step['from_js'], saved) if step.get('from_js') else (step['from']['x'], step['from']['y'])
    saved[step['save']] = {'before': page.evaluate(measure, saved), 'start': [x, y]}
    touch_point(cdp, 'touchStart', x, y)
    for index in range(1, D.DRAG_STEPS + 1):
        share = index / D.DRAG_STEPS
        touch_point(cdp, 'touchMove', x + step['dx'] * share, y + step['dy'] * share)
    try:
        if step.get('hold_until'):  # e.g. frames elapsed: the page, not a timer, says the finger was seen
            wait_for(page, {'js': step['hold_until'], 'timeout_ms': step.get('timeout_ms', D.DEFAULT_TIMEOUT_MS)}, saved)
        else:
            page.wait_for_timeout(D.DRAG_SETTLE_MS)
        saved[step['save']]['after'] = page.evaluate(measure, saved)
    finally:
        touch_point(cdp, 'touchEnd', 0, 0)


def wait_for(page, step, saved):
    deadline = step.get('timeout_ms', D.DEFAULT_TIMEOUT_MS)
    waited = 0
    while not page.evaluate(step['js'], saved):
        if waited >= deadline:
            raise TimeoutError(f"wait step never held: {step['js']}")
        page.wait_for_timeout(D.POLL_MS)
        waited += D.POLL_MS


def run_step(page, step, saved):
    action = step['do']
    if action == 'goto':
        page.goto(step['url'])
    elif action == 'wait':
        wait_for(page, step, saved)
    elif action == 'eval':
        saved[step.get('save', '_')] = page.evaluate(step['js'], saved)
    elif action == 'press':
        page.keyboard.press(step['key'])
    elif action == 'touch_drag':
        touch_drag(page, step, saved)
    elif action == 'walk_to':
        saved[step.get('save', D.WALK_SAVE)] = walk_page(page, step)
    elif action in ('tap', 'click'):
        getattr(page, action)(step['selector'], timeout=D.DEFAULT_TIMEOUT_MS)
    else:
        raise ValueError(f'unknown step: {action}')


def run_checks(page, checks, saved):
    """Return (reproduced, facts by check id, boxes). A check with ok false is the defect."""
    facts, boxes, reproduced = {}, [], False
    for check in checks:
        result = page.evaluate(check['js'], saved)
        if not isinstance(result.get('ok'), bool):  # 1, "true" or null must not decide a verdict
            raise ValueError(f"check {check['id']} returned a non-boolean ok: {result.get('ok')!r}")
        facts[check['id']] = result.get('facts', {})
        if not result['ok']:
            reproduced = True
            boxes += result.get('boxes', [])
    return reproduced, facts, boxes


def context_options(spec, video_dir):
    options = {'viewport': spec['viewport'], 'has_touch': spec.get('touch', False)}
    options.update(spec.get('context', {}))
    if video_dir:
        options.update(record_video_dir=str(video_dir), record_video_size=spec['viewport'])
    return options


def provenance_of(context):
    """Where a run happened, measured: a new context id and whether its storage was empty before goto."""
    state = context.storage_state()
    return {
        'context_id': str(uuid.uuid4()), 'fresh': True,
        'storage_empty': not state.get('cookies') and not state.get('origins'),
    }


def one_run(browser, spec, url, capture, video_dir, prepare, index=0):
    """One fresh-context run. Returns its own record plus the clip path (not part of the receipt)."""
    started = time.monotonic()
    context = browser.new_context(**context_options(spec, video_dir))
    page = context.new_page()
    page.set_default_timeout(D.DEFAULT_TIMEOUT_MS)
    if prepare:
        prepare(context)
    if spec.get('init_script'):
        context.add_init_script(spec['init_script'])
    provenance = provenance_of(context)
    saved = {}
    page.goto(url)
    for number, step in enumerate(spec.get('steps', [])):
        trace(f"step {number} {step['do']}")
        run_step(page, step, saved)
    reproduced, facts, boxes = run_checks(page, spec['checks'], saved)
    if capture:
        page.evaluate(OVERLAY_JS, [D.BOX_OVERLAY_ID, D.BOX_COLOR, D.BOX_WIDTH_PX, boxes])
        page.screenshot(path=str(capture))
    clip = page.video.path() if video_dir else None
    context.close()
    record = {
        'run': index, 'reproduced': reproduced, 'facts': facts, 'boxes': boxes,
        'duration_s': round(time.monotonic() - started, D.DURATION_DIGITS), 'provenance': provenance,
    }
    return record, clip


def replay(spec, url, out_dir, launcher=None, prepare=None, runs=K.REPLAY_RUNS):
    """Replay `spec` at `url` in `runs` fresh contexts. Writes <id>.png, <id>.json and an optional clip."""
    from playwright.sync_api import sync_playwright
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    outcomes, clip_path = [], None
    with sync_playwright() as playwright, (launcher or default_launcher)(playwright, url) as browser:
        for index in range(runs):
            last = index == runs - 1
            capture = out / f"{spec['id']}{D.CAPTURE_SUFFIX}" if index == 0 else None
            video = out / 'video' if last and spec.get('clip') else None
            outcomes.append(one_run(browser, spec, url, capture, video, prepare, index))
        clip_source = outcomes[-1][1]
    if clip_source:
        clip_path = str(out / f"{spec['id']}{D.CLIP_SUFFIX}")
        shutil.move(clip_source, clip_path)
        shutil.rmtree(out / 'video', ignore_errors=True)
    per_run = [record for record, _ in outcomes]
    result = {
        'id': spec['id'], 'url': url, 'viewport': spec['viewport'],
        'runs': [record['reproduced'] for record in per_run], 'per_run': per_run,
        'capture': str(out / f"{spec['id']}{D.CAPTURE_SUFFIX}"), 'clip': clip_path,
    }
    result['verdict'] = replay_verdict(result['runs'])
    (out / f"{spec['id']}{K.RECEIPT_SUFFIX}").write_text(json.dumps(result, indent=2))
    return result
