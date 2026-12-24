"""Taste receipt (#1490): a look ask must carry an Opus vision review of its captures before it parks."""
import hashlib
import json
import os
import time
from datetime import datetime, timezone

from flowstate_core.authority import identify, require_manager
from flowstate_core.conductor_registry import ORCHESTRATOR, Fail
from flowstate_core.constants import (EXIT_INVALID_ITEM, MAX_TASTE_FIXES, MAX_TASTE_ITERATIONS, TASTE_LEDGER,
                                      TASTE_PERMIT_SECONDS, TASTE_REVIEWER)

RECEIPT_NAME = "taste.json"
FIX = f"run the {TASTE_REVIEWER} agent on the captures"
LEDGER_FIX = f"delete or repair the broken line in {TASTE_LEDGER}, then re-run the {TASTE_REVIEWER} agent"
VERDICTS = ("PASS", "ITERATE")
HASH_CHUNK = 1 << 16  # Bytes per read while hashing a capture.


def refuse(message):
    raise Fail(message, EXIT_INVALID_ITEM)


def file_hash(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(HASH_CHUNK), b""):
            digest.update(chunk)

    return digest.hexdigest()


def expand(paths):
    """Every file named by paths; a folder stands for the files inside it."""
    files = []
    for path in paths:
        if os.path.isdir(path):
            for root, _, names in sorted(os.walk(path)):
                files.extend(os.path.join(root, name) for name in sorted(names) if name != RECEIPT_NAME)
        else:
            files.append(path)

    return files


