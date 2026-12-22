"""Register the Executive Assistant (EA) and the Orchestrators that report to it.

The EA lives in its own registry, `executives`, never in `coordinators`: it launches no Leads and lands
nothing, and Lead checks ask for an Orchestrator above the Lead, not for the chain root. One EA per ledger.
"""
from .conductor_registry import (
    EA, ROOT_MARK, Fail, bound_coordinator, current_t3_thread, is_stale, one_thread_token, registration, t3_tokens)
from .store import project_identity


def register_ea(data, session, stamp, replace=False):
    """Register or renew the calling thread as the EA. The user typed `/flowstate ea` in it."""
    token = current_t3_thread()
    if t3_tokens(session) != {token}:
        raise Fail(f"{token} can only register itself as the Executive Assistant", 2)
    registry = data.setdefault("executives", {})
    if token not in registry:
        if registration(data, token):
            raise Fail(f"{token} already holds or held another role; start the Executive Assistant in a fresh thread", 2)
        live = live_ea(data)
        if live and not replace:
            raise Fail(f"{live} is the live Executive Assistant; pass --replace only when the user retires it", 2)
        for other in list(registry):
            retire(data, other, token, stamp)
        registry[token] = {"role": EA, "root": ROOT_MARK, "registered": stamp,
                           "root_provenance": {"via": "/flowstate ea", "token": token}}
    registry[token].update(session=session, seen=stamp)
    return token


def retire(data, old, new, stamp):
    """Settle an earlier EA and point its Orchestrators at the new one. Their chains stay as they are."""
    data.setdefault("settled", {})[old] = dict(data["executives"].pop(old), settled=stamp, ea_successor=new)
    for entry in (data.get("coordinators") or {}).values():
        if entry.get("reports_to") == old:
            entry["reports_to"] = new


def live_ea(data):
    """The live EA's token, or None. Nothing a Lead or Orchestrator may already do waits on it."""
    return next((token for token, entry in (data.get("executives") or {}).items()
                 if not is_stale(entry.get("seen"))), None)


def report_to(data, orchestrator, ea):
    """Set who an Orchestrator reports to. Its root, chain and ticket grants are untouched."""
    if one_thread_token(ea, "--reports-to") not in (data.get("executives") or {}):
        raise Fail(f"{ea} is not a registered Executive Assistant", 2)
    data["coordinators"][orchestrator]["reports_to"] = ea


def scope_project(entry):
    """The project a scope's registered folder is in, or None when that folder is gone or unknown."""
    try:
        return entry.get("project_binding") or (project_identity(entry["path"]) if entry.get("path") else None)
    except Fail:
        return None


def live_orchestrator(data, project, but=None):
    """The live Orchestrator bound to this project, other than `but`, or None."""
    return next((token for token, entry in (data.get("coordinators") or {}).items()
                 if token != but and entry.get("project_binding") == project and not is_stale(entry.get("seen"))), None)


def require_vacant_project(data, orchestrator, project):
    """A project has one live Orchestrator, also when an earlier one comes back and renews."""
    if project and (other := live_orchestrator(data, project, orchestrator)):
        raise Fail(f"{other} is the live Orchestrator of project {project}; rotate it or let it go stale first", 2)


def bind_project(data, orchestrator, project):
    """Fix an Orchestrator to one project, along with the scopes already bound to it."""
    entry = data["coordinators"][orchestrator]
    require_vacant_project(data, orchestrator, project)
    held = [key for key in data["conductors"] if bound_coordinator(data, key, allow_unbound=False) == orchestrator]
    for scope in held:
        found = scope_project(data["conductors"][scope])
        if found not in (None, project):
            raise Fail(f"{scope} reports to {orchestrator} but belongs to project {found}; bind it to that "
                       "project's Orchestrator first", 2)
        if found:
            data["conductors"][scope]["project_binding"] = found
    if entry.get("project_binding") not in (None, project):
        raise Fail(f"{orchestrator} is bound to project {entry['project_binding']}, not {project}", 2)
    entry["project_binding"] = project


def register(sub, locked, load, save, now):
    def run_ea(args):
        with locked():
            data = load()
            token = register_ea(data, args.session, now(), args.replace)
            save(data)
        print(f"ea {token}")

    parser = sub.add_parser("ea", help="register or renew the thread the user typed /flowstate ea in")
    parser.add_argument("--session", required=True, help='"<name> t3:<this thread id>"')
    parser.add_argument("--replace", action="store_true", help="retire a live EA; only when the user asked")
    parser.set_defaults(func=run_ea)
