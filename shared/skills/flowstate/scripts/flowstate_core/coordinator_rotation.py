"""Checkpoint a Coordinator and transfer its live role and report routes."""
import json
import sys
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5

from .aliases import canon
from .authority import EA, ORCHESTRATOR, bind_message, identify, refuse, require_role
from .conductor_registry import (
    KEPT_ON_TRANSFER, Fail, bound_coordinator, current_t3_thread, is_coordinator, is_stale, one_thread_token,
    registration,
)
from .constants import ROTATE_HOST_RUNS, STANDING_ROTATION
from .ea_events import ROTATION, deliver, queue
from .executive import require_vacant_project
from .holds import active, legacy_holds
from .ledger_brief import open_questions
from .portfolio import find, require_own_store
from .store import project_identity
from . import wake_binding

HANDOFF_RULES = (
    "Auto-dispatch idle Leads immediately for unblocked/approved work; never ask the Owner to nudge.",
    "Always park Look/decision items via `flowstate.py ask` and link `<looks_url>#<ID>` (from user config).",
    "Allow a single one-shot `schedule_task` (`type: 'once'` at `quota reset + 2m`) to auto-resume Leads after a quota-wall error.",
    "Echo intent first: for open-ended Owner product, UX, or visual direction requests, echo back their intent (what, why, aligned outcome) and confirm alignment before filing items, editing `GOALS.md`, or dispatching Leads (exempt: explicit mechanical tickets, clear bug repros, status checks, parked-item answers).",
)


def require_current(data, token):
    if not is_coordinator(data, token) or token in (data.get("settled") or {}):
        raise Fail(f"{token} is not a current Orchestrator", 2)


def require_live(data, token, now):
    require_current(data, token)
    if is_stale(data["coordinators"][token].get("seen"), now):
        raise Fail(f"Orchestrator {token} is stale", 2)


def require_project(entry, project):
    binding = entry.get("project_binding")
    if (binding or entry.get("reports_to")) and binding != project:
        raise Fail("Orchestrator project binding does not match this project", 2)


def bound_keys(data, token):
    return sorted(key for key in data["conductors"] if bound_coordinator(data, key, allow_unbound=False) == token)


def snapshot(data, token, now):
    """What the successor must pick up. The ledger keeps deciding; this names what to look at."""
    keys = bound_keys(data, token)
    scopes = {canon(data, scope) for scope in keys}
    mine = [item for item in data["items"] if canon(data, item["repo"]) in scopes]
    ids = {item["id"] for item in mine}
    return {
        "bound_keys": keys, "open_asks": open_questions(mine),
        "holds": [hold["id"] for hold in active(data, now) if canon(data, hold["scope"]) in scopes],
        "legacy_holds": [fields["source"] for _, fields in legacy_holds(data) if canon(data, fields["scope"]) in scopes],
        "pending_deliveries": [{"item": item["id"], "handoff": key} for item in mine
                               for key, row in item.get("coordinator_handoffs", {}).items() if row["status"] != "sent"],
        "open_challenges": [row["id"] for row in (data.get("challenges") or {}).values()
                            if row["status"] == "open" and row["item"] in ids],
    }


def prepare(data, project, caller, summary, now):
    require_live(data, caller, now)
    require_project(data["coordinators"][caller], project)
    key = str(uuid5(NAMESPACE_URL, f"flowstate:coordinator-rotation:{project}:{caller}"))
    rotations = data.get("coordinator_rotations") or {}
    if key in rotations:
        return rotations[key], False
    if not summary.strip():
        raise Fail("Orchestrator checkpoint summary is empty", 2)
    row = {
        "id": key, "project": project, "status": "prepared", "old": caller,
        "launch_request_id": f"coordinator-launch-{key}", "created": now.isoformat(),
        "summary": summary, **snapshot(data, caller, now),
        "handoff_rules": list(HANDOFF_RULES),
    }
    data.setdefault("coordinator_rotations", {})[key] = row
    return row, True


def rotation_due(args):
    return args.run_count >= ROTATE_HOST_RUNS or args.plan_low


