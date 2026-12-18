"""Checkpoint data and eligibility rules shared by the ledger and host adapters."""
from pathlib import Path
from stat import S_ISREG

from .conductor_registry import Fail
from .constants import EXIT_INVALID_ITEM
from .ledger_decision import full_path, given
from .model_fallback import logical_stage, normalize_provider

RESUME_FIELDS = ("checkpoint", "expected_preview", "resume_authorization")
GRANTED, REVOKED = "granted", "revoked"
PENDING, PARKED, RECONCILE, ACCEPTED = "pending", "parked", "reconcile", "accepted"
AWAITING_AUTHORIZATION = "awaiting-authorization"


def add_resume_args(parser):
    parser.add_argument("--checkpoint", help="name the saved stage on this item")
    parser.add_argument("--expected-preview", help="path to the file that completes this checkpoint")
    parser.add_argument("--resume-authorization", choices=(GRANTED, REVOKED),
                        help="record the user's authorization for this checkpoint")


def record_for(item, checkpoint):
    return (item.get("resume_records") or {}).get(checkpoint)


def current_record(item):
    return record_for(item, item.get("checkpoint"))


def park_pending(item):
    record = current_record(item)
    if record:
        if record["state"] == PENDING:
            record["state"] = PARKED
        record.pop("park_reason", None)


def edit_checkpoint(item, args):
    edits = given(args, *RESUME_FIELDS)
    owner = args.owner if args.owner is not None else item.get("owner")
    if owner != item.get("owner") or (item["state"] == "running" and args.state not in (None, "running")):
        park_pending(item)
    if not edits:
        return
    checkpoint = edits.pop("checkpoint", item.get("checkpoint"))
    if not checkpoint or not checkpoint.strip():
        raise Fail("resume options require a nonempty --checkpoint", EXIT_INVALID_ITEM)
    record = record_for(item, checkpoint)
    if checkpoint != item.get("checkpoint"):
        if record:
            raise Fail("use a new name for the next checkpoint", EXIT_INVALID_ITEM)
        park_pending(item)
        item["checkpoint"] = checkpoint
        record = {"item_id": item["id"], "checkpoint": checkpoint, "state": PENDING,
                  "scope": item["repo"], "owner": owner, "stop_observed": False}
        item.setdefault("resume_records", {})[checkpoint] = record
    if "expected_preview" in edits:
        if not edits["expected_preview"].strip():
            raise Fail("--expected-preview must be a file path", EXIT_INVALID_ITEM)
        edits["expected_preview"] = full_path(edits["expected_preview"])
    if edits.get("resume_authorization") == GRANTED and record["state"] == PARKED:
        if record.get("park_reason") != AWAITING_AUTHORIZATION:
            raise Fail("checkpoint is parked. To grant authorization, use a new --checkpoint name", EXIT_INVALID_ITEM)
        record.pop("park_reason")
        record["state"] = PENDING
    record.update(edits)
    if record.get("resume_authorization") == REVOKED:
        park_pending(item)


def candidate_for(record):
    # A grant must invalidate candidates captured before the checkpoint was parked.
    return {field: record.get(field) for field in
            ("item_id", "checkpoint", "state", "scope", "owner", "expected_preview", "resume_authorization")}


def find_item(data, item_id):
    return next((item for item in data["items"] if item["id"] == item_id), {})


def preview_status(record):
    path = record.get("expected_preview")
    if not path or not Path(path).is_absolute():
        return "unverified"
    try:
        return "finished" if S_ISREG(Path(path).stat().st_mode) else "unverified"
    except FileNotFoundError:
        return "missing"
    except (OSError, ValueError):
        return "unverified"


def owner_status(item, lookup):
    if lookup is None or not item.get("owner"):
        return "unverified"
    try:
        owners = lookup(item["repo"], item["owner"])
        if isinstance(owners, (str, bytes, dict)):
            return "unverified"
        owners = tuple(owners)
    except Exception:
        return "unverified"
    for owner in owners:
        if isinstance(owner, str) and owner:
            if owner == item["owner"]:
                return "active"
        elif (isinstance(owner, dict) and type(owner.get("item_id")) is int
              and isinstance(owner.get("thread_id"), str) and owner["thread_id"]):
            if owner["item_id"] == item["id"]:
                return "active"
        else:
            return "unverified"
    return "stalled"


def fallback_exhausted(data, record):
    attempts = [row for row in data.get("attempts", {}).values()
                if row["task"] == str(record["item_id"]) and row["stage"] == record["checkpoint"]
                and row["expected"]["scope"] == record["scope"]]
    for original in attempts:
        target = original.get("switched_to")
        if target and any(row["outcome"] == "limit" and logical_stage(row) == logical_stage(original)
                          and normalize_provider(row["provider"]) == target["provider"]
                          and row["model"] == target["model"] for row in attempts):
            return True
    return False


def checkpoint_valid(data, item, record):
    return (item.get("checkpoint") == record["checkpoint"] and item["state"] == "running"
            and item["repo"] == record["scope"] and item["owner"] == record["owner"]
            and not fallback_exhausted(data, record))
