"""Structured holds: who stopped which work, on what evidence, and until when.

`self_pull`, `stuck_queue`, `idle_check` and the start check all read holds through this module. A hold
only stops work. Lifting one starts nothing and waives no review, CI, play or approval gate.

An operational hold always expires, and an Orchestrator or the EA can lift it early. An
owner-constraint hold has no expiry and needs the user's words to lift.
"""
import json
import re
from datetime import datetime, timedelta, timezone

from .aliases import canon
from .authority import LOCAL, audit, bind_message, identify, owner_words, require_manager
from .conductor_registry import LEGACY_HOLD_FLAGS, Fail
from .constants import EXIT_INVALID_ITEM, OPERATIONAL_HOLD_HOURS
from .scope_keys import scope_key

OPERATIONAL, OWNER_CONSTRAINT = TIERS = ("operational", "owner-constraint")
CLOSED = ("landed", "dropped")
HOLD_PROSE = re.compile(r"\bon hold\b|\bhold (?:until|for|off)\b|\bheld (?:until|for|by)\b|\bpaused\b"
                        r"|\bdo not (?:start|land|merge|ship)\b|^\s*hold\b", re.IGNORECASE)
OPERATIONAL_PROSE = re.compile(r"\b(?:quota|rate[- ]limit|capacity|machine load)\b", re.IGNORECASE)
# A note is operational only when it is made of these words, times and numbers. Any other word may name
# a person or a condition the user set.
CAPACITY_WORDS = frozenset("""a after again am at busy capacity claude codex daily exhausted for free full h held hit hold
    hour hours in is limit limits load low machine min minutes monthly no on paused pm quota rate reached reset resets slot
    slots the until utc wall weekly window worker workers""".split())


def parse_utc(text):
    try:
        stamp = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def utc_text(moment):
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


def is_active(hold, now):
    """Not lifted and not past its expiry. An unreadable tier or expiry keeps holding."""
    if hold.get("lifted"):
        return False
    until = parse_utc(hold.get("until")) if hold.get("tier") == OPERATIONAL else None
    return until is None or now < until


def active(data, now=None):
    now = now or datetime.now(timezone.utc)
    return [hold for hold in (data.get("holds") or {}).values() if is_active(hold, now)]


def scope_hold(data, scope, now=None, *, tier=None):
    """The first active hold on the whole scope, or None."""
    key = scope_key(data, scope)
    return next((h for h in active(data, now) if h.get("item") is None and (tier is None or h["tier"] == tier)
                 and scope_key(data, h["scope"]) == key), None)


def item_hold(data, item, now=None):
    """The first active hold on the item or on its scope, or None."""
    own = next((h for h in active(data, now) if h.get("item") is not None and h["item"] == item.get("id")), None)
    return own or (scope_hold(data, item["repo"], now) if item.get("repo") else None)


def check_start(data, item, state):
    """Refuse to start held work. Work already running keeps its state, so its notes still save."""
    if state != "running" or item.get("state") == "running":
        return
    if hold := item_hold(data, item):
        raise Fail(f"#{item['id']} is on {hold['tier']} hold {hold['id']}: {hold['reason']}", EXIT_INVALID_ITEM)


def expiry(tier, until, now):
    """The stored expiry: always set for operational, refused for an owner constraint."""
    if tier == OWNER_CONSTRAINT:
        if until:
            raise Fail("an owner-constraint hold has no --until; it ends when the user releases it", EXIT_INVALID_ITEM)
        return None
    end = parse_utc(until) if until else now + timedelta(hours=OPERATIONAL_HOLD_HOURS)
    if end is None or end <= now:
        raise Fail(f"--until must be a future ISO time, got {until!r}", EXIT_INVALID_ITEM)
    return utc_text(end)


def place(data, caller, now, *, until=None, **fields):
    """Record one hold. fields: tier, scope, item, reason, evidence, and source for a migrated one."""
    if not fields["reason"].strip() or not fields["evidence"].strip():
        raise Fail("a hold needs a reason and evidence", EXIT_INVALID_ITEM)
    number = max((int(key[1:]) for key in data.get("holds") or {}), default=0) + 1
    hold = {"id": f"h{number}", "issuer": caller.token or LOCAL, **fields, "created_at": utc_text(now),
            "until": expiry(fields["tier"], until, now)}
    data.setdefault("holds", {})[hold["id"]] = hold
    audit(data, caller, f"placed {fields['tier']} hold", fields["item"], fields["reason"], hold["created_at"])
    return hold


def lift(data, hold_id, caller, args, stamp):
    """End a hold. Returns False when it was already lifted."""
    hold = (data.get("holds") or {}).get(hold_id)
    if hold is None:
        raise Fail(f"no hold {hold_id}", EXIT_INVALID_ITEM)
    require_manager(data, caller, canon(data, hold["scope"]), f"lift hold {hold_id}")
    if hold.get("lifted"):
        return False
    words = {} if hold["tier"] == OPERATIONAL else owner_words(
        caller, args.owner_quote, args.message, f"lift owner constraint {hold_id}")
    bind_message(data, words.get("message"), f"lifting hold {hold_id}", True)
    hold["lifted"] = {"at": stamp, "by": caller.token or LOCAL, "reason": args.reason, **words}
    audit(data, caller, f"lifted hold {hold_id}", hold["item"], args.reason, stamp)
    return True


