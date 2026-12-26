"""Register the Executive Assistant (EA) and the Orchestrators that report to it.

The EA lives in its own registry, `executives`, never in `coordinators`: it launches no Leads and lands
nothing, and Lead checks ask for an Orchestrator above the Lead, not for the chain root. One EA per ledger.
"""
import contextlib
import json
import os
from uuid import NAMESPACE_URL, uuid5

from .authority import bind_message, identify, refuse, require_role
from .conductor_registry import (
    EA, ROOT_MARK, WITHHELD, Fail, bound_coordinator, current_t3_thread, is_stale, one_thread_token, registration,
    t3_tokens)
from .constants import EXIT_INVALID_ITEM, STANDING_ROTATION
from .remote_attempt import launched
from .store import project_identity

PREPARED, REGISTERED, SUPERSEDED = "prepared", "registered", "superseded"


def _claimable_ea_launch(ledgers, sender, msg, token):
    """The launch `sender` prepared for this message, or None. The first successor to enter holds it: its row then
    names that thread, and every mapped store refuses a different successor of `sender`."""
    rows = [row for ledger in ledgers for row in (ledger.get("ea_launches") or {}).values()
            if row.get("predecessor") == sender]
    for row in rows:
        if row.get("status") == REGISTERED and row.get("new") != token:
            refuse(f"{row['new']} already holds the Executive Assistant succession from {sender}")
    return next((row for row in rows if row.get("authorized_by") == msg
                 and (row.get("status") == PREPARED or row.get("new") == token)), None)


def _portfolio_stores(here):
    """Distinct mapped portfolio store folders plus `here`, sorted for deadlock-free locking.

    A store that cannot be checked refuses the preparation: it may already hold an open successor."""
    from . import portfolio

    stores = {os.path.normcase(str(here)): here}
    for project in portfolio.read():
        if os.path.isdir(project["root"]):  # A removed folder matches nothing and holds no ledger.
            folder = portfolio.ledger_store(project).resolve()
            stores.setdefault(os.path.normcase(str(folder)), folder)
    return [stores[key] for key in sorted(stores)]


@contextlib.contextmanager
def _portfolio_locked():
    """Lock every mapped portfolio ledger in one order, and yield the other stores' (path, ledger) pairs."""
    from . import ledger_io
    from .store import store_dir

    here = store_dir(create=True).resolve()
    stores = [folder for folder in _portfolio_stores(here)
              if folder == here or ledger_io.ledger_path(folder).exists()]
    with contextlib.ExitStack() as stack:
        for folder in stores:
            stack.enter_context(ledger_io.locked(folder))
        paths = [ledger_io.ledger_path(folder) for folder in stores if folder != here]
        yield [(path, ledger_io.load(path)) for path in paths]


def prepare_ea_launch(data, entry, caller, message, stamp, peers=()):
    """Prepare one idle EA successor launch for this Owner message, or return the same open one."""
    msg = (message or "").strip()
    if not msg:
        raise Fail("--authorized-by needs the host id of the user's message asking for this thread", EXIT_INVALID_ITEM)
    host = {"environment_id": entry["environmentId"], "project_id": entry["projectId"]}
    matching, open_rows = None, []
    for ledger in (data, *(peer for _, peer in peers)):
        for row in (ledger.get("ea_launches") or {}).values():
            spent = msg != STANDING_ROTATION and row.get("authorized_by") == msg  # One Owner message, one successor.
            if row.get("status") == REGISTERED and spent:
                raise Fail(f"message {msg} already authorized EA successor {row['new']}; ask the user again",
                           EXIT_INVALID_ITEM)
            if row.get("status") == SUPERSEDED and spent:
                raise Fail(f"message {msg} was already used for superseded EA successor launch {row['id']}; "
                           "ask the user again", EXIT_INVALID_ITEM)
            if row.get("status") == REGISTERED and row.get("predecessor") == caller.token:
                raise Fail(f"{row['new']} already holds the succession from {caller.token}; it finishes its own entry",
                           EXIT_INVALID_ITEM)
            if row.get("status") == PREPARED and row.get("predecessor") == caller.token:
                if (ledger is data and row.get("authorized_by") == msg
                        and (row["environment_id"], row["project_id"]) == (host["environment_id"], host["project_id"])):
                    matching = row
                elif row.get("authorized_by") == msg:
                    raise Fail(f"an EA successor launch ({row['id']}) is already prepared; finish it before preparing another",
                               EXIT_INVALID_ITEM)
                else:
                    open_rows.append((ledger, row))
    if matching is not None:
        changed_peers = []
        for ledger, row in open_rows:
            row["status"] = SUPERSEDED
            if ledger is not data:
                changed_peers.append(ledger)
        return matching, False, changed_peers
    key = str(uuid5(NAMESPACE_URL, f"flowstate:ea-launch:{caller.token}:{sorted(host.values())}:{msg}"))
    bind_message(data, msg, f"launching an EA successor from {caller.token}", True, rotation=True,
                 predecessor=caller.token, launch=key)
    changed_peers = []
    for ledger, row in open_rows:
        row["status"] = SUPERSEDED
        if ledger is not data:
            changed_peers.append(ledger)
    rows = data.setdefault("ea_launches", {})
    rows[key] = {"id": key, "launch_request_id": f"ea-launch-{key}", "status": PREPARED, "predecessor": caller.token,
                 "title": "Executive Assistant", "root": entry["root"], "authorized_by": msg, **host, "created": stamp}
    return rows[key], True, changed_peers


