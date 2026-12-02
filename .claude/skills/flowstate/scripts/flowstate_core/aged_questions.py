"""Select and format unanswered ledger asks by age."""
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .conductor_registry import Fail
from .constants import DEFAULT_ASK_AGE_HOURS, HOURS_PER_DAY, QUESTION_LINE_WIDTH
from .ledger_brief import one_line, open_questions
from .store import read_user_config

AGE_ERROR = "must be a finite non-negative number of hours"
ONE_HOUR = timedelta(hours=1)


def age_threshold(override=None, *, fallback_on_bad_config=False):
    if override is not None:
        value, name = override, "--hours"
    else:
        config = read_user_config(Path.home())
        value, name = config.get("ask_age_hours", DEFAULT_ASK_AGE_HOURS), "ask_age_hours"
    if type(value) not in (int, float) or value < 0 or not math.isfinite(value):
        message = f"{name} {AGE_ERROR}"
        if override is not None or not fallback_on_bad_config:
            raise Fail(message, 2)
        print(f"warning: {message}; using default ({DEFAULT_ASK_AGE_HOURS} hours)", file=sys.stderr)
        return DEFAULT_ASK_AGE_HOURS
    return value


def age_hours(item, now):
    stamp = item.get("asked_at") or item.get("updated")
    try:
        raised = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    if raised.tzinfo is None:
        raised = raised.replace(tzinfo=timezone.utc)
    return (now - raised) / ONE_HOUR


def aged_questions(items, *, now, hours):
    """Return (item, age in hours) pairs older than hours, oldest first, without mutating items."""
    aged = []
    for item in open_questions(items):
        age = age_hours(item, now)
        if age is not None and age > hours:
            aged.append((item, age))
    return sorted(aged, key=lambda row: (-row[1], row[0]["id"]))


def age_label(hours):
    if hours >= HOURS_PER_DAY:
        return f"{int(hours // HOURS_PER_DAY)}d"
    return f"{hours:.1f}h".replace(".0h", "h")


def question_line(item, age=None, *, suffix=False):
    head = one_line(f"{item['id']} {item['repo']}")
    tail = f" ({age_label(age)})" if suffix and age is not None else ""
    if not suffix and age is not None:
        head += f" {age_label(age)}"
    head += " \u00b7 "
    text = one_line(item["question"])
    width = QUESTION_LINE_WIDTH - len(head) - len(tail)
    ellipsis = "..."
    if len(text) > width:
        text = text[:max(0, width - len(ellipsis))] + ellipsis
    return head + text + tail


def current_aged_questions(items, override=None, *, fallback_on_bad_config=False):
    hours = age_threshold(override, fallback_on_bad_config=fallback_on_bad_config)
    return aged_questions(items, now=datetime.now(timezone.utc), hours=hours)


def register(sub, load):
    parser = sub.add_parser("aged-questions", help="show unanswered asks older than the configured threshold")
    parser.add_argument("--hours", type=float, help="override ask_age_hours for this command")

    def run(args):
        for item, age in current_aged_questions(load()["items"], args.hours):
            print(question_line(item, age))

    parser.set_defaults(func=run)