def prose_tier(text):
    """Only text that speaks of capacity and nothing else is operational. Anything unclear stays the user's."""
    known = CAPACITY_WORDS.issuperset(re.findall(r"[^\W\d_]+", text.lower()))
    return OPERATIONAL if known and OPERATIONAL_PROSE.search(text) else OWNER_CONSTRAINT


def legacy_text(record, source, note):
    """Every flag on a record and its note, so one unclear part makes the whole hold the user's."""
    flags = [record[name] for name in LEGACY_HOLD_FLAGS if record.get(name)]
    parts = [flag if isinstance(flag, str) else f"{source} was marked held" for flag in flags]
    return " ".join(" ".join([*parts, note]).split())


def legacy_holds(data):
    """(record, new hold fields) for each hold kept as a flag or as prose in an open item's note. Prose is
    migrated once; a flag set again later is a new hold."""
    known = {hold.get("source") for hold in (data.get("holds") or {}).values()}
    records = [(f"scope:{key}", key, None, entry) for key, entry in sorted(data["conductors"].items())]
    records += [(f"item:{i['id']}", i["repo"], i["id"], i) for i in data["items"] if i.get("state") not in CLOSED]
    found = []
    for source, scope, item_id, record in records:
        flagged = any(record.get(name) for name in LEGACY_HOLD_FLAGS)
        note = str(record.get("note") or "") if item_id is not None else ""
        if not flagged and (source in known or not HOLD_PROSE.search(note)):
            continue
        text = legacy_text(record, source, note)
        found.append((record, dict(source=source, scope=scope, item=item_id, tier=prose_tier(text), reason=text,
                                   evidence=f"migrated from {source}")))
    return found


def migrate(data, caller, now):
    """Turn each legacy hold into a structured one and clear its flag, so one record decides."""
    placed = []
    for record, fields in legacy_holds(data):
        require_manager(data, caller, canon(data, fields["scope"]), "migrate holds")
        placed.append(place(data, caller, now, **fields))
        for flag in LEGACY_HOLD_FLAGS:
            record.pop(flag, None)
    return placed


def listed_holds(data, args):
    rows = list((data.get("holds") or {}).values()) if args.all else active(data)
    if not args.repo:
        return rows
    key = scope_key(data, args.repo)
    return [row for row in rows if scope_key(data, row["scope"]) == key]


def register(sub, locked, load, save, now, find_item):
    def run_hold(args):
        with locked():
            data = load()
            item = find_item(data, args.item) if args.item is not None else None
            scope = canon(data, item["repo"] if item else args.repo)
            if item is None and scope not in data["conductors"]:
                raise Fail(f"{scope} has no Lead registration", EXIT_INVALID_ITEM)
            caller = identify(data)
            require_manager(data, caller, scope, f"hold {scope}")
            hold = place(data, caller, datetime.now(timezone.utc), until=args.until, tier=args.tier, scope=scope,
                         item=args.item, reason=args.reason, evidence=args.evidence)
            save(data)
        print(json.dumps(hold))

    def run_lift(args):
        with locked():
            data = load()
            if lift(data, args.id, identify(data), args, now()):
                save(data)
        print(f"{args.id} lifted")

    def run_migrate(args):
        if not args.apply:
            print(json.dumps([fields for _, fields in legacy_holds(load())], indent=2))
            return
        with locked():
            data = load()
            placed = migrate(data, identify(data), datetime.now(timezone.utc))
            if placed:
                save(data)
        print(json.dumps(placed, indent=2))

    hold = sub.add_parser("hold", help="stop an item or a whole scope, with evidence")
    target = hold.add_mutually_exclusive_group(required=True)
    target.add_argument("--item", type=int)
    target.add_argument("--repo", help="hold every item under this key")
    hold.add_argument("--tier", required=True, choices=TIERS)
    hold.add_argument("--reason", required=True)
    hold.add_argument("--evidence", required=True, help="the measurement or the user's words behind the hold")
    hold.add_argument("--until", help=f"ISO expiry of an operational hold (default {OPERATIONAL_HOLD_HOURS} h)")
    hold.set_defaults(func=run_hold)

    lifted = sub.add_parser("hold-lift", help="end a hold; an owner constraint needs the user's words")
    lifted.add_argument("id")
    lifted.add_argument("--reason", required=True)
    lifted.add_argument("--owner-quote", help="the user's exact words")
    lifted.add_argument("--message", help="host id of the message that holds those words")
    lifted.set_defaults(func=run_lift)

    listed = sub.add_parser("holds", help="list active holds as JSON")
    listed.add_argument("--repo")
    listed.add_argument("--all", action="store_true", help="include lifted and expired holds")
    listed.set_defaults(func=lambda args: print(json.dumps(listed_holds(load(), args), indent=2)))

    moved = sub.add_parser("holds-migrate", help="preview, or with --apply record, holds kept as flags or notes")
    moved.add_argument("--apply", action="store_true")
    moved.set_defaults(func=run_migrate)
