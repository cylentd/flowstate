"""Play gates: an item whose check is "the user plays it and says yes".

Dependents (items that name the gate in --after, or whose parent does) may not start until the gate lands.
"""
from .conductor_registry import Fail
from .constants import EXIT_INVALID_ITEM
from .holds import check_start as check_hold

PLAY = "play"
NO_GATE = "none"
GATE_CHOICES = (PLAY, NO_GATE)
WORKING_STATES = ("running",)  # states that mean work has started
LANDED = "landed"
DROPPED = "dropped"


def add_gate_arg(parser):
    parser.add_argument("--gate", choices=GATE_CHOICES, help="play: dependents wait until this item lands; none clears")


def gate_label(item):
    if item.get("gate") != PLAY:
        return ""
    return f"gate: {PLAY} ({'passed' if item['state'] == LANDED else 'open'})"


def blocking_gate(data, item):
    """The first unlanded play gate among the item's and its parent's direct prerequisites, or None."""
    by_id = {row["id"]: row for row in data["items"]}
    parent = by_id.get(item.get("parent"), {})
    for dep in (*item.get("depends_on", ()), *parent.get("depends_on", ())):
        gate = by_id.get(dep)
        if gate and gate.get("gate") == PLAY and gate["state"] != LANDED:
            return gate
    return None


def check_start(data, item, edits, state):
    """Refuse a working state against the item as it will be after `edits` (new --after or --parent links)."""
    if state not in WORKING_STATES:
        return
    check_hold(data, {**item, **edits}, state)
    gate = blocking_gate(data, {**item, **edits})
    if gate is not None:
        hint = f" (dropped; clear it with set {gate['id']} --gate none)" if gate["state"] == DROPPED else ""
        raise Fail(f"#{item['id']} is blocked by play gate #{gate['id']} {gate['title']}{hint}", EXIT_INVALID_ITEM)


def apply_gate(item, gate):
    if gate == NO_GATE:
        item.pop("gate", None)
    elif gate:
        item["gate"] = gate
