"""#2202: a child item's ask may carry the receipt recorded for its parent item on unchanged captures."""
import json

import pytest
from test_taste_correction import ORCHESTRATOR, store  # noqa: F401  (fixture)
from test_taste_gate import DOCK, env, permit, run, shot  # noqa: F401  (fixtures)

PARENT, CHILD, OTHER = 1, 2, 3


@pytest.fixture
def family(run):
    """Item 1 (from `run`), its child 2 and an unrelated item 3."""
    assert run("add", "--repo", "alpha", "--title", "Child", "--parent", str(PARENT)).returncode == 0
    assert run("add", "--repo", "alpha", "--title", "Other").returncode == 0
    return run


def record_for(run, shot, item_id, verdict, round_no, *extra):
    permit(shot.parent.parent)
    result = run("taste-record", "--verdict", verdict, "--round", str(round_no), "--reviewer", "taste-reviewer",
                 "--capture", str(shot), "--item", str(item_id), *extra)
    assert result.returncode == 0, result.stderr


def ask_for(run, item_id, shot):
    return run("ask", str(item_id), "--question", "Which size?", "--capture", str(shot))


def stored(run, item_id):
    return next(i for i in json.loads(run("list", "--json").stdout) if i["id"] == item_id)


def test_a_child_ask_uses_the_parents_receipt_without_a_new_round(family, shot):
    record_for(family, shot, PARENT, "PASS", 1)
    receipt = (shot.parent / "taste.json").read_bytes()

    result = ask_for(family, CHILD, shot)

    assert result.returncode == 0, result.stderr
    assert stored(family, CHILD)["taste"]["round"] == 1
    assert "taste_rounds" not in stored(family, CHILD)
    assert (shot.parent / "taste.json").read_bytes() == receipt


@pytest.mark.parametrize("owner, asker", [(OTHER, CHILD), (CHILD, PARENT), (PARENT, OTHER)],
                         ids=["unrelated-item", "childs-receipt-on-parent", "parents-receipt-on-non-child"])
def test_a_receipt_from_an_item_that_is_not_the_parent_is_refused(family, shot, owner, asker):
    record_for(family, shot, owner, "PASS", 1)

    result = ask_for(family, asker, shot)

    assert result.returncode == 2
    assert f"taste receipt must be recorded for item #{asker}" in result.stderr


def test_a_changed_capture_voids_the_parents_receipt_for_the_child(family, shot):
    record_for(family, shot, PARENT, "PASS", 1)
    shot.write_bytes(shot.read_bytes() + b"x")

    result = ask_for(family, CHILD, shot)

    assert result.returncode == 2 and "changed or is missing" in result.stderr


@pytest.mark.parametrize("rounds, exit_code, said", [(2, 2, "park only from round 3"), (3, 0, "")],
                         ids=["below-floor", "at-floor"])
def test_the_parents_iterate_receipt_parks_a_child_only_from_the_round_floor(family, shot, rounds, exit_code, said):
    for number in range(1, rounds + 1):
        record_for(family, shot, PARENT, "ITERATE", number, "--fix", DOCK)

    result = ask_for(family, CHILD, shot)

    assert result.returncode == exit_code and said in result.stderr, result.stderr


def test_a_child_ask_uses_the_round_the_orchestrator_corrected_on_the_parent(store, family, env, shot):
    record_for(family, shot, PARENT, "ITERATE", 1, "--fix", DOCK)
    env["T3CODE_THREAD_ID"] = ORCHESTRATOR
    corrected = family("taste-correct", "--item", str(PARENT), "--round", "3", "--capture", str(shot),
                       "--reason", "two earlier reviews")
    assert corrected.returncode == 0, corrected.stderr

    env.pop("T3CODE_THREAD_ID")

    result = ask_for(family, CHILD, shot)

    assert result.returncode == 0, result.stderr
    assert stored(family, CHILD)["taste"]["round"] == 3
