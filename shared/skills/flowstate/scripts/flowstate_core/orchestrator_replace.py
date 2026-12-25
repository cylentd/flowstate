"""The user replaces a project's live Orchestrator from their own terminal (#2123).

`replace-orchestrator` runs only from a caller with no agent thread, the check `answer --via terminal`
uses. It records one approval naming the exact Orchestrator and project. The Executive Assistant spends
it on one `launch-orchestrator prepare --replace`, and `register` moves the Orchestrator's routes to the
verified new thread. That thread starts its own chain under the EA. The old one is settled with it as
`coordinator_successor`, so the ticket grants it made stay valid. Asks, holds and deliveries live on
items and scopes, so they stay.
"""
import json
from uuid import uuid4

from .authority import LOCAL, identify, refuse
from .conductor_registry import (
    WITHHELD, Fail, bound_coordinator, coordinator_successor, is_coordinator, is_stale, one_thread_token)
from .constants import EXIT_INVALID_ITEM
from .coordinator_rotation import move_routes
from .executive import scope_project
from .ledger_compact import CLOSED_ITEM_STATES
from .portfolio import find, require_own_store
from .scope_keys import canon
from .store import project_identity

ROWS = "orchestrator_replacements"
APPROVED, PREPARED, REPLACED, SUPERSEDED = "approved", "prepared", "replaced", "superseded"


def reject(message):
    raise Fail(message, EXIT_INVALID_ITEM)


def routed(data, scope, token):
    """True when the scope names this Orchestrator, also when their projects disagree."""
    entry = data["conductors"][scope]
    bound = (data.get("coordinator_bindings") or {}).get(scope, entry.get("coordinator"))
    return token in (bound, entry.get("reports_to"))


def identities(entry):
    """Every project a scope's registration points at: the stored binding and the folder's repository."""
    try:
        folder = project_identity(entry["path"]) if entry.get("path") else None
    except Fail:
        folder = None
    return {entry.get("project_binding"), folder} - {None}


def leads_to(data, root, token):
    """Whether a grant's rotation chain ends at this live Orchestrator. A broken or retired
    chain ends elsewhere, so it is not this Orchestrator's to carry."""
    try:
        return coordinator_successor(data, root) == token
    except Fail:
        return False


def granted_scopes(data, token):
    """Scopes of the open tickets whose authority this Orchestrator holds."""
    return {item["repo"] for item in data["items"] if item.get("authority")
            and item["state"] not in CLOSED_ITEM_STATES
            and leads_to(data, item["authority"]["root"], token)}


def held_projects(data, token):
    """Every project this Orchestrator holds through its binding, its scopes and its ticket grants."""
    held = {data["coordinators"][token].get("project_binding")} - {None}
    for scope, entry in data["conductors"].items():
        if routed(data, scope, token):
            if not (found := identities(entry)):
                reject(f"cannot tell which project {scope} of {token} belongs to; register its folder again")
            held |= found
    for scope in granted_scopes(data, token):
        if not (found := identities(data["conductors"].get(canon(data, scope)) or {})):
            reject(f"cannot tell which project the open ticket in {scope} belongs to; register its folder")
        held |= found
    return held


def live_holders(data, project):
    """Each live Orchestrator of this project, by its binding or by a scope it holds."""
    registry = data.get("coordinators") or {}
    holders = {token for token, entry in registry.items() if entry.get("project_binding") == project}
    holders |= {bound_coordinator(data, scope, allow_unbound=False)
                for scope, entry in data["conductors"].items() if scope_project(entry) == project}
    return {token for token in holders - {None} if not is_stale(registry[token].get("seen"))}


def require_target(data, project, token):
    """The named thread is this project's one live Orchestrator and holds no other project."""
    current = is_coordinator(data, token) and token not in (data.get("settled") or {})
    holders = live_holders(data, project) if current else set()
    if token not in holders:
        reject(f"{token} is not this project's live Orchestrator; name the one `portfolio` shows")
    if len(held := held_projects(data, token)) > 1:
        reject(f"{token} holds more than one project ({', '.join(sorted(held))}); move the others first")
    if holders != {token}:
        reject(f"{token} is not the only live Orchestrator of this project: {', '.join(sorted(holders))}")


