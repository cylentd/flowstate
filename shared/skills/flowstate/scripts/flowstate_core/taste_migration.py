"""Plan, apply and reverse a ledger-only import of verified historical taste rounds."""
import json
from datetime import datetime, timezone
from pathlib import Path

from .authority import identify, require_manager
from .conductor_registry import ORCHESTRATOR, bound_coordinator
from .scope_keys import canon
from .taste_migration_evidence import evidence_path, nonempty, read_manifest, verify_attempt, verify_files
from .taste_receipt import refuse

COMMAND = "taste-migrate"
HISTORY = "taste_migrations"
COUNTER = "taste_rounds"


def authorized_item(data, item_id):
    matches = [item for item in data["items"] if type(item["id"]) is int and item["id"] == item_id]
    if len(matches) != 1:
        refuse(f"expected one ledger item with id {item_id}")
    item, = matches
    caller = identify(data)
    scope = canon(data, item["repo"])
    require_manager(data, caller, scope, f"migrate taste rounds on #{item_id}", (ORCHESTRATOR,))
    if bound_coordinator(data, scope, allow_unbound=False) != caller.token:
        refuse(f"{caller.token} may not migrate taste rounds without an explicit Orchestrator binding for {scope}")
    return item, caller.token


def taste_state(item):
    prior = {"present": COUNTER in item}
    if prior["present"]:
        prior["value"] = item[COUNTER]
    taste = item.get("taste") or {}
    corrections = item.get("taste_round_corrections") or []
    return prior, {"parked_taste": taste, "correction_count": len(corrections)}


def next_round(item, prior, state):
    current = prior.get("value", 0)
    parked = state["parked_taste"].get("round", 0)
    corrections = item.get("taste_round_corrections") or []
    corrected = corrections[-1]["round"] if corrections else 0
    if any(type(value) is not int or value < 0 for value in (current, parked, corrected)):
        refuse("item has an invalid taste round counter")
    if current < max(parked, corrected):
        refuse("item taste counter is behind its parked review or correction")
    return current + 1


def proof_keys(rounds):
    return [(field, entry[field]) for entry in rounds for field in ("seal", "attempt") if field in entry]


def check_reuse(data, item, rounds):
    keys = proof_keys(rounds)
    if len(keys) != len(set(keys)):
        refuse("duplicate sealed receipt or delivered attempt in the migration")
    keys = set(keys)
    for other in data["items"]:
        for entry in other.get(HISTORY, []):
            if not keys.intersection(proof_keys(entry["rounds"])):
                continue
            if other["id"] != item["id"]:
                refuse(f"evidence already migrated onto item #{other['id']}")
            if entry["rounds"] != rounds:
                refuse("evidence overlaps a different migration on this item")
            return entry
    return None


def plan_apply(data, item, by, args, files):
    rounds = [{**entry, **verify_attempt(data, item, entry, summary)} if "attempt" in entry else entry
              for entry, summary in files]
    existing = check_reuse(data, item, rounds)
    if existing:
        if existing["reason"] != args.reason:
            refuse("migration already recorded with a different provenance reason")
        status = "reversed" if "reversal" in existing else "applied"
        return {"status": status, **existing}, False
    prior, state = taste_state(item)
    start = next_round(item, prior, state)
    if [entry["round"] for entry in rounds] != list(range(start, start + len(rounds))):
        refuse(f"verified rounds must be consecutive starting at {start}")
    return {
        "status": "planned", "migration_id": len(item.get(HISTORY, [])) + 1, "item": item["id"],
        "repo": canon(data, item["repo"]), "by": by, "reason": args.reason,
        "manifest_sha256": args.manifest_sha256.lower(), "rounds": rounds, "prior_taste_rounds": prior,
        "prior_taste_state": state, "through_round": rounds[-1]["round"],
    }, True


def plan_rollback(item, migration_id):
    history = item.get(HISTORY, [])
    entry = next((entry for entry in history if entry["migration_id"] == migration_id), None)
    if entry is None:
        refuse(f"no migration {migration_id} for item #{item['id']}")
    if "reversal" in entry:
        return {"status": "reversed", **entry}, False
    current, state = taste_state(item)
    if (any("reversal" not in later for later in history[migration_id:])
            or type(current.get("value")) is not int or current["value"] != entry["through_round"]
            or state != entry["prior_taste_state"]):
        refuse("item taste state changed since migration; reverse later migrations first and preserve later reviews")
    return {"status": "planned", **entry}, True


def apply_change(item, plan, args, by):
    record = {key: value for key, value in plan.items() if key != "status"}
    at = datetime.now(timezone.utc).isoformat()
    if args.rollback is None:
        record["at"] = at
        item.setdefault(HISTORY, []).append(record)
        item[COUNTER] = record["through_round"]
        return {"status": "applied", **record}
    prior = record["prior_taste_rounds"]
    if prior["present"]:
        item[COUNTER] = prior["value"]
    else:
        del item[COUNTER]
    reversal = {"at": at, "by": by, "reason": args.reason}
    item[HISTORY][args.rollback - 1]["reversal"] = reversal
    return {"status": "reversed", **record, "reversal": reversal}


def execute(args, ledger_path, locked, load, save):
    if args.item < 1 or not nonempty(args.reason):
        refuse("taste-migrate requires a positive item ID and non-empty provenance reason")
    args.reason = args.reason.strip()
    data = load()
    item, by = authorized_item(data, args.item)
    if args.rollback is None:
        if not args.manifest or not args.manifest_sha256:
            refuse("taste-migrate requires --manifest and --manifest-sha256")
        ledger_dir = ledger_path().parent.resolve()
        path = evidence_path(args.manifest, Path.cwd(), ledger_dir, "manifest")
        files = verify_files(read_manifest(path, args.manifest_sha256), path.parent, ledger_dir)
    else:
        if args.rollback < 1 or args.manifest is not None or args.manifest_sha256 is not None:
            refuse("--rollback requires a positive migration ID and no manifest")
        files = []

    def plan(data, item, by):
        if args.rollback is not None:
            return plan_rollback(item, args.rollback)
        return plan_apply(data, item, by, args, files)

    result, changed = plan(data, item, by)
    if changed and not args.dry_run:
        # Repeat ledger checks under the write lock in case another command updated the item or claimed the proof.
        with locked():
            data = load()
            item, by = authorized_item(data, args.item)
            result, changed = plan(data, item, by)
            if changed:
                result = apply_change(item, result, args, by)
                save(data, expire_attempts=False)
    print(json.dumps(result, indent=2))


def register(sub, ledger_path, locked, load, save):
    parser = sub.add_parser(COMMAND, help="import verified historical taste evidence for a ledger item")
    parser.add_argument("--item", type=int, required=True, help="target ledger item ID")
    parser.add_argument("--reason", required=True, help="provenance for the import or reason for reversal")
    parser.add_argument("--manifest", help="reviewed evidence manifest with expected rounds and capture hashes")
    parser.add_argument("--manifest-sha256", help="SHA-256 of the independently verified manifest")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="validate and print the plan without writes")
    mode.add_argument("--rollback", type=int, metavar="MIGRATION_ID", help="reverse an applied migration")
    parser.set_defaults(func=lambda args: execute(args, ledger_path, locked, load, save))