def guidance(data, args):
    """Advise the active role using host observations, without preparing a launch."""
    caller = identify(data)
    require_role(caller, (EA, ORCHESTRATOR), "check standing rotation")
    if caller.role == ORCHESTRATOR:
        require_project(caller.entry, project_identity())
    if args.run_count < 0:
        raise Fail("--run-count must be nonnegative", 2)
    if not rotation_due(args):
        return {"status": "below-threshold"}
    if args.busy:
        return {"status": "wait-for-quiet"}
    return {"status": "due", "next": "launch-ea prepare" if caller.role == EA else "rotate-orchestrator check"}


def check(data, project, caller, args, now):
    """At a threshold, checkpoint with a fresh summary and queue one event for the EA. Nothing stops:
    the Orchestrator keeps working until its successor takes over."""
    if not rotation_due(args):
        return {"status": "below-threshold"}, False
    row, created = prepare(data, project, caller, args.summary, now)
    row["due"] = now.isoformat()  # The standing authorization transfers only a checkpoint that came due.
    if row["status"] == "prepared" and not created and args.summary.strip():
        row.update(summary=args.summary, **snapshot(data, caller, now))
    if data["coordinators"][caller].get("reports_to"):
        queue(data, f"rotation-{row['id']}", ROTATION, f"Orchestrator {caller} is ready to rotate; checkpoint {row['id']}",
              identify(data), now.isoformat())
    return row, True


def predecessor_entry(data, token):
    return data["coordinators"].get(token) or (data.get("settled") or {}).get(token) or {}


def verified_launch(data, row):
    old = (data.get("settled") or {}).get(row["old"], {})
    return bool(row.get("authorized_by") and row["status"] == "transferred"
                and old.get("reports_to") and old.get("project_binding") == row["project"]
                and old.get("coordinator_successor") == row.get("new"))


def record_launch(data, row, args):
    """The EA starts a successor only for a user's message, in the host project the portfolio names."""
    entry = find(args.path)
    require_own_store(entry)
    host = entry["environmentId"], entry["projectId"]
    if row.get("new"):
        if not verified_launch(data, row):
            raise Fail("Orchestrator checkpoint has no verified Executive Assistant launch", 2)
        # Older EA transfers recorded the message but did not retain the host IDs.
        if (row.get("environment_id", host[0]), row.get("project_id", host[1])) != host:
            raise Fail("portfolio changed since the Orchestrator transfer", 2)
        return
    if not (args.authorized_by or "").strip():
        raise Fail("--authorized-by needs the host id of the user's message asking for this thread", 2)
    if (args.environment_id, args.project_id) != host:
        raise Fail(f"{args.to} does not run in {entry['name']}'s environment and project; do not use that thread", 2)
    if args.authorized_by.strip() == STANDING_ROTATION and not row.get("due"):
        refuse(f"checkpoint {row['id']} is not due; "
               "the standing authorization needs `rotate-orchestrator check` to pass")
    bind_message(data, args.authorized_by, f"rotating {row['old']}", False, rotation=True)
    row.update(authorized_by=args.authorized_by.strip(), environment_id=args.environment_id, project_id=args.project_id)


def move_routes(data, caller, successor):
    bindings = data.get("coordinator_bindings") or {}
    for key in bound_keys(data, caller):
        if key in bindings:
            bindings[key] = successor
        entry = data["conductors"][key]
        for field in ("coordinator", "reports_to"):
            if entry.get(field) == caller:
                entry[field] = successor


def transfer(data, row, caller, successor, now, *, by_ea=False):
    if row["old"] != caller:
        raise Fail("Orchestrator checkpoint does not belong to the caller", 2)
    old = predecessor_entry(data, caller)
    require_project(old, row["project"])
    if old.get("reports_to") and not by_ea:
        raise Fail("Orchestrator checkpoint must be transferred by its Executive Assistant", 2)
    if row.get("new"):
        if row["new"] != successor:
            raise Fail("Orchestrator checkpoint already has a different successor", 2)
        if "handoff_rules" not in row:
            return {**row, "handoff_rules": list(HANDOFF_RULES)}, False
        return row, False

    require_current(data, caller) if by_ea else require_live(data, caller, now)  # Queued work may outlast the stale limit.
    require_vacant_project(data, caller, old.get("project_binding"))
    if registration(data, successor):
        raise Fail(f"Orchestrator rotation requires a fresh successor. {successor} is already registered", 2)

    row.update(snapshot(data, caller, now))
    move_routes(data, caller, successor)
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


