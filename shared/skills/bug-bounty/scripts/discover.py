"""Blind discovery: walk ordinary user journeys in a fresh page and let generic detectors look at every settled state.

Nothing here names a control. The map says where a user goes and where the move zone is; the detectors report what the
page shows. Each finding carries a replay spec, and `discover` replays every spec in fresh contexts before it is trusted.
"""
import time
from pathlib import Path

import bounty_constants as K
import discovery_constants as D
import detectors
from bounty_finding import fingerprint
from journey import coverage_receipt, execute, plan, resolve_steps
from replay import default_launcher, replay, run_step


def size_of(viewport):
    return {'width': viewport['width'], 'height': viewport['height']}


def step_text(step):
    if step['do'] == 'walk_to':
        x, z = step['target']
        zone = step['move'].get('selector') or D.MOVE_ZONE_NAME
        return f"walk to {step['place']} ({x}, {z}) by dragging {zone} like a thumb on a pad"
    return f"{step['do']} {step.get('selector') or step.get('key') or step.get('js') or ''}".strip()


def state_of(step, journey, number):
    if step['do'] == 'walk_to':
        return f"{D.STATE_AT_PREFIX}{step['place']}"
    return f"after-{journey['id']}-{number}"


class Visit:
    """One journey on one viewport in one fresh page; collects the findings and their replay specs."""

    def __init__(self, journey_map, journey, viewport, page):
        self.map, self.journey, self.viewport, self.page = journey_map, journey, viewport, page
        self.move = (journey_map.get('inputs') or {}).get('move')
        self.found, self.specs, self.notes = {}, {}, []

    def priority(self, rule):
        base = D.DETECTOR_PRIORITY[rule]
        main = self.journey.get('main_route') and rule == D.RULE_PARTIAL_COVER
        return min(base, D.MAIN_ROUTE_PRIORITY) if main else base

    def open_text(self):
        touch = ' touch' if self.viewport.get('touch') else ''
        return f"open {self.map.get('page') or '/'} at {self.viewport['width']}x{self.viewport['height']}{touch} with empty storage"

    def finding(self, hit, state, steps):
        walks = [step for step in steps if step['do'] == 'walk_to']
        finding = {
            'project': self.map['project'], 'state': state, 'rule': hit['rule'], 'controls': hit['controls'],
            'priority': self.priority(hit['rule']), 'source': D.SOURCE_BLIND, 'finder': f"journey:{self.journey['id']}",
            'method': K.METHOD_DETERMINISTIC, 'title': D.TITLES[hit['rule']].format(*hit['controls']),
            'viewport': size_of(self.viewport), 'seed': D.SEED_EMPTY, 'steps': [self.open_text()] + [step_text(step) for step in steps],
            'measured': hit['measured'], 'needs_input': bool(walks), 'clip': None,
        }
        finding['fingerprint'] = fingerprint(finding)
        finding['capture'] = f"{finding['fingerprint']}{D.CAPTURE_SUFFIX}"
        finding['clip'] = f"{finding['fingerprint']}{D.CLIP_SUFFIX}" if walks else None
        return finding

    def spec(self, finding, steps):
        check = detectors.check_js(finding['rule'], finding['controls'], self.move)
        spec = {'id': finding['fingerprint'], 'viewport': size_of(self.viewport), 'touch': self.viewport.get('touch', False),
                'context': dict(self.map.get('context') or {}),
                'steps': [dict(step) for step in steps], 'checks': [{'id': finding['rule'], 'js': check}], 'clip': finding['needs_input']}
        return {**spec, **({'init_script': self.map['init_script']} if self.map.get('init_script') else {})}

    def observe(self, state, steps):
        """Run every detector on the settled page. The first sighting of a rule and control pair is the finding."""
        self.page.wait_for_timeout(D.STEP_SETTLE_MS)
        for hit in detectors.detect(self.page, move=self.move):
            key = (hit['rule'], tuple(hit['controls']))
            if key not in self.found:
                self.found[key] = self.finding(hit, state, steps)
                self.specs[self.found[key]['fingerprint']] = self.spec(self.found[key], steps)

    def walked(self, step, number, walk):
        self.notes.append({'step': number, 'place': step['place'], 'status': walk['status'], 'distance': round(walk['distance'], 1)})

    def failed(self, step, number, error):
        self.notes.append({'step': number, 'place': step.get('place'), 'status': 'error', 'error': str(error)[:D.ERROR_MAX]})


