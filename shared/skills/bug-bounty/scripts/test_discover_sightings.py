"""One defect seen on several devices is one finding that keeps every sighting; no device's evidence is dropped."""
import pytest

from discover import aggregate, keep_first_specs

PHONE = {'width': 390, 'height': 844}
DESKTOP = {'width': 1500, 'height': 920}


def sighting(fingerprint, viewport, **over):
    base = {'fingerprint': fingerprint, 'viewport': viewport, 'finder': 'journey:first-visit', 'state': 'first-visit',
            'steps': [f"open at {viewport['width']}x{viewport['height']}"], 'measured': {'sharedPx': f"{viewport['width']}"},
            'capture': f'{fingerprint}.png'}
    return {**base, **over}


def test_the_same_fingerprint_on_two_viewports_is_one_finding_with_both_viewports():
    got = aggregate([sighting('aaa', PHONE), sighting('aaa', DESKTOP)])
    assert [(item['fingerprint'], item['viewports']) for item in got] == [('aaa', [PHONE, DESKTOP])]


def test_each_sighting_keeps_its_own_viewport_steps_and_measurements():
    got = aggregate([sighting('aaa', PHONE), sighting('aaa', DESKTOP)])[0]['sightings']
    assert [(s['viewport'], s['steps'], s['measured']) for s in got] == [
        (PHONE, ['open at 390x844'], {'sharedPx': '390'}), (DESKTOP, ['open at 1500x920'], {'sharedPx': '1500'})]


def test_the_first_sighting_stays_the_primary_evidence():
    got = aggregate([sighting('aaa', PHONE), sighting('aaa', DESKTOP)])[0]
    assert (got['viewport'], got['measured']) == (PHONE, {'sharedPx': '390'})


def test_desktop_only_sightings_of_other_fingerprints_survive():
    got = aggregate([sighting('aaa', PHONE), sighting('bbb', DESKTOP), sighting('ccc', DESKTOP)])
    assert [item['fingerprint'] for item in got] == ['aaa', 'bbb', 'ccc']


def test_a_viewport_seen_twice_is_listed_once_but_both_sightings_are_kept():
    got = aggregate([sighting('aaa', PHONE, state='first-visit'), sighting('aaa', PHONE, state='at-shop')])[0]
    assert (got['viewports'], [s['state'] for s in got['sightings']]) == ([PHONE], ['first-visit', 'at-shop'])


@pytest.mark.parametrize('count', [1, 2, 5])
def test_the_input_findings_are_not_modified(count):
    original = [sighting('aaa', PHONE) for _ in range(count)]
    aggregate(original)
    assert all('sightings' not in item for item in original)


def test_the_replay_spec_of_the_first_sighting_is_the_one_kept():
    specs = {'aaa': {'viewport': PHONE}}
    keep_first_specs(specs, {'aaa': {'viewport': DESKTOP}, 'bbb': {'viewport': DESKTOP}})
    assert specs == {'aaa': {'viewport': PHONE}, 'bbb': {'viewport': DESKTOP}}
