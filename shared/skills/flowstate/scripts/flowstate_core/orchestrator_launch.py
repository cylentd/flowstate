"""The Executive Assistant (EA) starts or adopts a project's Orchestrator.

`prepare` records the user message that asked for the thread and gives one launch request ID per project,
so a retry never makes a second thread. `register` accepts the new thread only with the environment and
project IDs the portfolio holds. `receipt` lets that thread prove its own registration, since the host
shows an agent, not the user, as its creator.
"""
import json
import sys
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5

from . import orchestrator_replace, wake_binding
from .authority import EA, bind_message, identify, require_role
from .conductor_registry import (
    ORCHESTRATOR, Fail, bind_scope, bound_coordinator, current_t3_thread, is_coordinator, is_stale, one_thread_token,
    registration, settle_lines)
from .constants import EXIT_INVALID_ITEM
from .coordinator_rotation import resume, verified_launch
from .executive import bind_project, live_orchestrator, report_to, scope_project
from .portfolio import find, require_own_store
from .store import project_identity

PREPARED, REGISTERED = "prepared", "registered"


def require_vacant(data, project, but=None):
    """One live Orchestrator per project. One from before projects shows only through the scopes it holds."""
    live = live_orchestrator(data, project, but)
    for scope, entry in data["conductors"].items():
        owner = bound_coordinator(data, scope, allow_unbound=False)
        if not live and owner not in (None, but) and scope_project(entry) == project:
            live = None if is_stale(data["coordinators"][owner].get("seen")) else owner
    if live:
        raise Fail(f"{live} is this project's live Orchestrator; keep it with `launch-orchestrator adopt --orchestrator "
                   f"{live}`, or rotate it", EXIT_INVALID_ITEM)


def prepare(data, entry, project, caller, message, stamp):
    """The launch row for this project: the open one when there is one, else a new one for this message."""
    if not message.strip():
        raise Fail("--authorized-by needs the host id of the user's message asking for this thread", EXIT_INVALID_ITEM)
    rows = data.setdefault("orchestrator_launches", {})
    host = {"environment_id": entry["environmentId"], "project_id": entry["projectId"]}
    key = str(uuid5(NAMESPACE_URL, f"flowstate:orchestrator-launch:{project}:{sorted(host.values())}:{message.strip()}"))
    known = rows.get(key)
    if known and known["status"] == REGISTERED:
        if known["new"] in data["coordinators"]:
            return known, False
        raise Fail(f"message {message.strip()} already authorized {known['new']}, now retired; ask the user again",
                   EXIT_INVALID_ITEM)
    require_vacant(data, project)
    same = {"project": project, "status": PREPARED, **host}
    for row in rows.values():
        if "replaces" not in row and all(row[field] == value for field, value in same.items()):
            return row, False
    bind_message(data, message, f"starting an Orchestrator for {entry['name']}", False)
    rows[key] = {"id": key, "launch_request_id": f"orchestrator-launch-{key}", "status": PREPARED, "project": project,
                 "title": f"Orchestrator · {entry['name']}", "root": entry["root"], "authorized_by": message.strip(),
                 **host, "by": caller.token, "created": stamp}
    return rows[key], True


def register_thread(data, row, caller, args, stamp):
    """Give the launched thread the Orchestrator role under the EA. Repeating it changes nothing."""
    token = one_thread_token(args.to.strip(), "--to")
    for field in ("environment_id", "project_id"):
        if getattr(args, field) != row[field]:
            raise Fail(f"{token} runs in {field} {getattr(args, field)}, not {row[field]}; do not use that thread",
                       EXIT_INVALID_ITEM)
    if row["status"] == REGISTERED:
        if row["new"] != token:
            raise Fail(f"launch {row['id']} already registered {row['new']}", EXIT_INVALID_ITEM)
        return False
    old = row.get("replaces")
    if old:
        orchestrator_replace.require_preparer(row, caller)
        orchestrator_replace.usable(data, row["id"], row["project"])
    if registration(data, token):
        raise Fail(f"{token} already holds or held a role; launch a fresh thread", EXIT_INVALID_ITEM)
    require_vacant(data, row["project"], but=old)
    data.setdefault("coordinators", {})[token] = {
        "session": token, "seen": stamp, "registered": stamp, "role": ORCHESTRATOR, "predecessor": caller.token,
        "reports_to": caller.token, "project_binding": row["project"],
        "root_provenance": {"via": "/flowstate ea", "token": caller.token, "message": row["authorized_by"]}}
    if old:
        orchestrator_replace.retire(data, row, token, stamp)
    else:
        take_over(data, row["project"], token, stamp)
    row.update(status=REGISTERED, new=token, registered=stamp,
               send_request_id=f"orchestrator-start-{row['id']}")
    return True


def take_over(data, project, token, stamp):
    """Move every scope of the project here, and settle its stale Orchestrators as this one's
    predecessors, so ticket grants they made stay valid."""
    for scope, entry in data["conductors"].items():
        if scope_project(entry) == project:
            bind_scope(data, scope, token)
    for old, entry in list(data["coordinators"].items()):
        if old != token and entry.get("project_binding") == project:
            data.setdefault("settled", {})[old] = dict(data["coordinators"].pop(old), settled=stamp,
                                                       coordinator_successor=token)