def prepare_context(browser, journey_map, viewport, prepare):
    context = browser.new_context(viewport=size_of(viewport), has_touch=viewport.get('touch', False), **(journey_map.get('context') or {}))
    if prepare:
        prepare(context)
    if journey_map.get('init_script'):
        context.add_init_script(journey_map['init_script'])
    return context


def run_journey(browser, journey_map, item, url, out_dir, prepare=None):
    """One journey on one viewport in a fresh context. `out_dir` is where captures go if a caller asks for them."""
    journey = next(entry for entry in journey_map['journeys'] if entry['id'] == item['journey'])
    viewport = next(entry for entry in journey_map['viewports'] if entry['id'] == item['viewport'])
    context = prepare_context(browser, journey_map, viewport, prepare)
    try:
        page = context.new_page()
        page.set_default_timeout(D.DEFAULT_TIMEOUT_MS)
        visit = Visit(journey_map, journey, viewport, page)
        page.goto(url)
        advance(visit, resolve_steps(journey, journey_map), len(journey_map.get('setup') or []))
    finally:
        context.close()
    return {'findings': list(visit.found.values()), 'specs': visit.specs, 'notes': visit.notes, 'model_cost': 0.0}


def advance(visit, steps, setup):
    """Run the setup steps unobserved, look at the first-visit state, then look again after each journey step."""
    saved, done = {}, []
    if not setup:
        visit.observe(D.STATE_FIRST_VISIT, done)
    for number, step in enumerate(steps):
        try:
            run_step(visit.page, step, saved)
        except Exception as error:  # a broken step ends this journey, reported, not the whole run
            visit.failed(step, number, error)
            return
        done = done + [step]
        if step['do'] == 'walk_to':
            visit.walked(step, number, saved[D.WALK_SAVE])
        if number >= setup:
            visit.observe(state_of(step, visit.journey, number), done)
        if number == setup - 1:
            visit.observe(D.STATE_FIRST_VISIT, done)


def sighting_of(finding):
    """What one visit saw: where (viewport, state, finder) and the evidence it measured."""
    return {name: finding.get(name) for name in D.SIGHTING_FIELDS}


def aggregate(findings):
    """One finding per fingerprint. The first sighting is the primary evidence; every sighting and viewport is kept."""
    merged = {}
    for finding in findings:
        entry = merged.setdefault(finding['fingerprint'], {**finding, 'viewports': [], 'sightings': []})
        if finding['viewport'] not in entry['viewports']:
            entry['viewports'].append(finding['viewport'])
        entry['sightings'].append(sighting_of(finding))
    return list(merged.values())


def keep_first_specs(specs, new):
    """The replay spec matches the primary (first) sighting, so a later device never replaces it."""
    for fingerprint_, spec in new.items():
        specs.setdefault(fingerprint_, spec)


def confirm(findings, specs, url, out, replay_fn, launcher, prepare):
    """Replay each finding's spec in fresh contexts. A replay that crashes is reported, never turned into a verdict."""
    replays, errors = {}, []
    for finding in findings:
        try:
            replays[finding['fingerprint']] = replay_fn(specs[finding['fingerprint']], url, out, launcher=launcher, prepare=prepare)
        except Exception as error:
            errors.append({'fingerprint': finding['fingerprint'], 'error': str(error)[:D.ERROR_MAX]})
    return replays, errors


def discover(journey_map, url, out_dir, scope=D.JOURNEY_SCOPE_NIGHTLY, changed=None, dep_map=None, critical=None, limits=None,
             launcher=None, prepare=None, replay_fn=replay, clock=time.monotonic):
    """Findings, their replays keyed by fingerprint, and the coverage receipt (what ran, what it cost, what did not run)."""
    from playwright.sync_api import sync_playwright
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    specs = {}

    def run_fn(item):
        result = run_journey(browser, journey_map, item, url, out, prepare)
        keep_first_specs(specs, result['specs'])
        return result

    planned = plan(journey_map, scope, changed, dep_map, critical, limits)
    with sync_playwright() as playwright, (launcher or default_launcher)(playwright, url) as browser:
        executed = execute(planned, run_fn, limits or {}, clock)
    findings = aggregate(executed['findings'])
    replays, errors = confirm(findings, specs, url, out, replay_fn, launcher, prepare)
    receipt = coverage_receipt(journey_map, executed)
    receipt['totals'] = {**receipt['totals'], 'sightings': receipt['totals']['findings'], 'unique_findings': len(findings)}
    return {'findings': findings, 'replays': replays, 'coverage': {**receipt, 'replay_errors': errors}}
