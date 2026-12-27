"""Decision fields a conductor gives `conductor-ledger.py ask` (ledger #555, Owner 2026-11-21).

Options carry what Owner will see (effect), what it costs, and one recommendation with its reason,
so the look page can show the consequence of each choice. Captures can carry a label (now, a, b)
so a before/after renders side by side.
"""
from ipaddress import IPv6Address
import json
import os
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from .conductor_registry import Fail
from .constants import ASK_TITLE_LIMIT

PRIORITIES = (1, 2, 3)          # 1 is answered first; an item without one sorts as 2 on the look page
OPTION_FIELDS = ("key", "text", "effect", "cost", "recommended", "why")
PLAY_FIELDS = ("test", "play", "brief")
BRIEF_FIELDS = {"environment", "build", "baseline", "changes", "excluded", "issues", "device", "tested"}
HTTPS_PORT = 443  # Browsers omit the default port when serializing HTTPS links.
MAX_CHECKS = 3  # One to three things to try per build.
BRIEF_LINE_LIMIT = 160  # Keep each point short enough to scan on a phone.
STATUS_FIELDS = ("question", "why", "cost")
LABEL_CAP = 12                  # a capture label is a word like "now", "a" or "after", shown under the image


def add_rank_args(parser):
    """--priority and --goal, for add and set."""
    parser.add_argument("--priority", type=int, choices=PRIORITIES, help="1 is answered first; the look page sorts by it")
    parser.add_argument("--goal", help="the goal this item serves (G6 perf); the look page groups by it")


def given(args, *names):
    """The named arguments that were passed, as item fields."""
    return {k: getattr(args, k) for k in names if getattr(args, k) is not None}


def add_decision_args(parser):
    """Decision options, captures and optional Status copy for ask."""
    parser.add_argument("--capture-as", nargs=2, action="append", metavar=("LABEL", "PATH"),
                        help="a capture with a label (now, a, b); labelled ones show side by side; repeatable")
    parser.add_argument("--options", help="JSON list (or a .json file) of {key, text, effect, cost, recommended, why, test, play, brief} (play requires a playtest brief)")
    parser.add_argument("--status-summary", help="question label safe to show on Status")
    parser.add_argument("--status-why", help="optional reason safe to show on Status")
    parser.add_argument("--status-cost", help="optional cost safe to show on Status")


def normalize_status_summary(value):
    """Keep only explicitly authored, nonblank Status fields."""
    if not isinstance(value, dict):
        return {}
    fields = {key: value[key].strip() for key in STATUS_FIELDS
              if isinstance(value.get(key), str) and value[key].strip()}
    return fields if fields.get("question") else {}


def read_status_summary(args):
    summary = normalize_status_summary(dict(question=args.status_summary, why=args.status_why, cost=args.status_cost))
    if not summary and (args.status_why is not None or args.status_cost is not None):
        raise Fail("--status-summary is required with --status-why or --status-cost", 2)
    return summary


def read_options(raw):
    """--options as JSON text or a path to a JSON file: a list of option objects, checked."""
    if raw is None:
        return []
    path = os.path.expanduser(raw)
    text = Path(path).read_text(encoding="utf-8-sig") if os.path.isfile(path) else raw.lstrip("\ufeff")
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
    unknown = sorted(set(option) - set(OPTION_FIELDS + PLAY_FIELDS))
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
    if "test" in option and not isinstance(option["test"], bool):
        raise Fail(f"option {key}: test must be true or false", 2)

    return {field: out[field] for field in OPTION_FIELDS} | {field: option[field] for field in PLAY_FIELDS if field in option}


def absolute_https(url):
    if not isinstance(url, str) or not url.startswith("https://"):
        return False
    if any(char.isspace() or not char.isprintable() or char == "\\" for char in url):
        return False
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return bool(parts.hostname and port != 0)


def check_brief(brief, label):
    """Validate only player-facing fields. Never copy arbitrary metadata into Looks."""
    def line(value):
        return isinstance(value, str) and value.strip() and value.isprintable() and len(value) <= BRIEF_LINE_LIMIT

    if not isinstance(brief, dict) or set(brief) != BRIEF_FIELDS | {"checks"}:
        raise Fail(f"{label} needs a brief with {', '.join(sorted(BRIEF_FIELDS))} and checks", 2)
    for field in sorted(BRIEF_FIELDS):
        if not line(brief[field]):
            raise Fail(f"{label} brief.{field} needs one short line (max {BRIEF_LINE_LIMIT})", 2)
    checks = brief["checks"]
    if not isinstance(checks, list) or not 1 <= len(checks) <= MAX_CHECKS:
        raise Fail(f"{label} brief needs 1 to {MAX_CHECKS} checks", 2)
    for check in checks:
        if (not isinstance(check, dict) or set(check) != {"action", "expect"}
                or not all(map(line, check.values()))):
            raise Fail(f"{label} brief checks need short action and expect lines", 2)


def _play_key(url):
    """Match browser HTTPS links, preserving path case, repeated slashes, query and fragment."""
    parts = urlsplit(url)
    host = unquote(parts.hostname, errors="strict")
    host = str(IPv6Address(host)) if ":" in host else host.encode("idna").decode("ascii").lower()
    path = []
    segments = parts.path.split("/")
    for index, segment in enumerate(segments):
        dot = segment.lower().replace("%2e", ".")
        if dot not in (".", ".."):
            path.append(segment)
            continue
        if dot == ".." and len(path) > 1:
            path.pop()
        if index == len(segments) - 1:
            path.append("")
    # Preserve existing percent escapes and empty delimiters as URL.href does.
    safe = "!$%&()*+,-./:;=@[]_|~"
    return (parts.username, parts.password, host, parts.port or HTTPS_PORT,
            quote("/".join(path) or "/", safe + "'"),
            quote(parts.query, safe + "?^`{}"), "?" in url.partition("#")[0],
            quote(parts.fragment, safe + "?'#^{}"), "#" in url)


def check_ask(title, options, capture_labels):
    if len(title) > ASK_TITLE_LIMIT:
        raise Fail(f"ask title must be {ASK_TITLE_LIMIT} characters or fewer", 2)
    identities = {}
    capture_keys = {label.casefold() for label in capture_labels}
    for option in options:
        key = option["key"]
        if not (option.get("test") or key.casefold() in capture_keys or "play" in option or "brief" in option):
            continue
        if not absolute_https(option.get("play")):
            label = " ".join(key.splitlines())
            raise Fail(f"option {label} needs an absolute https:// URL in play", 2)
        label = " ".join(key.splitlines())
        check_brief(option.get("brief"), f"option {label}")
        brief = option["brief"]
        identity = (brief["environment"], brief["build"])
        try:
            url = _play_key(option["play"])
        except ValueError:
            raise Fail(f"option {label} needs a valid play hostname", 2)
        if identities.setdefault(url, identity) != identity:
            raise Fail(f"option {label} has a conflicting environment or build for the same play URL", 2)


def record_ask(item, stamp, asked, **optional):
    """Put a new open ask on the item. An optional field that is empty drops the one a previous ask left."""
    for name, value in optional.items():
        if value:
            item[name] = value
        else:
            item.pop(name, None)
    item.update(asked, state="needs-david", answer="", answered_via="", answered_at="",
                asked_at=stamp, updated=stamp)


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