def approve(data, entry, project, token, stamp):
    """Record the user's approval. An earlier unspent one for the project can no longer launch."""
    require_target(data, project, token)
    rows = data.setdefault(ROWS, {})
    for row in rows.values():
        if row["project"] == project and row["status"] != REPLACED:
            row["status"] = SUPERSEDED
    key = str(uuid4())
    rows[key] = {"id": key, "orchestrator": token, "project": project, "status": APPROVED, "approved": stamp,
                 "environment_id": entry["environmentId"], "project_id": entry["projectId"]}
    return rows[key]


def usable(data, key, project):
    """The approval, when it can still launch: known, this project's, unspent, fresh and still true."""
    row = (data.get(ROWS) or {}).get(key)
    if row is None:
        reject(f"no replacement approval {key} in this ledger")
    if row["project"] != project:
        reject(f"approval {key} is for another project ({row['project']})")
    if row["status"] == REPLACED:
        reject(f"approval {key} was already used")
    if row["status"] == SUPERSEDED:
        reject(f"approval {key} was superseded by a later one")
    if is_stale(row["approved"]):
        reject(f"approval {key} expired; the user runs replace-orchestrator again")
    require_target(data, project, row["orchestrator"])
    return row


def require_preparer(launch, caller):
    """Landing authority matches the successor's predecessor to the EA that prepared its launch."""
    if launch["by"] != caller.token:
        reject("another Executive Assistant prepared this launch; the user runs replace-orchestrator again")


def prepare(data, entry, project, caller, key, stamp):
    """(launch row for this approval, whether it is new). A retry returns the same row."""
    approval = usable(data, key, project)
    if (approval["environment_id"], approval["project_id"]) != (entry["environmentId"], entry["projectId"]):
        reject("portfolio changed since the approval; the user runs replace-orchestrator again")
    rows = data.setdefault("orchestrator_launches", {})
    if approval["status"] == PREPARED:
        require_preparer(rows[key], caller)
        return rows[key], False
    approval["status"] = PREPARED
    rows[key] = {"id": key, "launch_request_id": f"orchestrator-launch-{key}", "status": "prepared",
                 "project": project, "title": f"Orchestrator · {entry['name']}", "root": entry["root"],
                 "authorized_by": f"replace-orchestrator:{key}", "environment_id": entry["environmentId"],
                 "project_id": entry["projectId"], "by": caller.token, "created": stamp,
                 "replaces": approval["orchestrator"]}
    return rows[key], True


def retire(data, row, successor, stamp):
    """Move the replaced Orchestrator's routes and settle it. A scope that named no project keeps
    naming none: replacing its Orchestrator grants its Lead nothing."""
    old = row["replaces"]
    for scope, entry in data["conductors"].items():
        if routed(data, scope, old) and not entry.get("project_binding"):
            entry[WITHHELD] = True
    move_routes(data, old, successor)
    data.setdefault("settled", {})[old] = dict(data["coordinators"].pop(old), settled=stamp,
                                               coordinator_successor=successor, replaced_by_approval=row["id"])
    for rotation in (data.get("coordinator_rotations") or {}).values():
        if rotation["old"] == old and rotation["status"] == "prepared":
            rotation["status"] = SUPERSEDED
    data[ROWS][row["id"]]["status"] = REPLACED


def register(sub, locked, load, save, now):
    def run(args):
        with locked():
            data = load()
            if identify(data).role != LOCAL:
                refuse("only the user replaces an Orchestrator, typing replace-orchestrator in their own terminal")
            entry = find(args.path)
            require_own_store(entry)
            token = one_thread_token(args.orchestrator, "orchestrator")
            row = approve(data, entry, project_identity(entry["root"]), token, now())
            save(data)
        print(json.dumps(row))

    parser = sub.add_parser("replace-orchestrator",
                            help="the user, in their own terminal, approves replacing a live Orchestrator")
    parser.add_argument("orchestrator", help="t3:<the live Orchestrator's thread id>")
    parser.add_argument("--path", default=".", help="the project's root (default: this folder)")
    parser.set_defaults(func=run)
