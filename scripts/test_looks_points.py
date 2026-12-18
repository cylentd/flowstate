"""The note as bullets (ledger #572, Owner 2026-11-21): one point per line, or per sentence when the note is
one line; a leading `Why:`, `Evidence:`, `Risk:` or `Cost:` becomes the point's tag.

Run: python -m pytest scripts/test_looks_points.py
"""
import pytest

import looks_api
from looks_text import HOURS_PER_DAY, note_points
from test_looks_api import NOW, home, item, put, stamp  # noqa: F401  (home is a fixture)


def pt(tag, text):
    return {"tag": tag, "text": text}


@pytest.mark.parametrize("note, points", [
    ("Why: bot wins 100%\nRisk: waves feel short", [pt("why", "bot wins 100%"), pt("risk", "waves feel short")]),
    ("Evidence: 40 sims. Cost: 3 tests rewritten.", [pt("evidence", "40 sims."), pt("cost", "3 tests rewritten.")]),
    ("plain line\nanother", [pt("", "plain line"), pt("", "another")]),
    ("- Risk: dashed bullet\n* why: lower case", [pt("risk", "dashed bullet"), pt("why", "lower case")]),
    ("Note: not a tag we know", [pt("", "Note: not a tag we know")]),
    ("", []),
])
def test_a_note_becomes_points_with_a_tag_for_each_known_prefix(note, points):
    assert note_points(note) == points


@pytest.mark.parametrize("alias", ["Test", "Data", "Sim"])
def test_test_data_and_sim_prefixes_count_as_evidence(alias):
    assert note_points(f"{alias}: 40 runs")[0] == pt("evidence", "40 runs")


def test_a_stale_item_sinks_below_fresh_ones_of_its_priority_but_stays_above_a_lower_priority(home):
    stale_hours = looks_api.STALE_DAYS * HOURS_PER_DAY + 1
    put(home, [
        item(1, updated=stamp(stale_hours)),
        item(2, updated=stamp(1)),
        item(3, updated=stamp(stale_hours + 5), priority=1),
        item(4, updated=stamp(2), priority=3),
    ])
    assert [i["id"] for i in looks_api.build_payload(NOW)["open"]] == [3, 2, 1, 4]


@pytest.mark.parametrize("note, points", [
    ("Why: a\nEvidence: b\nRisk: c\nd", [pt("why", "a")]),
    ("Cost: a\nEvidence: b\nRisk: c\nd\nWhy: e\nCost: f\nWhy: g", [pt("why", "e"), pt("cost", "a")]),
    ("Evidence: a\nRisk: b\nc", []),
])
def test_the_page_gets_only_the_first_why_and_cost_in_that_order(home, note, points):
    put(home, [item(1, note=note)])
    out = looks_api.build_payload(NOW)["open"][0]
    assert (out["lead_points"], out.get("rest_points", [])) == (points, [])
