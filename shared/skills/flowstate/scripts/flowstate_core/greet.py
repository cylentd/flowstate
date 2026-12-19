"""Compose a read-only Coordinator greeting from existing ledger views."""
import json
from datetime import datetime, timezone

from po_observe import UNAVAILABLE, alarm_line, greeting_observation, load_keys

from .aged_questions import current_aged_questions, question_line
from .constants import QUESTION_LINE_WIDTH
from .ledger_brief import OPEN_STATES, landed_items, item_line, one_line, open_questions, repo_lines, waiting_lines
from .resume import print_status
from .store import repo_root, store_dir
from .stuck_queue import flag_lines

GOALS_LIMIT = 6  # Keep room for the three active goal headings and some slices.
BRIEF_LIMIT = 10  # Leave room for questions and flags in the 34-line greeting.
QUESTIONS_LIMIT = 6  # Keep the first pending asks visible without crowding out flags.
QUALITY_LIMIT = 8  # Leave room for absence notices and a handful of actionable flags.
ALARM_LIMIT = 3  # Keep immediate actions visible within the existing greeting line budget.


def active_goals(root):
    try:
        lines = (root / "GOALS.md").read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return [UNAVAILABLE]
    active = []
    inside = False
    for line in map(str.strip, lines):
        if line.startswith("## "):
            if inside:
                break
            inside = line == "## Active"
        elif inside and line:
            active.append(line)
    return active


def compact(line, suffix=""):
    text = one_line(line)
    width = QUESTION_LINE_WIDTH - len(suffix)
    if len(text) > width:
        text = text[:width - 1] + "…"
    return text + suffix


def section(title, lines, limit):
    if len(lines) > limit:
        shown = limit - 1
        lines = [*lines[:shown], f"... {len(lines) - shown} more"]
    return [title, *(compact(line) for line in lines or ["none"])]


def load_personas(root):
    """Return {scope_key: persona_dict} from flowstate.json when present."""
    try:
        raw = json.loads((root / "flowstate.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    scopes = raw.get("scopes") if isinstance(raw, dict) else None
    if not isinstance(scopes, dict):
        return {}
    return {k: v["persona"] for k, v in scopes.items() if isinstance(v, dict) and isinstance(v.get("persona"), dict)}


def key_brief(key, items, persona=None):
    lines = []
    for state in OPEN_STATES:
        group = [item for item in items if item["state"] == state]
        lines.extend(repo_lines(group, key))
        lines.extend(waiting_lines(group, key))
    lines.extend(item_line(item) for item in landed_items(items, key))
    name = (persona or {}).get("name")
    label = f"{key} ({name})" if isinstance(name, str) and name.strip() else key
    return [f"{label}: {line}" for line in lines or ["nothing open"]]


def brief_lines(keys, items, personas=None):
    personas = personas or {}
    groups = [key_brief(key, items, personas.get(key)) for key in keys]
    shown = [0] * len(groups)
    budget = BRIEF_LIMIT - (len(groups) > BRIEF_LIMIT)
    for offset in range(budget):
        for index, lines in enumerate(groups):
            if budget and offset < len(lines):
                shown[index] += 1
                budget -= 1
    brief = []
    for lines, count in zip(groups, shown):
        if count:
            hidden = len(lines) - count
            suffix = f" (+{hidden} more)" if hidden else ""
            brief.extend(compact(line) for line in lines[:count - 1])
            brief.append(compact(lines[count - 1], suffix))
    omitted = sum(len(lines) for lines, count in zip(groups, shown) if not count)
    if omitted:
        brief.append(f"... {omitted} more")
    return ["Per-key brief", *brief]


def greeting_questions(items):
    aged = current_aged_questions(items, fallback_on_bad_config=True)
    seen = {item["id"] for item, _ in aged}
    return ([question_line(item, age, suffix=True) for item, age in aged]
            + [question_line(item) for item in open_questions(items) if item["id"] not in seen])


def greeting_sections(root, keys, data):
    items = data["items"]
    if keys is None:
        alarms, flags = [], [f"{root.name}: flags {UNAVAILABLE}"]
    else:
        alarms, flags = greeting_observation(root, keys, data)
    alarm_lines = [alarm_line(row) for row in alarms] + flag_lines(data, datetime.now(timezone.utc))
    alarm_section = section("Lead alarms", alarm_lines, ALARM_LIMIT) if alarm_lines else []
    return [alarm_section, section("Active goals", active_goals(root), GOALS_LIMIT),
            brief_lines(keys or [root.name], items, load_personas(root)),
            section("Open questions", greeting_questions(items), QUESTIONS_LIMIT),
            section("Quality flags", flags, QUALITY_LIMIT - len(alarm_section))]


def register(sub, load):
    parser = sub.add_parser("greet", help="summarize Lead alarms, active goals, status, asks, and quality flags")
    parser.add_argument("--json", action="store_true", help="show read-only checkpoint status as JSON")

    def run(args):
        if args.json:
            return print_status(store_dir())
        root = repo_root()
        sections = greeting_sections(root, load_keys(root), load())
        print("\n".join(line for group in sections for line in group))

    parser.set_defaults(func=run)
