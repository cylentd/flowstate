"""Read-only second check for a single T3 settlement. See adapters/t3-settlement.md."""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from flowstate_core import holds
from flowstate_core.conductor_registry import (
    Fail, LEGACY_HOLD_FLAGS, is_stale, one_thread_token, session_tokens, t3_tokens,
)
from flowstate_core.coordinator_rotation import verified_launch
from flowstate_core.ledger_io import ledger_path
from flowstate_core.scope_keys import canon, scope_key
from flowstate_core.store import store_dir

MAX_READ_SECONDS = 60
BLOCKERS = ("pinned", "user", "approval", "hold", "pr", "work", "tasks", "settled")


def present(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def verified_reads(proof, caller, now):
    first, fresh = proof["first"], proof["fresh"]
    identity = [fresh[key] for key in ("environment", "project", "thread")]
    if not all(map(present, [*identity, caller, fresh["revision"]])) or identity != proof["target"]:
        return False
    if fresh["owner"] != caller or fresh["thread"] == caller:
        return False
    times = []
    for read in (first, fresh):
        if read["disposable"] is not True or read["handoff"] is not True:
            return False
        if any(read[key] is not False for key in BLOCKERS):
            return False
        times.append(datetime.fromisoformat(read["observed"]))
    return (dict(first, observed=fresh["observed"]) == fresh and times[0] <= times[1] <= now
            and (now - times[0]).total_seconds() <= MAX_READ_SECONDS)


def protected(data, target):
    """A partial registry or a surviving management route can hide a current holder."""
    if target in data.get("coordinator_bindings", {}).values():
        return True
    for entry in data["conductors"].values():
        if not entry["session"].split() or target in (entry.get("coordinator"), entry.get("reports_to")):
            return True
    for name in ("coordinators", "executives"):
        for key, entry in data.get(name, {}).items():
            if t3_tokens(entry["session"]) != {key} or target == entry.get("reports_to"):
                return True
    return any(roles(data, target))


def roles(data, token):
    for key, entry in data["conductors"].items():
        if token in session_tokens(entry):
            yield "lead", key, entry
    for name in ("coordinators", "executives"):
        for key, entry in data.get(name, {}).items():
            if key == token or token in session_tokens(entry):
                yield name, key, entry


def conflicting_attempt(data, thread, selected):
    for name, row in data.get("attempts", {}).items():
        recorded = (row.get("delivered_thread"), (row.get("codex_worker") or {}).get("thread"),
                    (row.get("observed") or {}).get("thread"))
        if name == selected and any(value is not None and value != thread for value in recorded):
            return True
        if name != selected and thread in recorded:
            return True
    return False


def item_clear(data, row, scope):
    # Mirror dispatch_item's explicit item precedence for imported receipts.
    if "item" in row:
        number = row["item"]
    else:
        try:
            number = int(row.get("task", ""))
        except ValueError:
            return True  # Named task without an item.
    item, = [item for item in data["items"] if item["id"] == number]
    return (type(number) is int and item["repo"] == scope and item["state"] in holds.CLOSED
            and not holds.item_hold(data, item))


def worker(data, proof, scope):
    host = proof["fresh"]
    row = data["attempts"][proof["attempt"]]
    observed = row["observed"]
    if (host["status"] != "completed" or row["outcome"] != "accepted"
            or not isinstance(row["report"], str) or not row["report"].strip()
            or not row["closed"] or not row["delivered"] or row["delivered_thread"] != host["thread"]
            or observed["scope"] != scope or "takeover" in proof):
        return False
    if "expected" in row and row["expected"]["scope"] != scope:
        return False
    if not item_clear(data, row, scope):
        return False
    if "remote" in row:
        remote = row["remote"]
        assignment = remote["assignment"]
        return (remote["requester"] == host["owner"] and assignment["attempt"] == proof["attempt"]
                and assignment["scope"] == scope and observed["thread"] == host["thread"]
                and assignment["environment"] == observed["environment"] == host["environment"])
    return (row.get("host", host["environment"]) == host["environment"]
            and proof["parent"] == host["owner"] and proof["localEnvironment"] == host["environment"])


def lead_takeover(data, target, owner, scope, old):
    rotations = [(key, row) for key, row in data.get("lead_rotations", {}).items()
                 if row["old"] == target and (row.get("new") or not (
                     row.get("restored_in_place") or row.get("abandoned")))]
    if "rotation" not in old:
        return not rotations
    (key, row), = rotations
    task = row["wake_task"]
    return (present(key) and key == old["rotation"] == row["id"] and row["scope"] == scope
            and row["new"] == owner and present(row["restored"])
            and not row.get("abandoned") and not row.get("restored_in_place")
            and (task is None or (present(task) and row.get("bound") is True)))


def matching_host(row, host):
    return (row.get("environment_id", host["environment"]) == host["environment"]
            and row.get("project_id", host["project"]) == host["project"])


def coordinator_takeover(data, target, owner, entry, old, host):
    rotations = [(key, row) for key, row in data.get("coordinator_rotations", {}).items()
                 if row["old"] == target and row["status"] != "superseded"]
    launches = [(key, row) for key, row in data.get("orchestrator_launches", {}).items()
                if row.get("new") == owner]
    if not rotations and not launches:
        return not old.get("reports_to") and not entry.get("reports_to")
    if launches:
        (key, row), = launches
        return (not rotations and key == row["id"] and row["status"] == "registered"
                and row.get("replaces", target) == target and old.get("replaced_by_approval", key) == key
                and row["project"] == old["project_binding"] == entry["project_binding"]
                and present(row["authorized_by"]) and matching_host(row, host))
    (key, row), = rotations
    if (key != row["id"] or row["status"] != "transferred" or row["new"] != owner
            or row.get("abandoned") or entry["predecessor"] != target or not matching_host(row, host)):
        return False
    if not old.get("reports_to") and not entry.get("reports_to"):
        return all(reg.get("project_binding", row["project"]) == row["project"] for reg in (old, entry))
    return (present(entry["reports_to"]) and present(row["authorized_by"])
            and entry["project_binding"] == row["project"] and verified_launch(data, row))


def eligible(data, proof, caller):
    try:
        now = datetime.now(timezone.utc)
        if not verified_reads(proof, caller, now):
            return False
        host = proof["fresh"]
        if conflicting_attempt(data, host["thread"], proof.get("attempt")):
            return False
        target, owner = "t3:" + host["thread"], "t3:" + caller
        one_thread_token(owner, "owner")
        if protected(data, target) or owner in data.get("settled", {}):
            return False
        (role, key, entry), = roles(data, owner)
        if is_stale(entry["seen"], now) or any(entry.get(flag) for flag in LEGACY_HOLD_FLAGS):
            return False
        if role == "lead":
            matches = [k for k in data["conductors"] if scope_key(data, k) == scope_key(data, key)]
            if (not present(key) or canon(data, key) != key or matches != [key]
                    or t3_tokens(entry["session"]) != {owner} or holds.scope_hold(data, key, now)):
                return False
        retired = data.get("settled", {})
        if "attempt" in proof:
            return role == "lead" and target not in retired and worker(data, proof, key)
        old = retired[target]
        if (proof["takeover"] is not True or not old["settled"] or host["status"] not in ("completed", "idle")
                or any(old.get(flag) for flag in LEGACY_HOLD_FLAGS)):
            return False
        if role == "lead":
            return (old["scope"] == key and entry["predecessor"] == target
                    and lead_takeover(data, target, owner, key, old))
        successor = "ea_successor" if role == "executives" else "coordinator_successor"
        return (key == owner and old[successor] == owner
                and (role == "executives" or coordinator_takeover(data, target, owner, entry, old, host)))
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, Fail):
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("proof", type=Path)
    args = parser.parse_args(argv)
    try:
        data = json.loads(ledger_path(store_dir()).read_text(encoding="utf-8"))
        proof = json.loads(args.proof.read_text(encoding="utf-8"))
        if eligible(data, proof, os.environ.get("T3CODE_THREAD_ID")):
            host = proof["fresh"]
            print(json.dumps(dict(environmentId=host["environment"], threadId=host["thread"])))
            return 0
    except (OSError, ValueError, Fail) as error:
        print(error, file=sys.stderr)
    print("Keep open: settlement evidence incomplete, stale or conflicting.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