def successor_provenance(data, token, replace, sender, message, peers=()):
    """Check the ledger half of the successor's host-verified evidence under the write lock."""
    from .portfolio import find, require_own_store

    msg = (message or "").strip()
    if not (replace and sender and msg):
        raise Fail("verified successor entry requires --replace, --from-ea and --authorized-by", 2)
    require_own_store(find("."))
    if sender != live_ea(data) or sender == token:
        raise Fail("the successor sender must be the live mapped EA", 2)
    prepared = _claimable_ea_launch((data, *(peer for _, peer in peers)), sender, msg, token)
    if msg == STANDING_ROTATION and prepared is None:
        refuse(f"no prepared EA successor launch from {sender}; the standing authorization only enters a rotation")
    uses = (data.get("owner_messages") or {}).get(msg) or []
    bound = next((u for u in uses if prepared and u.get("launch") == prepared["id"]), None)
    if bound is not None:
        bound.update({"for": f"replacing the EA with {token}", "hard": True, "predecessor": sender, "successor": token})
    else:
        bind_message(data, msg, f"replacing the EA with {token}", True, rotation=True,
                     predecessor=sender, successor=token)
    return {"via": "EA successor", "token": token, "from": sender, "message": msg}, prepared


def register_ea(data, session, stamp, replace=False, *, sender=None, message=None, peers=()):
    """Register or renew the calling thread after the T3 adapter verifies entry."""
    token = current_t3_thread()
    if t3_tokens(session) != {token}:
        raise Fail(f"{token} can only register itself as the Executive Assistant", 2)
    registry = data.setdefault("executives", {})
    provenance, prepared = {"via": "/flowstate ea", "token": token}, None
    if sender is not None or message is not None:
        provenance, prepared = successor_provenance(data, token, replace, sender, message, peers)
    elif token not in registry and launched(token.removeprefix("t3:")):
        raise Fail("an agent launch requires verified successor entry", 2)
    if token not in registry:
        if registration(data, token):
            raise Fail(f"{token} already holds or held another role; start the Executive Assistant in a fresh thread", 2)
        live = live_ea(data)
        if live and not replace:
            raise Fail(f"{live} is the live Executive Assistant; pass --replace only when the user retires it", 2)
        if prepared is not None and prepared["status"] == PREPARED:
            prepared.update(status=REGISTERED, new=token, registered=stamp)
        for other in list(registry):
            retire(data, other, token, stamp)
        registry[token] = {"role": EA, "root": ROOT_MARK, "registered": stamp, "root_provenance": provenance}
    registry[token].update(session=session, seen=stamp)
    return token


def retire(data, old, new, stamp):
    """Settle an earlier EA and point its Orchestrators at the new one. Their chains stay as they are."""
    data.setdefault("settled", {})[old] = dict(data["executives"].pop(old), settled=stamp, ea_successor=new)
    for entry in (data.get("coordinators") or {}).values():
        if entry.get("reports_to") == old:
            entry["reports_to"] = new
    for row in (data.get("ea_launches") or {}).values():
        if row.get("predecessor") == old and row.get("status") == PREPARED:
            row["status"] = SUPERSEDED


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
        if found and not data["conductors"][scope].get(WITHHELD):
            data["conductors"][scope]["project_binding"] = found
    if entry.get("project_binding") not in (None, project):
        raise Fail(f"{orchestrator} is bound to project {entry['project_binding']}, not {project}", 2)
    entry["project_binding"] = project


def register(sub, locked, load, save, now):
    def run_ea(args):
        from . import ledger_io

        entering = args.from_ea is not None or args.authorized_by is not None
        with _portfolio_locked() if entering else locked() as held:
            data, peers = load(), held if entering else []
            before = [json.dumps(peer.get("ea_launches")) for _, peer in peers]
            token = register_ea(data, args.session, now(), args.replace,
                                sender=args.from_ea, message=args.authorized_by, peers=peers)
            for (path, peer), was in zip(peers, before):
                if json.dumps(peer.get("ea_launches")) != was:  # This successor claimed another store's launch.
                    ledger_io.save(peer, path)
            save(data)
        print(f"ea {token}")

    def run_launch_ea(args):
        from . import ledger_io
        from .portfolio import find, require_own_store

        with _portfolio_locked() as peers:
            data = load()
            caller = identify(data)
            require_role(caller, (EA,), "launch an Executive Assistant successor")
            entry = find(args.path)
            require_own_store(entry)
            row, changed, changed_peers = prepare_ea_launch(data, entry, caller, args.authorized_by, now(), peers)
            for path, peer in peers:
                if any(peer is item for item in changed_peers):
                    ledger_io.save(peer, path)
            if changed:
                save(data)
        print(json.dumps(row))

    parser = sub.add_parser("ea", help="register or renew a verified Executive Assistant thread")
    parser.add_argument("--session", required=True, help='"<name> t3:<this thread id>"')
    parser.add_argument("--replace", action="store_true", help="retire a live EA; only when the user asked")
    parser.add_argument("--from-ea", help="live predecessor token verified in the T3 successor handoff")
    parser.add_argument("--authorized-by", help="host message ID of the verified direct Owner successor request")
    parser.set_defaults(func=run_ea)

    launch = sub.add_parser("launch-ea", help="the live Executive Assistant prepares one successor thread launch")
    actions = launch.add_subparsers(dest="action", required=True)
    prep = actions.add_parser("prepare", help="prepare one idle successor launch for Owner's direct request")
    prep.add_argument("--authorized-by", required=True, metavar="MESSAGE", help="host id of the user's message")
    prep.add_argument("--path", default=".", help="a mapped project's root (default: this folder)")
    prep.set_defaults(func=run_launch_ea)
