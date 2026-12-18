"""`bounty.py discover` as a subprocess, and its output feeding `triage` and the deterministic gate."""
import json
import subprocess
import sys
from pathlib import Path

import discovery_constants as D
import discover_pages as P

CLI = str(Path(__file__).with_name('bounty.py'))
SHOP = {'id': 'visit-shop', 'screen': 'main', 'steps': [{'do': 'walk_to', 'place': 'shop'}]}
MAP = {'version': D.JOURNEY_MAP_VERSION, 'project': 'toy', 'page': '', 'viewports': [P.VIEWPORT], 'places': {'shop': {'x': 20, 'z': 0}},
       'inputs': {'move': P.MOVE}, 'journeys': [SHOP]}


def bounty(*args):
    return subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True)


def discover(tmp_path, html, journey_map=None, *extra):
    page = tmp_path / 'page.html'
    page.write_text(html)
    args = ['discover', '--url', page.as_uri(), '--out', str(tmp_path / 'out'), '--project', 'toy', *extra]
    if journey_map is not None:
        (tmp_path / 'map.json').write_text(json.dumps(journey_map))
        args += ['--map', str(tmp_path / 'map.json')]
    return bounty(*args)


def test_discover_writes_findings_replays_and_coverage_and_the_gate_blocks_on_them(tmp_path):
    got = discover(tmp_path, P.PAD_PAGE.format(prompt_left=P.BROKEN_LEFT), MAP)
    out = tmp_path / 'out'
    assert (got.returncode, json.loads(got.stdout)['findings']) == (0, 1)
    assert {'findings.json', 'replays.json', 'coverage.json'} <= {path.name for path in out.iterdir()}
    triaged = bounty('triage', '--findings', str(out / 'findings.json'), '--replays', str(out / 'replays.json'), '--check-files', str(out),
                     '--enforce-gate')
    assert (triaged.returncode, json.loads(triaged.stdout)['gate']['blocked']) == (1, True)


def test_with_no_map_discover_still_covers_the_first_visit_on_every_default_viewport(tmp_path):
    got = discover(tmp_path, P.CARD_PAGE.format(card_top=110))
    coverage = json.loads((tmp_path / 'out' / 'coverage.json').read_text())
    assert (got.returncode, coverage['provisional'], coverage['totals']['runs']) == (0, True, len(D.DEFAULT_VIEWPORTS))
    assert json.loads(got.stdout)['findings'] == 1  # the same card on both viewports is one finding, not two


def test_a_map_that_does_not_validate_is_named_and_the_provisional_journey_runs_instead(tmp_path):
    got = discover(tmp_path, P.CARD_PAGE.format(card_top=400), {**MAP, 'version': 99})
    assert json.loads(got.stdout)['map_errors'] == [f'version must be {D.JOURNEY_MAP_VERSION}']
    assert json.loads((tmp_path / 'out' / 'coverage.json').read_text())['provisional'] is True


def test_a_run_budget_leaves_the_rest_in_the_coverage_receipt_as_uncovered(tmp_path):
    two = {**MAP, 'journeys': [SHOP, {**SHOP, 'id': 'visit-shop-again'}]}
    discover(tmp_path, P.PAD_PAGE.format(prompt_left=P.FIXED_LEFT), two, '--max-runs', '1')
    coverage = json.loads((tmp_path / 'out' / 'coverage.json').read_text())
    assert [(item['journey'], item['limit']) for item in coverage['uncovered']] == [('visit-shop-again', 'max_runs')]
