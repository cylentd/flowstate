"""Run the generic detectors (detectors.js) on a page. No browser is started here."""
from pathlib import Path

import discovery_constants as D

SOURCE = Path(__file__).with_name(D.DETECTOR_FILE).read_text()


def options(rule=None, controls=None, move=None):
    """What detectors.js needs: the thresholds from the constants file, and the optional recheck filter and move zone."""
    return {'minOverlapPx': D.DETECTOR_MIN_OVERLAP_PX, 'maxSamples': D.DETECTOR_MAX_SAMPLES, 'scrimShare': D.DETECTOR_SCRIM_SHARE,
            'nameMax': D.DETECTOR_NAME_MAX, 'rule': rule, 'controls': controls, 'move': move,
            'moveZoneName': D.MOVE_ZONE_NAME, 'moveSpreadPx': D.MOVE_SPREAD_PX}


def detect(page, rule=None, controls=None, move=None):
    """Findings on the page as it is now. With `rule` and `controls`, only that finding is looked for again."""
    return page.evaluate(SOURCE, options(rule, controls, move))


def check_js(rule, controls, move):
    """A replay check: ok while the finding is gone. Embeds detectors.js so a replay needs nothing else on the page."""
    import json
    return (f'() => {{ const found = ({SOURCE})({json.dumps(options(rule, controls, move))}); '
            f'return {{ok: found.length === 0, facts: {{found: found.map((item) => item.measured)}}, '
            f'boxes: found.flatMap((item) => item.boxes)}}; }}')
