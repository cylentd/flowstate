"""The whole discovery pipeline on a pad page: journeys, fresh-context replays, evidence files and the coverage receipt."""
from pathlib import Path

import pytest

import bounty_constants as K
import discovery_constants as D
import discover_pages as P
from bounty_evidence import file_errors
from bounty_finding import evidence_errors
from discover import discover

SHOP_JOURNEY = {'id': 'visit-shop', 'screen': 'main', 'steps': [{'do': 'walk_to', 'place': 'shop'}]}
SHOP_MAP = {'version': D.JOURNEY_MAP_VERSION, 'project': 'toy', 'page': '', 'viewports': [P.VIEWPORT], 'places': {'shop': {'x': 20, 'z': 0}},
            'inputs': {'move': P.MOVE}, 'journeys': [SHOP_JOURNEY]}


def run(folder, prompt_left, **over):
    page = folder / 'page.html'
    page.write_text(P.PAD_PAGE.format(prompt_left=prompt_left))
    limits = over.pop('limits', None)
    return discover({**SHOP_MAP, **over}, page.as_uri(), folder / 'out', limits=limits), folder / 'out'


@pytest.fixture(scope='module')
def broken(tmp_path_factory):
    return run(tmp_path_factory.mktemp('broken'), P.BROKEN_LEFT)


def test_each_finding_is_replayed_in_fresh_contexts_and_reproduces_every_time(broken):
    got, _ = broken
    assert got['replays'][got['findings'][0]['fingerprint']]['runs'] == [True] * K.REPLAY_RUNS
    assert got['coverage']['replay_errors'] == []


def test_the_finding_is_complete_evidence_with_its_capture_and_clip_on_disk(broken):
    got, out = broken
    finding = got['findings'][0]
    assert file_errors(finding, out) == [] and evidence_errors(finding, files_under=out) == []
    assert Path(out / finding['clip']).exists() and Path(out / finding['capture']).exists()


def test_the_coverage_receipt_counts_the_journey_and_its_cost(broken):
    totals = broken[0]['coverage']['totals']
    assert (totals['runs'], totals['findings'], totals['model_cost'], totals['uncovered']) == (1, 1, 0.0, 0)


def test_the_receipt_counts_sightings_and_unique_findings_apart_and_the_finding_lists_its_sightings(broken):
    got = broken[0]
    assert (got['coverage']['totals']['sightings'], got['coverage']['totals']['unique_findings']) == (1, 1)
    assert [item['viewport'] for item in got['findings'][0]['sightings']] == [{'width': P.VIEWPORT['width'], 'height': P.VIEWPORT['height']}]


def test_a_fixed_page_has_no_findings_and_nothing_to_replay(tmp_path):
    got, _ = run(tmp_path, P.FIXED_LEFT)
    assert (got['findings'], got['replays']) == ([], {})


def test_a_journey_beyond_the_run_budget_is_named_uncovered_not_dropped(tmp_path):
    second = {**SHOP_JOURNEY, 'id': 'visit-shop-again'}
    got, _ = run(tmp_path, P.FIXED_LEFT, journeys=[SHOP_JOURNEY, second], limits={'max_runs': 1})
    assert [(item['journey'], item['reason']) for item in got['coverage']['uncovered']] == [('visit-shop-again', D.NOT_RUN_BUDGET)]
