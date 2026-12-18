"""#1535: taste rounds count per ledger item, so a look moved to a new capture folder keeps its round."""
import pytest
from test_taste_gate import DOCK, PNG, ask, env, item, permit, run, shot  # noqa: F401  (fixtures)


@pytest.fixture
def second_shot(tmp_path):
    folder = tmp_path / "caps-two"
    folder.mkdir()
    path = folder / "later.png"
    path.write_bytes(PNG)
    return path


def record(run, path, round_no, *extra):
    permit(path.parent.parent)
    return run("taste-record", "--verdict", "ITERATE", "--round", str(round_no), "--reviewer", "taste-reviewer",
               "--capture", str(path), "--fix", DOCK, *extra)


def test_a_new_folder_continues_the_items_round_count(run, shot, second_shot):
    for number in (1, 2):
        assert record(run, shot, number, "--item", "1").returncode == 0

    third = record(run, second_shot, 3, "--item", "1")

    assert third.returncode == 0, third.stderr
    assert run("ask", "1", "--question", "Look ok?", "--capture", str(second_shot)).returncode == 0
    assert item(run)["taste"]["round"] == 3


def test_a_new_folder_still_refuses_round_one_for_an_item_that_already_has_rounds(run, shot, second_shot):
    assert record(run, shot, 1, "--item", "1").returncode == 0

    again = record(run, second_shot, 1, "--item", "1")

    assert again.returncode == 2 and "round must be 2" in again.stderr


def test_without_an_item_the_folder_alone_counts_rounds(run, shot, second_shot):
    assert record(run, shot, 1, "--item", "1").returncode == 0

    assert record(run, second_shot, 1).returncode == 0


def test_an_unknown_item_refuses_before_a_receipt_is_written(run, shot):
    result = record(run, shot, 1, "--item", "99")

    assert result.returncode == 2 and "no item with id 99" in result.stderr
    assert not (shot.parent / "taste.json").exists()
