"""Active-work views after a land: a landed item keeps its last owner, and no active view counts it.

land-record leaves `owner` as the last assignee (often `qa`). That is history, not current work, as long
as --open, --running and brief leave the landed item out of what is in flight. A running item owned by
qa is the positive control: the same views must show it.
"""
import json

import pytest


@pytest.fixture()
def qa_items(cli):
    """#1 landed with owner qa, as land-record leaves it; #2 running with owner qa."""
    for title in ("Shipped", "In QA"):
        assert cli("add", "--repo", "demo", "--title", title, "--owner", "qa").returncode == 0
    assert cli("set", "1", "--state", "landed", "--note", "abc123: shipped").returncode == 0
    assert cli("set", "2", "--state", "running").returncode == 0
    return cli


def test_list_open_holds_the_running_qa_item_and_not_the_landed_one(qa_items):
    assert [i["id"] for i in json.loads(qa_items("list", "--open", "--json").stdout)] == [2]


def test_list_running_shows_qa_on_the_running_item_only(qa_items):
    lines = qa_items("list", "--running").stdout.splitlines()
    assert [line.split()[0] for line in lines if "owner=qa" in line] == ["#2"]


def test_brief_marks_the_landed_item_landed_without_an_owner(qa_items):
    lines = qa_items("brief", "--repo", "demo").stdout.splitlines()
    assert [line for line in lines if line.startswith("#1 ")] == ["#1 [landed] Shipped"]