def resume(data, row, caller, now):
    if row.get("new") != caller:
        raise Fail("Orchestrator checkpoint was not transferred to the caller", 2)
    require_live(data, caller, now)
    require_project(data["coordinators"][caller], row["project"])
    if predecessor_entry(data, row["old"]).get("reports_to") and not verified_launch(data, row):
        raise Fail("Orchestrator checkpoint has no verified Executive Assistant launch", 2)
    return row if "handoff_rules" in row else {**row, "handoff_rules": list(HANDOFF_RULES)}


def transition(data, args, project, caller, now, observed=None):
    if args.action == "prepare":
        return prepare(data, project, caller, args.summary, now)
    if args.action == "check":
        return check(data, project, caller, args, now)
    if args.action == "claim":
        return claim(data, project, caller, now, observed)

    row = (data.get("coordinator_rotations") or {}).get(args.id)
    if not row or row["project"] != project:
        raise Fail("Orchestrator checkpoint does not exist in this project", 2)
    if args.action == "transfer":
        successor = one_thread_token(args.to.strip(), "--to")
        if predecessor_entry(data, row["old"]).get("reports_to") != caller:
            return transfer(data, row, caller, successor, now)
        require_role(identify(data), (EA,), "transfer an Orchestrator")
        record_launch(data, row, args)
        return transfer(data, row, row["old"], successor, now, by_ea=True)
    return resume(data, row, caller, now), False


def command(args, locked, load, save):
    if args.action == "status":
        print(json.dumps(guidance(load(), args)))
        return
    caller = current_t3_thread()
    project = project_identity(getattr(args, "path", None))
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
        if args.action == "check" and (event := f"rotation-{result.get('id')}") in (data.get("ea_events") or {}):
            deliver(event, datetime.now(timezone.utc).isoformat(), locked, load, save)
    if args.action in ("transfer", "claim") and (successor := result.get("new")):
        for line in wake_binding.lines(wake_binding.orchestrator_key(successor), successor):
            print(line, file=sys.stderr)
    print(json.dumps(result))


def register(sub, locked, load, save):
    parser = sub.add_parser("rotate-orchestrator", aliases=["rotate-coordinator"],
                            help="checkpoint and transfer this project's Orchestrator")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("prepare").add_argument("--summary", required=True)
    move = actions.add_parser("transfer")
    move.add_argument("id")
    move.add_argument("--to", required=True)
    move.add_argument("--path", help="the project's root, when the Executive Assistant transfers from elsewhere")
    for flag, what in (("--authorized-by", "host id of the user's message asking for the successor"),
                       ("--environment-id", "as the host reports it for the successor"),
                       ("--project-id", "as the host reports it for the successor")):
        move.add_argument(flag, help=f"{what}; the Executive Assistant must pass it")
    due = actions.add_parser("check", help="checkpoint when rotation is due; work continues either way")
    status = actions.add_parser("status", help="read-only standing rotation guidance for the current EA or Orchestrator")
    for action in (due, status):
        action.add_argument("--run-count", type=int, required=True, help="runCount from the host's thread read")
        action.add_argument("--plan-low", action="store_true", help="the thread's plan is running low")
    activity = status.add_mutually_exclusive_group(required=True)
    activity.add_argument("--busy", action="store_true", help="work in flight or quiet not verified")
    activity.add_argument("--quiet", action="store_true", help="no delegated run, landing or background command")
    due.add_argument("--summary", required=True, help="next action, pending decisions and deliveries")
    actions.add_parser("claim")
    actions.add_parser("resume").add_argument("id")
    parser.set_defaults(func=lambda args: command(args, locked, load, save))
