"""Checkpoint a Coordinator and transfer its live role and report routes."""
import json
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5

from .aliases import canon
from .conductor_registry import (
    KEPT_ON_TRANSFER, Fail, coordinator_for, current_t3_thread, is_coordinator, is_stale, one_thread_token,
    registration,
)
from .ledger_brief import open_questions
from .store import project_identity

HANDOFF_RULES = (
    "Auto-dispatch idle Leads immediately for unblocked/approved work; never ask the Owner to nudge.",
    "Always park Look/decision items via `flowstate.py ask` and link `<looks_url>#<ID>` (from user config).",
    "Allow a single one-shot `schedule_task` (`type: 'once'` at `quota reset + 2m`) to auto-resume Leads after a quota-wall error.",
    "Echo intent first: for open-ended Owner product, UX, or visual direction requests, echo back their intent (what, why, aligned outcome) and confirm alignment before filing items, editing `GOALS.md`, or dispatching Leads (exempt: explicit mechanical tickets, clear bug repros, status checks, parked-item answers).",
)


def require_live(data, token, now):
    if not is_coordinator(data, token) or token in (data.get("settled") or {}):
        raise Fail(f"{token} is not a current Orchestrator", 2)
    if is_stale(data["coordinators"][token].get("seen"), now):
        raise Fail(f"Orchestrator {token} is stale", 2)


def bound_keys(data, token, now):
    return sorted(key for key in data["conductors"]
                  if coordinator_for(data, key, allow_unbound=False, now=now) == token)


def prepare(data, project, caller, summary, now):
    require_live(data, caller, now)
    key = str(uuid5(NAMESPACE_URL, f"flowstate:coordinator-rotation:{project}:{caller}"))
    rotations = data.get("coordinator_rotations") or {}
    if key in rotations:
        return rotations[key], False
    if not summary.strip():
        raise Fail("Orchestrator checkpoint summary is empty", 2)
    keys = bound_keys(data, caller, now)
    scopes = {canon(data, scope) for scope in keys}
    row = {
        "id": key, "project": project, "status": "prepared", "old": caller,
        "launch_request_id": f"coordinator-launch-{key}", "created": now.isoformat(),
        "summary": summary, "bound_keys": keys,
        "open_asks": [item for item in open_questions(data["items"]) if canon(data, item["repo"]) in scopes],
        "handoff_rules": list(HANDOFF_RULES),
    }
    data.setdefault("coordinator_rotations", {})[key] = row
    return row, True


def transfer(data, row, caller, successor, now):
    if row["old"] != caller:
        raise Fail("Orchestrator checkpoint does not belong to the caller", 2)
    if row.get("new"):
        if row["new"] != successor:
            raise Fail("Orchestrator checkpoint already has a different successor", 2)
        if "handoff_rules" not in row:
            return {**row, "handoff_rules": list(HANDOFF_RULES)}, False
        return row, False

    require_live(data, caller, now)
    if registration(data, successor):
        raise Fail(f"Orchestrator rotation requires a fresh successor. {successor} is already registered", 2)

    bindings = data.get("coordinator_bindings") or {}
    for key in bound_keys(data, caller, now):
        if key in bindings:
            bindings[key] = successor
        entry = data["conductors"][key]
        if entry.get("coordinator") == caller:
            entry["coordinator"] = successor

    registry = data["coordinators"]
    stamp = now.isoformat()
    old = registry.pop(caller)
    data.setdefault("settled", {})[caller] = dict(old, settled=stamp, coordinator_successor=successor)
    registry[successor] = {"session": successor, "seen": stamp, "registered": stamp, "predecessor": caller,
                           **{key: old[key] for key in KEPT_ON_TRANSFER if key in old}}
    row.update(status="transferred", new=successor, send_request_id=f"coordinator-resume-{row['id']}")
    row.setdefault("handoff_rules", list(HANDOFF_RULES))
    return row, True


def pending_claims(data, project, caller):
    if registration(data, caller):
        raise Fail(f"Orchestrator claim requires a fresh thread. {caller} is already registered", 2)
    return [row for row in (data.get("coordinator_rotations") or {}).values()
            if row["project"] == project and row["status"] == "prepared"]


def claim(data, project, caller, now, observed):
    pending = pending_claims(data, project, caller)
    if pending != [observed]:
        raise Fail("Orchestrator checkpoint changed before claim", 2)
    row = pending[0]
    return transfer(data, row, row["old"], caller, now)


def transition(data, args, project, caller, now, observed=None):
    if args.action == "prepare":
        return prepare(data, project, caller, args.summary, now)
    if args.action == "claim":
        return claim(data, project, caller, now, observed)

    row = (data.get("coordinator_rotations") or {}).get(args.id)
    if not row or row["project"] != project:
        raise Fail("Orchestrator checkpoint does not exist in this project", 2)
    if args.action == "transfer":
        return transfer(data, row, caller, one_thread_token(args.to, "--to"), now)
    if row.get("new") != caller:
        raise Fail("Orchestrator checkpoint was not transferred to the caller", 2)
    require_live(data, caller, now)
    if "handoff_rules" not in row:
        return {**row, "handoff_rules": list(HANDOFF_RULES)}, False
    return row, False


def command(args, locked, load, save):
    caller = current_t3_thread()
    project = project_identity()
    observed = None
    if args.action == "claim":
        pending = pending_claims(load(), project, caller)
        if not pending:
            print(json.dumps({"status": "no-checkpoint"}))
            return
        if len(pending) != 1:
            raise Fail("ambiguous Orchestrator checkpoints in this project", 2)
        observed = pending[0]
    if args.action == "resume":
        result, _ = transition(load(), args, project, caller, datetime.now(timezone.utc))
    else:
        with locked():
            data = load()
            result, changed = transition(data, args, project, caller, datetime.now(timezone.utc), observed)
            if changed:
                save(data, expire_attempts=False)
    print(json.dumps(result))


def register(sub, locked, load, save):
    parser = sub.add_parser("rotate-orchestrator", aliases=["rotate-coordinator"],
                            help="checkpoint and transfer this project's Orchestrator")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("prepare").add_argument("--summary", required=True)
    move = actions.add_parser("transfer")
    move.add_argument("id")
    move.add_argument("--to", required=True)
    actions.add_parser("claim")
    actions.add_parser("resume").add_argument("id")
    parser.set_defaults(func=lambda args: command(args, locked, load, save))
