import json
import os

import pytest

from test_flowstate import PORTABLE, output, run_cli


class CliLedger:
    def __init__(self, path):
        self.path = path
        self.env = dict(os.environ, FLOWSTATE_DIR=str(path), PYTHONPATH="")
        self.env.pop("T3CODE_THREAD_ID", None)  # These commands run as the user's own terminal.

    def run(self, *args):
        return run_cli(self.path, self.env, *args, script=PORTABLE)

    def call(self, *args):
        return output(self.path, self.env, *args, script=PORTABLE)

    def add(self, title, *args):
        return self.call("add", "--repo", "demo", "--title", title, *args)

    def read(self):
        return json.loads((self.path / "ledger.json").read_text(encoding="utf-8"))["items"]


@pytest.fixture
def ledger(tmp_path):
    return CliLedger(tmp_path)


@pytest.fixture
def hierarchy(ledger):
    goal = ledger.add("Goal", "--kind", "goal")
    epic = ledger.add("Epic", "--kind", "epic", "--parent", goal, "--design-ref", "TODO.md#design")
    legacy = ledger.add("Legacy", "--pair", "9001")
    ledger.call("set", legacy, "--parent", epic)
    closed = ledger.add("Finished", "--kind", "story", "--parent", epic, "--state", "landed")
    story = ledger.add("Open", "--kind", "story", "--parent", epic, "--after", closed)
    ledger.call("set", story, "--after", legacy, "--acceptance-ref", "AC-123.1")
    return goal, epic, legacy, closed, story


def test_ac_753_2_tree_shows_hierarchy_and_references(ledger, hierarchy):
    goal, epic, legacy, closed, story = hierarchy
    before = ledger.read()

    visible = ledger.call("tree", goal)

    assert visible.splitlines() == [
        f"#{goal} goal [queued] Goal",
        f"  #{epic} epic [queued] Epic | design TODO.md#design",
        f"    #{legacy} task [queued] Legacy | pair #9001",
        f"    #{story} story [queued] Open | after #{closed}, #{legacy} | acceptance AC-123.1",
    ]
    assert ledger.read() == before


def test_ac_753_2_tree_hides_closed_items_unless_requested(ledger, hierarchy):
    goal, _, _, closed, _ = hierarchy

    visible = ledger.call("tree", goal)
    all_items = ledger.call("tree", goal, "--all")

    visible_lines = visible.splitlines()
    assert all_items.splitlines() == [*visible_lines[:-1], f"    #{closed} story [landed] Finished", visible_lines[-1]]


@pytest.mark.parametrize("state", ["landed", "dropped"])
def test_tree_keeps_closed_root_and_open_descendants(ledger, state):
    root = ledger.add("Root", "--kind", "goal", "--state", state)
    hidden = ledger.add("Hidden", "--kind", "epic", "--parent", root, "--state", "dropped")
    story = ledger.add("Still open", "--kind", "story", "--parent", hidden)

    assert ledger.call("tree", root).splitlines() == [
        f"#{root} goal [{state}] Root (closed; --all shows closed items)",
        f"  #{story} story [queued] Still open",
    ]
    assert ledger.call("tree", root, "--all").splitlines() == [
        f"#{root} goal [{state}] Root",
        f"  #{hidden} epic [dropped] Hidden",
        f"    #{story} story [queued] Still open",
    ]


def test_ac_753_2_append_preserves_legacy_pair_without_backfilling_kind(ledger, hierarchy):
    _, _, legacy, closed, _ = hierarchy
    items = ledger.read()
    legacy_item = next(item for item in items if item["id"] == int(legacy))

    assert items[-1]["depends_on"] == [int(closed), int(legacy)]
    assert "kind" not in legacy_item
    assert legacy_item["pair"] == 9001


@pytest.mark.parametrize("flag", ["--parent", "--after"])
def test_add_once_refuses_links_on_existing_match(ledger, flag):
    target = ledger.add("Link target")
    item = ledger.add("Existing")
    before = ledger.read()

    result = ledger.run("add", "--repo", "demo", "--title", "Existing", "--once", flag, target)

    assert result.returncode == 2
    assert result.stderr.strip() == (
        f"conductor-ledger: --once matched existing item #{item} and links were not applied; "
        f"use set {item} --parent/--after instead"
    )
    assert ledger.read() == before


@pytest.mark.parametrize("flag", ["--parent", "--after"])
@pytest.mark.parametrize("command", ["add", "set"])
def test_ac_753_2_missing_links_rejected_on_add_and_set(ledger, flag, command):
    item = ledger.add("Existing")
    before = ledger.read()
    args = ("add", "--repo", "demo", "--title", "Bad") if command == "add" else ("set", item)

    result = ledger.run(*args, flag, "9001")

    assert result.returncode == 2
    assert "no item with id 9001" in result.stderr
    assert ledger.read() == before


