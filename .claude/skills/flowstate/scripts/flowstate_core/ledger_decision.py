"""Decision fields a conductor gives `flowstate.py ask`.

Options carry what the user will see (effect), what it costs, and one recommendation with its reason,
so whatever shows the ask can show the consequence of each choice. Captures can carry a label
(now, a, b) so a before/after renders side by side.
"""
import json
import os
from pathlib import Path

from .conductor_registry import Fail

PRIORITIES = (1, 2, 3)          # 1 is answered first; an item without one sorts as 2
OPTION_FIELDS = ("key", "text", "effect", "cost", "recommended", "why")
LABEL_CAP = 12                  # a capture label is a word like "now", "a" or "after", shown under the image


def add_rank_args(parser):
    """--priority and --goal, for add and set."""
    parser.add_argument("--priority", type=int, choices=PRIORITIES, help="1 is answered first")
    parser.add_argument("--goal", help="the goal this item serves; brief --by-epic groups by it")


def given(args, *names):
    """The named arguments that were passed, as item fields."""
    return {k: getattr(args, k) for k in names if getattr(args, k) is not None}


def add_decision_args(parser):
    """--capture-as and --options, for ask."""
    parser.add_argument("--capture-as", nargs=2, action="append", metavar=("LABEL", "PATH"),
                        help="a capture with a label (now, a, b); labelled ones show side by side; repeatable")
    parser.add_argument("--options", help="JSON list (or a .json file) of {key, text, effect, cost, recommended, why}")


def read_options(raw):
    """--options as JSON text or a path to a JSON file: a list of option objects, checked."""
    if raw is None:
        return []
    path = os.path.expanduser(raw)
    text = Path(path).read_text(encoding="utf-8") if os.path.isfile(path) else raw
    try:
        options = json.loads(text)
    except ValueError:
        raise Fail("--options is not JSON or a JSON file", 2)
    if not isinstance(options, list):
        raise Fail("--options must be a JSON list of {key, text, effect, cost, recommended, why}", 2)
    out = [check_option(o) for o in options]
    keys = [o["key"] for o in out]
    for key in keys:
        if keys.count(key) > 1:
            raise Fail(f"option key {key} appears twice", 2)
    if sum(o["recommended"] for o in out) > 1:
        raise Fail("only one option can be recommended", 2)

    return out


TEXT_FIELDS = ("key", "text", "effect", "cost", "why")


def check_option(option):
    """One option with every field present; refuses a missing key or text, an unknown field and a wrong type."""
    raw = option.get("key") if isinstance(option, dict) else None
    key = "?" if raw in (None, "") else str(raw)
    text = option.get("text") if isinstance(option, dict) else None
    if key == "?" or not (isinstance(text, str) and text.strip()):
        raise Fail(f"option {key} needs key and text", 2)
    unknown = sorted(set(option) - set(OPTION_FIELDS))
    if unknown:
        raise Fail(f"option {key} has unknown field {', '.join(unknown)}", 2)
    for field in TEXT_FIELDS:
        if not isinstance(option.get(field, ""), str):
            raise Fail(f"option {key}: {field} must be text", 2)
    if not isinstance(option.get("recommended", False), bool):
        raise Fail(f"option {key}: recommended must be true or false", 2)
    out = {field: option.get(field, "") for field in TEXT_FIELDS}
    out["recommended"] = option.get("recommended", False)
    if out["recommended"] and not out["why"].strip():
        raise Fail(f"option {key} is recommended but has no why", 2)

    return {field: out[field] for field in OPTION_FIELDS}


def full_path(path):
    return os.path.abspath(os.path.expanduser(path))


def read_captures(plain, labelled):
    """(captures, capture_labels): every path in order, plain ones first, and the label of each labelled one."""
    labelled = labelled or []
    for label, _ in labelled:
        if not 1 <= len(label) <= LABEL_CAP:
            raise Fail(f"capture label must be 1 to {LABEL_CAP} characters: {label}", 2)
    paths = [full_path(p) for p in plain or []] + [full_path(p) for _, p in labelled]

    return paths, {full_path(p): label for label, p in labelled}