def adopt(data, project, caller, token):
    """Put an Orchestrator the user already runs under the EA. Its root, chain and tickets stay its own."""
    if not is_coordinator(data, token) or token in (data.get("settled") or {}):
        raise Fail(f"{token} is not a current Orchestrator", EXIT_INVALID_ITEM)
    require_vacant(data, project, but=token)
    bind_project(data, token, project)
    report_to(data, token, caller.token)
    return {"orchestrator": token, "project": project, "reports_to": caller.token}


def receipt(data, project, token):
    """The launch that made the calling thread this project's Orchestrator."""
    for row in (data.get("orchestrator_launches") or {}).values():
        if row.get("new") == token and row["project"] == project and is_coordinator(data, token):
            return row
    for row in (data.get("coordinator_rotations") or {}).values():
        if row.get("new") == token and row["project"] == project and verified_launch(data, row):
            return resume(data, row, token, datetime.now(timezone.utc))
    raise Fail(f"{token} has no launch-orchestrator receipt for {project}", EXIT_INVALID_ITEM)


def change(data, args, stamp):
    """(printed result, whether the ledger changed) for the actions only a live EA may run."""
    caller = identify(data)
    require_role(caller, (EA,), "launch or adopt an Orchestrator")
    if args.action == "register":
        row = (data.get("orchestrator_launches") or {}).get(args.id)
        if row is None:
            raise Fail(f"no prepared launch {args.id} in this ledger", EXIT_INVALID_ITEM)
        current = find(row["root"])
        require_own_store(current)
        if (project_identity(current["root"]), current["environmentId"], current["projectId"]) != (
                row["project"], row["environment_id"], row["project_id"]):
            raise Fail("portfolio changed since preparation; prepare a new launch", EXIT_INVALID_ITEM)
        return row, register_thread(data, row, caller, args, stamp)
    entry = find(args.path)
    require_own_store(entry)
    project = project_identity(entry["root"])
    if args.action == "adopt":
        return adopt(data, project, caller, one_thread_token(args.orchestrator, "--orchestrator")), True
    if args.replace:
        return orchestrator_replace.prepare(data, entry, project, caller, args.replace, stamp)
    return prepare(data, entry, project, caller, args.authorized_by, stamp)


def missing_wake(token):
    return wake_binding.lines(wake_binding.orchestrator_key(token), token)


def entry_check(data, project, token, without_wake):
    """The receipt, refused while the calling Orchestrator has no usable wake: only it can bind one."""
    row = receipt(data, project, token)
    missing = missing_wake(token)
    if missing and not without_wake:
        raise Fail(f"{missing[0]}; then run receipt again, or pass --without-wake if T3 gives no webhook URL",
                   EXIT_INVALID_ITEM)
    return dict(row, wake="not bound") if missing else row


def register(sub, locked, load, save, now):
    def run_change(args):
        with locked():
            data = load()
            result, changed = change(data, args, now())
            if changed:
                save(data)
        print(json.dumps(result))
        if args.action == "register":  # the new thread cannot be bound from here; its receipt enforces it
            settle = settle_lines(data, result.get("replaces", ""))
            for line in settle + missing_wake(result["new"]):
                print(line, file=sys.stderr)

    parser = sub.add_parser("launch-orchestrator", help="the Executive Assistant starts or adopts a project's Orchestrator")
    actions = parser.add_subparsers(dest="action", required=True)
    first = actions.add_parser("prepare", help="get the launch request for one portfolio project")
    first.add_argument("--path", required=True, help="the project's root")
    why = first.add_mutually_exclusive_group(required=True)
    why.add_argument("--authorized-by", metavar="MESSAGE", help="host id of the user's message")
    why.add_argument("--replace", metavar="APPROVAL", help="the id the user's replace-orchestrator printed")
    first.set_defaults(func=run_change)
    second = actions.add_parser("register", help="register the thread the host launched")
    second.add_argument("id")
    second.add_argument("--to", required=True, help="t3:<new thread id>")
    second.add_argument("--environment-id", required=True, help="as the host reports it for the new thread")
    second.add_argument("--project-id", required=True, help="as the host reports it for the new thread")
    second.set_defaults(func=run_change)
    kept = actions.add_parser("adopt", help="put an Orchestrator the user already runs under the Executive Assistant")
    kept.add_argument("--orchestrator", required=True, help="t3:<thread id>")
    kept.add_argument("--path", required=True, help="the project's root")
    kept.set_defaults(func=run_change)
    proof = actions.add_parser("receipt", help="the calling thread's own launch, for its entry check")
    proof.add_argument("--without-wake", action="store_true", help="only when T3 gives no webhook URL")
    proof.set_defaults(func=lambda args: print(json.dumps(
        entry_check(load(), project_identity(), current_t3_thread(), args.without_wake))))