@pytest.mark.parametrize("first, second", [
    ("--parent", "--parent"), ("--after", "--after"),
    ("--parent", "--after"), ("--pair", "--after"),
])
def test_ac_753_2_cycle_rejected_without_saving(ledger, first, second):
    parent = ledger.add("First")
    child = ledger.add("Second", first, parent)
    before = ledger.read()

    result = ledger.run("set", parent, second, child)

    assert result.returncode == 2
    assert "cycle" in result.stderr
    assert ledger.read() == before


@pytest.fixture
def epic_with_story(ledger):
    epic = ledger.add("Epic", "--kind", "epic")
    story = ledger.add("Required", "--parent", epic)
    ledger.call("set", story, "--kind", "story")
    ledger.add("Optional task", "--parent", epic)
    return epic, story


EVIDENCE = ("--receipt", "receipt:phone", "--env", "public phone", "--rev", "deploy-abc")


def test_set_without_changes_lists_all_settable_flags(ledger):
    item = ledger.add("Existing")
    before = ledger.read()

    result = ledger.run("set", item)

    assert result.returncode == 2
    assert result.stderr.strip() == (
        "conductor-ledger: nothing to set: give --state, --note, --owner, --branch, --pair, --priority, --goal, "
        "--kind, --parent, --after, --design-ref, --acceptance-ref, --receipt-ref, --checkpoint, "
        "--expected-preview or --resume-authorization"
    )
    assert ledger.read() == before


@pytest.mark.parametrize("kind, error", [
    ("task", "item #{item} is not an epic"),
    ("epic", "epic #{item} has no stories: nothing to verify"),
])
def test_verify_refuses_receipt_for_ineligible_item(ledger, kind, error):
    item = ledger.add("Item", "--kind", kind)
    before = ledger.read()

    result = ledger.run("verify", item, *EVIDENCE)

    assert result.returncode == 2
    assert result.stderr.strip() == "conductor-ledger: " + error.format(item=item)
    assert ledger.read() == before


def test_verify_refuses_epic_with_only_dropped_stories(ledger, epic_with_story):
    epic, story = epic_with_story
    ledger.call("set", story, "--state", "dropped")
    before = ledger.read()

    result = ledger.run("verify", epic, *EVIDENCE)

    assert result.returncode == 2
    assert result.stderr.strip() == f"conductor-ledger: epic #{epic} has no stories: nothing to verify"
    assert ledger.read() == before


def test_verify_lands_epic_with_landed_and_dropped_stories(ledger, epic_with_story):
    epic, story = epic_with_story
    ledger.call("set", story, "--state", "landed")
    ledger.add("Cancelled", "--kind", "story", "--parent", epic, "--state", "dropped")

    ledger.call("verify", epic, *EVIDENCE)

    assert ledger.read()[0]["state"] == "landed"


def test_ac_753_2_verify_refuses_open_stories(ledger, epic_with_story):
    epic, story = epic_with_story
    before = ledger.read()

    refused = ledger.run("verify", epic, *EVIDENCE)
    assert refused.returncode == 2
    assert f"#{story}" in refused.stderr
    assert ledger.read() == before


@pytest.mark.parametrize("flags, status, state", [((), "pass", "landed"), (("--fail",), "fail", "queued")])
def test_ac_753_2_verify_records_result_evidence_and_state(ledger, epic_with_story, flags, status, state):
    epic, story = epic_with_story
    ledger.call("set", story, "--state", "landed")

    ledger.call("verify", epic, *EVIDENCE, *flags)
    verified = ledger.read()[0]

    assert verified["state"] == state
    assert verified["verification"] == {"status": status, "env": "public phone", "rev": "deploy-abc"}
    assert verified["receipt_ref"] == "receipt:phone"


def test_verify_fail_reopens_epic_and_replaces_passing_works_evidence(ledger, epic_with_story):
    epic, story = epic_with_story
    ledger.call("set", story, "--state", "landed")
    ledger.call("verify", epic, *EVIDENCE)
    assert ledger.read()[0]["state"] == "landed"

    ledger.call("verify", epic, "--receipt", "receipt:regression", "--fail")

    failed = ledger.read()[0]
    assert failed["state"] == "queued"
    assert failed["verification"] == {"status": "fail"}
    assert failed["receipt_ref"] == "receipt:regression"


def test_ac_753_2_tree_shows_verification_checks_with_all(ledger, epic_with_story):
    epic, story = epic_with_story
    ledger.call("set", story, "--state", "landed")
    ledger.call("verify", epic, *EVIDENCE)

    all_items = ledger.call("tree", epic, "--all")

    assert all_items.splitlines()[0] == (
        f"#{epic} epic [landed] Epic | receipt receipt:phone | Works pass public phone deploy-abc"
    )