def previous_round(target):
    """The round in an existing receipt, 0 when there is none or it cannot be read."""
    if not os.path.isfile(target):
        return 0
    try:
        with open(target, encoding="utf-8") as handle:
            return int(json.load(handle)["round"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def ledger_entries(strict=False):
    """Every object line of the hook's permit ledger; a missing file is empty. An unreadable line is skipped,
    or refuses the call when strict."""
    try:
        with open(os.path.expanduser(TASTE_LEDGER), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return []
    entries = []
    for line in filter(str.strip, lines):
        try:
            entry = json.loads(line)
        except ValueError:
            entry = None
        if isinstance(entry, dict):
            entries.append(entry)
        elif strict:
            refuse(f"the taste ledger {TASTE_LEDGER} holds an unreadable line; {LEDGER_FIX}")

    return entries


def seal(body, permit):
    """Digest binding a receipt body (no attest key) to the permit that allowed it."""
    return hashlib.sha256((json.dumps(body, sort_keys=True) + permit).encode("utf-8")).hexdigest()


def record(verdict, round_no, fixes, captures, reviewer, done_rounds=0, *, item_id=None):
    """Write taste.json beside the captures and return its path. done_rounds: rounds the ledger item already has."""
    if verdict not in VERDICTS:
        refuse(f"verdict must be one of {', '.join(VERDICTS)}: {verdict}")
    if round_no < 1:
        refuse("round must be 1 or more")
    if len(fixes) > MAX_TASTE_FIXES:
        refuse(f"at most {MAX_TASTE_FIXES} fixes, got {len(fixes)}")
    if verdict == "ITERATE" and not fixes:
        refuse("ITERATE needs at least one --fix")
    if not captures:
        refuse("taste-record needs at least one --capture")
    paths = [os.path.abspath(os.path.expanduser(p)) for p in captures]
    for path in paths:
        if not os.path.isfile(path):
            refuse(f"capture file not found: {path}")
    folders = {os.path.dirname(p) for p in paths}
    if len(folders) > 1:
        refuse("captures must share one directory")
    receipt = {
        "verdict": verdict, "round": round_no, "reviewer": reviewer, "fixes": list(fixes),
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "captures": {os.path.basename(p): file_hash(p) for p in paths},
    }
    if item_id is not None:
        receipt["item"] = item_id
    target = os.path.join(folders.pop(), RECEIPT_NAME)
    expected = max(previous_round(target), done_rounds) + 1
    if round_no != expected:
        refuse(f"round must be {expected} here (rounds count up one at a time from 1); got {round_no}")
    entries = ledger_entries()
    used = {e.get("consumed") for e in entries}
    now = time.time()
    for entry in entries:
        if entry.get("agent_type") == TASTE_REVIEWER:
            try:
                float(entry.get("time", 0))
            except (TypeError, ValueError):
                refuse(f"permit {entry.get('id')} in {TASTE_LEDGER} has a non-numeric time; {LEDGER_FIX}")
    permits = [e for e in entries if e.get("agent_type") == TASTE_REVIEWER and e.get("id") not in used
               and now - float(e.get("time", 0)) <= TASTE_PERMIT_SECONDS]
    if not permits:
        refuse(f"no taste-reviewer permit: taste-record runs only inside the {TASTE_REVIEWER} agent, where the "
               f"PreToolUse hook writes one; {FIX}")
    permit = permits[-1]["id"]
    receipt["attest"] = {"id": permit, "seal": seal(receipt, permit)}
    with open(os.path.expanduser(TASTE_LEDGER), "a+", encoding="utf-8") as handle:
        handle.seek(0)
        text = handle.read()
        lead = "" if not text or text.endswith("\n") else "\n"  # A cut-off last line must not swallow ours.
        handle.write(lead + json.dumps({"consumed": permit, "seal": receipt["attest"]["seal"]}) + "\n")
    with open(target, "w", encoding="utf-8") as handle:
        json.dump(receipt, handle, indent=2)

    return target


def register(sub, locked, load, save):
    """Record reviewer receipts and Orchestrator corrections."""
    def run_record(args):
        if args.item is None:
            print(record(args.verdict, args.round_no, args.fix, args.capture, args.reviewer))
            return
        with locked():
            data = load()
            found = [i for i in data["items"] if i["id"] == args.item]
            if not found:
                refuse(f"no item with id {args.item}")
            done = int(found[0].get("taste_rounds", 0))
            print(record(args.verdict, args.round_no, args.fix, args.capture, args.reviewer,
                         done, item_id=args.item))
            found[0]["taste_rounds"] = args.round_no
            save(data)

    def run_correct(args):
        with locked():
            data = load()
            correct_round(data, args.item, args.round_no, args.capture, args.reason)
            save(data, expire_attempts=False)

    taste = sub.add_parser("taste-record", help="write taste.json beside captures after a taste review")
    taste.add_argument("--verdict", required=True)
    taste.add_argument("--round", type=int, required=True, dest="round_no")
    taste.add_argument("--fix", action="append", default=[], help="a ranked fix; repeatable, at most 5")
    taste.add_argument("--capture", action="append", default=[], help="a capture file; repeatable")
    taste.add_argument("--reviewer", required=True)
    taste.add_argument("--item", type=int, help="ledger item id: count rounds for the item, not per folder")
    taste.set_defaults(func=run_record)

    correct = sub.add_parser(
        "taste-correct", help="attest a higher round for an item's sealed taste receipt",
        description="The scope's Orchestrator records the actual round and reason on the item. "
                    "Use ask with the same item and captures to apply the correction.",
    )
    correct.add_argument("--item", type=int, required=True)
    correct.add_argument("--round", type=int, required=True, dest="round_no")
    correct.add_argument("--capture", action="append", required=True, help="capture from the sealed review; repeatable")
    correct.add_argument("--reason", required=True, help="why the sealed round understates the actual review round")
    correct.set_defaults(func=run_correct)


def correct_round(data, item_id, round_no, captures, reason):
    if type(item_id) is not int or item_id < 1:
        refuse("item must be a positive integer")
    if type(round_no) is not int or round_no < 1:
        refuse("round must be a positive integer")
    if not isinstance(reason, str) or not reason.strip():
        refuse("taste-correct needs a reason")
    item = next((entry for entry in data["items"] if entry["id"] == item_id), None)
    if item is None:
        refuse(f"no item with id {item_id}")
    caller = identify(data)
    require_manager(data, caller, item["repo"], f"correct the taste round on #{item_id}", (ORCHESTRATOR,))
    if not captures or any(not isinstance(path, str) or not path.strip() for path in captures):
        refuse("taste-correct needs at least one capture")
    receipt = verified_receipt([os.path.abspath(os.path.expanduser(path)) for path in captures])
    require_receipt_item(receipt, item_id)
    current = item.get("taste_rounds", 0)
    parked = item.get("taste", {}).get("round", 0)
    history = item.get("taste_round_corrections", [])
    latest = history[-1]["round"] if history else 0
    if any(type(value) is not int or value < 0 for value in (current, parked, latest)):
        refuse(f"item #{item_id} has an invalid taste round counter")
    floor = max(receipt["round"], current, parked, latest)
    if round_no <= floor:
        refuse(f"corrected round must exceed {floor}; got {round_no}")
    item.setdefault("taste_round_corrections", []).append({
        "at": datetime.now(timezone.utc).isoformat(),
        "by": caller.token, "reason": reason.strip(), "previous_round": item.get("taste_rounds"),
        "round": round_no, "receipt": receipt,
    })
    item["taste_rounds"] = round_no


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate JSON field")
    return fields


def verified_receipt(capture_paths, *, complete=False):
    """Validate the original reviewer seal and capture bytes before using any round correction."""
    files = expand(capture_paths)
    hint = "run the taste-reviewer on the captures, or pass --taste-exempt REASON for non-visual captures"
    if not files:
        refuse(f"no capture files found; {hint}")
    folders = {os.path.dirname(f) for f in files}
    if len(folders) > 1:
        refuse(f"captures must share one directory to carry one taste receipt; {hint}")
    path = os.path.join(folders.pop(), RECEIPT_NAME)
    if not os.path.isfile(path):
        refuse(f"no {RECEIPT_NAME} next to the captures; {hint}")
    try:
        with open(path, encoding="utf-8") as handle:
            receipt = json.load(handle, object_pairs_hook=unique_fields if complete else None)
        recorded, verdict, round_no = receipt["captures"], receipt["verdict"], receipt["round"]
    except (OSError, ValueError, KeyError, TypeError):
        refuse(f"{path} is unreadable; re-run taste-record")
    if verdict not in VERDICTS:
        refuse(f"{path} holds an unknown verdict: {verdict}")
    if type(round_no) is not int or round_no < 1 or not isinstance(recorded, dict):
        refuse(f"{path} has an invalid round or capture map; re-run taste-record")
    attest = receipt.get("attest") if isinstance(receipt.get("attest"), dict) else {}
    body = {key: value for key, value in receipt.items() if key != "attest"}
    entries = ledger_entries(strict=True)
    permits = [e for e in entries if e.get("id") == attest.get("id") and "agent_type" in e]
    permit = next(iter(permits), {})
    consumed = [e.get("seal") for e in entries if e.get("consumed") == attest.get("id")]
    sealed = seal(body, str(attest.get("id")))
    if complete:
        if set(recorded) != {os.path.basename(file) for file in files}:
            refuse(f"{path} requires every capture in the sealed receipt")
        if len(permits) != 1 or not isinstance(attest.get("id"), str) or not attest["id"].strip():
            refuse(f"{path} requires one unambiguous taste-reviewer permit")
    if not (receipt.get("reviewer") == TASTE_REVIEWER and permit.get("agent_type") == TASTE_REVIEWER
            and consumed == [sealed] and attest.get("seal") == sealed):
        refuse(f"{path} was not written by the {TASTE_REVIEWER} agent (hand-written, edited, or another reviewer); "
               f"{FIX}")
    for file in files:
        name = os.path.basename(file)
        changed = f"capture {name} changed or is missing since the taste review; re-run the taste reviewer"
        if not os.path.isfile(file):
            refuse(changed)
        try:
            digest = file_hash(file)
        except OSError:
            refuse(changed)
        if recorded.get(name) != digest:
            refuse(changed)

    return receipt


def require_receipt_item(receipt, item_id):
    bound_item = receipt.get("item")
    if type(bound_item) is not int or bound_item != item_id:
        refuse(f"taste receipt must be recorded for item #{item_id}; re-run taste-record --item {item_id}")


def receipt_owner(receipt, item, items):
    """The ledger item whose receipt this is: the asking item, or its direct parent (#2202). Refuses any other."""
    if "parent" in item and receipt["item"] == item["parent"]:
        parent = next((entry for entry in items if entry["id"] == item["parent"]), None)
        if parent is not None:
            return parent
    require_receipt_item(receipt, item["id"])

    return item


def gate(capture_paths, exempt, item=None, items=()):
    """Return the `taste` value for an ask's item, or refuse. None when the ask has no captures.
    items: the ledger rows, so a child item can use its parent's receipt."""
    if exempt is not None and not exempt.strip():
        refuse("--taste-exempt needs a reason")
    if not capture_paths:
        return None
    if exempt is not None:
        return {"exempt": exempt.strip()}
    receipt = verified_receipt(capture_paths)
    owner = receipt_owner(receipt, item, items) if item is not None and "item" in receipt else {}
    verdict, round_no = receipt["verdict"], receipt["round"]
    history = owner.get("taste_round_corrections") or []
    if history:
        correction = history[-1]
        if correction["receipt"] == receipt and correction["round"] == owner.get("taste_rounds"):
            round_no = correction["round"]
    floor = MAX_TASTE_ITERATIONS + 1
    if verdict == "ITERATE" and round_no < floor:
        refuse(f"taste verdict is ITERATE at round {round_no}; fix the ranked items and re-review "
               f"(park only from round {floor})")

    return {"verdict": verdict, "round": round_no, "fixes": receipt.get("fixes", []),
            "reviewer": receipt.get("reviewer", "")}