@pytest.fixture
def gated(ledger):
    gate = ledger.add("Play it", "--kind", "epic", "--gate", "play")
    story = ledger.add("Build on it", "--kind", "story", "--after", gate)
    return gate, story


def test_ac_gate_1_add_and_set_store_gate_and_none_clears_it(ledger):
    item = ledger.add("Plain")
    assert "gate" not in ledger.read()[0]

    ledger.call("set", item, "--gate", "play")
    assert ledger.read()[0]["gate"] == "play"

    ledger.call("set", item, "--gate", "none")
    assert "gate" not in ledger.read()[0]


def test_ac_gate_1_add_stores_gate(ledger):
    ledger.add("Gated", "--gate", "play")

    assert ledger.read()[0]["gate"] == "play"


def test_ac_gate_1_other_gate_values_are_rejected(ledger):
    item = ledger.add("Plain")

    result = ledger.run("set", item, "--gate", "review")

    assert result.returncode == 2
    assert "invalid choice: 'review'" in result.stderr


def test_ac_gate_2_running_is_refused_while_direct_prerequisite_gate_is_open(ledger, gated):
    gate, story = gated
    before = ledger.read()

    result = ledger.run("set", story, "--state", "running")

    assert result.returncode == 2
    assert result.stderr.strip() == f"conductor-ledger: #{story} is blocked by play gate #{gate} Play it"
    assert ledger.read() == before


def test_ac_gate_2_parent_prerequisite_gate_blocks_children(ledger, gated):
    gate, _ = gated
    parent = ledger.add("Next epic", "--kind", "epic", "--after", gate)
    child = ledger.add("Child", "--kind", "story", "--parent", parent)

    result = ledger.run("set", child, "--state", "running")

    assert result.returncode == 2
    assert f"blocked by play gate #{gate}" in result.stderr


@pytest.mark.parametrize("state", ["blocked", "queued", "dropped"])
def test_ac_gate_2_other_states_are_not_gated(ledger, gated, state):
    _, story = gated

    ledger.call("set", story, "--state", state)

    assert ledger.read()[1]["state"] == state


def test_ac_gate_2_landed_gate_lets_dependents_run(ledger, gated):
    gate, story = gated
    ledger.call("set", gate, "--state", "landed")

    ledger.call("set", story, "--state", "running")

    assert ledger.read()[1]["state"] == "running"


def test_ac_gate_2_after_and_running_in_one_set_is_refused(ledger):
    gate = ledger.add("Play it", "--gate", "play")
    other = ledger.add("Other")
    before = ledger.read()

    result = ledger.run("set", other, "--after", gate, "--state", "running")

    assert result.returncode == 2
    assert f"#{other} is blocked by play gate #{gate} Play it" in result.stderr
    assert ledger.read() == before


def test_ac_gate_2_add_running_after_open_gate_is_refused(ledger):
    gate = ledger.add("Play it", "--gate", "play")
    before = ledger.read()

    result = ledger.run("add", "--repo", "demo", "--title", "Early", "--after", gate, "--state", "running")

    assert result.returncode == 2
    assert f"blocked by play gate #{gate} Play it" in result.stderr
    assert ledger.read() == before


def test_ac_gate_2_dropped_gate_message_names_the_way_out(ledger, gated):
    gate, story = gated
    ledger.call("set", gate, "--state", "dropped")

    result = ledger.run("set", story, "--state", "running")

    assert result.returncode == 2
    assert result.stderr.strip().endswith(f"(dropped; clear it with set {gate} --gate none)")
    ledger.call("set", gate, "--gate", "none")
    ledger.call("set", story, "--state", "running")
    assert ledger.read()[1]["state"] == "running"


def test_ac_gate_2_gate_outside_prerequisites_does_not_block(ledger, gated):
    unrelated = ledger.add("Unrelated")

    ledger.call("set", unrelated, "--state", "running")

    assert ledger.read()[2]["state"] == "running"


def test_ac_gate_2_ungated_prerequisite_does_not_block(ledger):
    first = ledger.add("First")
    second = ledger.add("Second", "--after", first)

    ledger.call("set", second, "--state", "running")

    assert ledger.read()[1]["state"] == "running"


def test_ac_gate_3_tree_shows_gate_open_then_passed(ledger, gated):
    gate, _ = gated
    assert ledger.call("tree", gate).splitlines()[0] == f"#{gate} epic [queued] Play it | gate: play (open)"

    ledger.call("set", gate, "--state", "landed")

    assert ledger.call("tree", gate, "--all").splitlines()[0] == (
        f"#{gate} epic [landed] Play it | gate: play (passed)"
    )
