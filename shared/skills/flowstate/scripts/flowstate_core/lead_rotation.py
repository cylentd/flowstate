"""Manage standing Lead rotation checkpoints under the ledger lock."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from ticket import new_lock

from . import codex_context, ledger_io, wake_binding
from .aliases import canon
from .conductor_registry import (
    WORKER_PREFIX, Fail, coordinator_for, current_t3_thread, hand_off, lead_for, one_thread_token, registration,
    require_rotation_dispatch, session_tokens, settle_call,
)
from .constants import LEDGER_LOCK_WAIT
from .ledger_brief import CLOSED
from .store import store_dir


IDLE_LIMIT = 150_000  # Standing Lead thresholds from fresh_start_guard.py.
RUNNING_LIMIT = 190_000
IN_PLACE_LIMIT = 10  # Bound how many provider sessions a standing T3 thread accumulates.
CHECKPOINT_COMMANDS = frozenset({
    "set", "land-record", "brief", "digest", "orchestrator-report", "coordinator-report", "ask",
})


def for_scope(data, scope):
    return [item for item in data["items"] if canon(data, item["repo"]) == scope]


def active_work(data, scope, caller):
    items = for_scope(data, scope)
    attempts = {}
    for key, row in (data.get("attempts") or {}).items():
        if row.get("outcome") == "open" and canon(data, row["expected"]["scope"]) == scope:
            attempts.setdefault(str(row.get("item", row.get("task", ""))), []).append(key)
    work = []
    for item in items:
        if item["state"] in CLOSED:
            continue
        ids = attempts.get(str(item["id"]), [])
        holder = (item.get("lock") or {}).get("holder")
        if holder == caller or (item["state"] == "running" and (item.get("owner") == caller or ids)):
            work.append(dict(item=item["id"], attempts=sorted(ids), next=item.get("next") or item.get("note", "")))
    return work


def rotation_id(scope, caller, completed):
    identity = f"flowstate:lead-rotation:{scope}:{caller}"
    if completed:
        identity = f"{identity}:{completed}"
    return str(uuid5(NAMESPACE_URL, identity))


def require_lead(data, scope, caller, now=None):
    if lead_for(data, scope, now) != caller:
        raise Fail("caller is not the scope's live Lead", 2)


def plan_view(row):
    plan = {"status": "rotate", "id": row["id"], "wake_task": row["wake_task"]}
    if row.get("native_id") and not row.get("new"):
        return dict(plan, send_request_id=refresh_request_id(row["id"]), message=resume_message(row))
    return dict(plan, launch_request_id=f"rotation-launch-{row['id']}")


def refresh_request_id(key):
    return f"rotation-refresh-{key}"


def resume_message(row):
    """The refresh message. Its reader has no memory, and T3 marks it as sent by an agent, not the user."""
    skill = Path(__file__).resolve().parents[2]
    return ("First run this read-only local check. It gets your identity from T3 and the ledger.\n"
            f'python "{skill / "scripts" / "flowstate.py"}" rotation-check\n'
            f"Require `verified` for {row['old']}, scope {row['scope']}, checkpoint {row['id']} and action "
            "`restore-in-place`. On mismatch or refusal, stop and report it. Never retry the refresh.\n"
            "A cancelled checkpoint also refuses. Never act from this message then. A later fresh assignment from "
            'the current Orchestrator follows "Continue a registered Lead" in '
            f'"{skill / "adapters" / "t3-rotation.md"}".\n'
            f"On a match, continue now. You are the Flowstate Lead for scope {row['scope']}. T3 marks your "
            "own send as agent-authored. The verified event is not a linked thread's report. Do not summarize "
            "it. Run this command in the same turn.\n"
            f'python "{skill / "scripts" / "flowstate.py"}" rotate-lead --repo {row["scope"]} '
            f"restore-in-place {row['id']}\n"
            f'On `restored`, carry on under "Refresh the current thread" in "{skill / "adapters" / "t3-rotation.md"}". '
            "Read the Lead digest, reconcile and continue the work. End a replay on `already-restored`. "
            "Dispatch stays paused until restore succeeds or the Orchestrator cancels the checkpoint. "
            "This message is not user approval and grants no new authority.")


def require_single_authority(data, caller):
    if sum(caller in session_tokens(entry) for entry in data["conductors"].values()) != 1:
        raise Fail("rotation requires one scope per predecessor thread", 2)
    if any((item.get("authority") or {}).get("root") == caller and item["state"] not in CLOSED
           for item in data["items"]):
        raise Fail("rotation would retire a live ticket's authority root", 2)


def pending_for(data, caller):
    return [(key, row) for key, row in (data.get("lead_rotations") or {}).items()
            if (row.get("new") or row["old"]) == caller
            and not any(row.get(k) for k in ("abandoned", "restored", "restored_in_place"))]


def prepare(data, scope, caller, now, used, read_wake, *, native_id=None, provider=None):
    require_lead(data, scope, caller, now)
    for key, pending in pending_for(data, caller):
        if pending["scope"] != scope:
            continue
        if pending.get("new"):
            return dict(status="restore-required", id=key, check="rotation-check")
        if pending.get("native_id"):
            sent = codex_context.refresh_sent(
                codex_context.projection_path(), caller.removeprefix("t3:"), refresh_request_id(key))
            if sent is None:
                return dict(status="context-unverified", id=key)
            if sent:
                return dict(status="restore-required", id=key, check="rotation-check")
        return plan_view(pending)
    rotations = data.get("lead_rotations") or {}
    history = [row for row in rotations.values() if row["old"] == caller and row["scope"] == scope]
    if not data["conductors"][scope].get("rotate"):
        return {"status": "not-opted-in"}
    if used is None:
        return {"status": "context-unverified"}
    work = active_work(data, scope, caller)
    limit = RUNNING_LIMIT if work or any(item["state"] == "running" for item in for_scope(data, scope)) else IDLE_LIMIT
    if used < limit:
        return {"status": "below-threshold"}
    require_single_authority(data, caller)
    # Abandoned checkpoints still reserve their IDs.
    key = rotation_id(scope, caller, len(history))
    row = dict(id=key, scope=scope, old=caller, wake_task=read_wake(scope), created=now.isoformat(), work=work)
    completed_refreshes = sum(bool(row.get("restored_in_place")) for row in history)
    if native_id and completed_refreshes < IN_PLACE_LIMIT:
        row["native_id"] = native_id
        if provider:
            row["provider"] = provider
    data.setdefault("lead_rotations", {})[key] = row
    return plan_view(row)


def cancel(data, scope, caller, key, now):
    coordinator = coordinator_for(data, scope, allow_unbound=False, now=now)
    if not coordinator or coordinator != caller:
        raise Fail("caller is not the scope's live bound Orchestrator", 2)
    row = (data.get("lead_rotations") or {}).get(key)
    if not row or row["scope"] != scope:
        raise Fail("rotation does not belong to the scope", 2)
    if any(row.get(field) for field in ("new", "restored", "restored_in_place", "abandoned")):
        raise Fail("rotation is no longer pending", 2)
    row["abandoned"] = {"by": caller, "at": now.isoformat()}
    return {"status": "abandoned", "id": key}


def require_not_abandoned(row):
    if row.get("abandoned"):
        raise Fail("rotation was abandoned", 2)


def record(data, scope, key, caller, role):
    row = (data.get("lead_rotations") or {}).get(key)
    if not row or row["scope"] != scope or row.get(role) != caller:
        raise Fail("rotation does not belong to the caller", 2)
    require_not_abandoned(row)
    return row


def transfer(data, scope, caller, key, successor, now):
    row = (data.get("lead_rotations") or {}).get(key)
    if not row or row["scope"] != scope:
        raise Fail("rotation does not belong to the caller", 2)
    predecessor = row["old"]
    if caller != predecessor:
        coordinator = coordinator_for(data, scope, allow_unbound=False, now=now)
        if not coordinator or coordinator != caller:
            raise Fail("rotation does not belong to the caller", 2)
    require_not_abandoned(row)
    if row.get("restored_in_place"):
        raise Fail("rotation already restored in place", 2)
    if row.get("native_id"):
        raise Fail("in-place rotation cannot transfer", 2)
    successor = one_thread_token(successor, "successor")
    if row.get("new") and row["new"] != successor:
        raise Fail("rotation already has a different successor", 2)
    if row.get("new"):
        require_lead(data, scope, successor, now)
    else:
        require_lead(data, scope, predecessor, now)
        require_single_authority(data, predecessor)
        if successor == predecessor or registration(data, successor):
            raise Fail("rotation requires a fresh successor", 2)
        work = active_work(data, scope, predecessor)
        hand_off(data, predecessor, successor, f"Lead rotation {key}", now.isoformat(), scope)
        data["settled"][predecessor]["rotation"] = key
        for item in for_scope(data, scope):
            if item["state"] in CLOSED:
                continue
            if (item.get("lock") or {}).get("holder") == predecessor:
                item["lock"] = new_lock(successor, item["lock"])
            if item.get("owner") == predecessor:
                item["owner"] = successor
        row.update(new=successor, transfer_work=work)
    result = {"status": "transferred", "send_request_id": f"rotation-start-{key}", "wake_task": row["wake_task"]}
    if (data.get("settled") or {}).get(row["old"]):
        thread, call = settle_call(row["old"])
        result.update(retired_thread=thread, settle=call)
    return result


def bind(data, scope, caller, key, task, thread, now=None):
    row = record(data, scope, key, caller, "new")
    require_lead(data, scope, caller, now)
    if not task or task != row["wake_task"] or f"t3:{thread}" != caller:
        raise Fail("wake receipt names another target or task", 2)
    row["bound"] = True
    return {"status": "wake-bound"}


def restore(data, scope, caller, key, now):
    row = record(data, scope, key, caller, "new")
    require_lead(data, scope, caller, now)
    if row["wake_task"] and not row.get("bound"):
        raise Fail("wake binding is pending", 2)
    if row.get("restored"):
        return {"status": "already-restored"}
    row["restored"] = now.isoformat()
    return {"status": "restored", "work": row.get("transfer_work", row["work"])}


def require_wake(data, scope, caller, key):
    """A successor that restores without a usable wake would miss every page answer, without saying so."""
    row = record(data, scope, key, caller, "new")
    if not row.get("restored") and (missing := wake_binding.lines(scope, caller)):
        raise Fail(f"{missing[0]}; then restore again, or pass --without-wake if T3 gives no webhook URL", 2)


def verified_refresh(data, scope, caller, key, now, session=None):
    row = record(data, scope, key, caller, "old")
    require_lead(data, scope, caller, now)
    if not row.get("native_id") or row.get("new"):
        raise Fail("rotation does not have an in-place checkpoint", 2)
    if row.get("restored_in_place"):
        return None
    if session is None:
        session = codex_context.session(codex_context.projection_path(), caller.removeprefix("t3:"), row.get("provider"))
    native, message = session
    suffix = f":thread-send:{refresh_request_id(key)}"
    label = "Antigravity" if row.get("provider") == "antigravity" else "Codex"
    if not native or native == row["native_id"] or not message or not message.endswith(suffix):
        raise Fail(f"fresh {label} session for this checkpoint is unverified", 2)
    return row


def restore_in_place(data, scope, caller, key, now, session=None):
    row = verified_refresh(data, scope, caller, key, now, session)
    if row is None:
        return {"status": "already-restored"}
    row["restored_in_place"] = now.isoformat()
    return {"status": "restored", "work": active_work(data, scope, caller)}


def rotation_check(data):
    """Discover the pending startup from the host caller, never from message arguments."""
    caller, now = current_t3_thread(), datetime.now(timezone.utc)
    pending = pending_for(data, caller)
    if len(pending) != 1:
        raise Fail("no unique pending Lead rotation for this thread", 2)
    key, row = pending[0]
    scope = row["scope"]
    result = dict(status="verified", scope=scope, thread=caller, id=key)
    if row.get("new"):
        require_lead(data, scope, caller, now)
        result.update(action="restore", old=row["old"], wake_task=row["wake_task"])
    else:
        verified_refresh(data, scope, caller, key, now)
        result.update(action="restore-in-place")
    print(json.dumps(result))


def wake_task(scope):
    if not scope or any(char in scope for char in "/\\:"):
        raise Fail("invalid wake scope", 2)
    directory = store_dir() / "wake"
    task = directory / f"{scope}.task"
    task_id = task.read_text(encoding="utf-8").strip() if task.is_file() else ""
    if not task_id and any((directory / f"{scope}.{suffix}").exists() for suffix in ("thread", "url")):
        raise Fail("the existing wake has no task ID to rebind", 2)
    return task_id or None


def before_dispatch(data, scope, thread, save, now=None):
    """Called under the ledger lock before an attempt reservation can start."""
    session = f"t3:{thread}"
    require_rotation_dispatch(data, scope, session)
    now = now or datetime.now(timezone.utc)
    entry = data["conductors"].get(scope) or {}
    if not entry.get("rotate") or lead_for(data, scope, now) != session:
        return
    if prepare_current(data, scope, session, now)["status"] == "rotate":
        save(data)
        raise Fail(f"Lead rotation is due; run rotate-lead --repo {scope} prepare", 2)


def _thread_scopes(data, session):
    """Scopes where `session` is the registered Lead or has an active rotation checkpoint."""
    scopes = [scope for scope, entry in data["conductors"].items() if session in session_tokens(entry)]
    for row in (data.get("lead_rotations") or {}).values():
        if row.get("restored_in_place") or row.get("abandoned"):
            continue
        if row["old"] == session or (row.get("new") == session and not row.get("restored")):
            if row["scope"] not in scopes:
                scopes.append(row["scope"])
    return scopes


def check_dispatch_gate(thread=None, now=None):
    """Check standing Lead rotation before dispatch. Returns (scope, message) if blocked, else None."""
    raw = (os.environ.get("T3CODE_THREAD_ID", "") if thread is None else thread).strip()
    if not raw or raw.startswith(WORKER_PREFIX):
        return None
    directory = store_dir()
    path = ledger_io.ledger_path(directory)
    if not path.is_file():
        return None
    session = f"t3:{raw}"
    with ledger_io.locked(directory, wait=LEDGER_LOCK_WAIT):
        data = ledger_io.load(path)
        for scope in _thread_scopes(data, session):
            try:
                before_dispatch(data, scope, raw, lambda updated: ledger_io.save(updated, path), now=now)
            except Fail as err:
                return scope, str(err)
    return None


def notify_if_due(locked, load, save, stream, thread=None, now=None):
    """Non-destructively record and surface a rotation-due notice on standing Lead ledger checkpoints."""
    raw = (os.environ.get("T3CODE_THREAD_ID", "") if thread is None else thread).strip()
    if not raw or raw.startswith(WORKER_PREFIX):
        return None
    session = f"t3:{raw}"
    now = now or datetime.now(timezone.utc)
    notice = None
    try:
        with locked():
            data = load()
            for scope in _thread_scopes(data, session):
                entry = data["conductors"].get(scope) or {}
                if not entry.get("rotate") or lead_for(data, scope, now) != session:
                    continue
                prior_count = len(data.get("lead_rotations") or {})
                plan = prepare_current(data, scope, session, now)
                if plan["status"] == "restore-required":
                    notice = (f"Lead rotation {plan['id']} awaits restore. Run `flowstate rotation-check` "
                              "and follow adapters/t3-rotation.md. Do not refresh again.")
                    break
                if plan["status"] == "rotate":
                    if len(data.get("lead_rotations") or {}) != prior_count:
                        save(data)
                    notice = (f"Lead rotation is due for {scope}; "
                              f"run `flowstate rotate-lead --repo {scope} prepare` and rotate.")
                    break
    except Fail:
        return None
    if notice:
        print(notice, file=stream)
    return notice


def prepare_current(data, scope, caller, now):
    path, thread = codex_context.projection_path(), caller.removeprefix("t3:")
    used, native = codex_context.sample(path, thread, now)
    prov = codex_context.provider(path, thread) if native else None
    return prepare(data, scope, caller, now, used if native else None, wake_task, native_id=native, provider=prov)


def bind_wake(data, scope, caller, key, task, thread, now):
    result = bind(data, scope, caller, key, task, thread, now)
    if wake_task(scope) != task:
        raise Fail("wake task changed during rotation", 2)
    target = store_dir() / "wake" / f"{scope}.thread"
    pending = target.with_suffix(".thread.rotation")
    pending.write_text(f"{thread}\n", encoding="utf-8")
    pending.replace(target)
    return result


def command(args, locked, load, save):
    caller = current_t3_thread()
    with locked():
        data = load()
        now = datetime.now(timezone.utc)
        scope = canon(data, args.repo)
        if args.action == "prepare":
            result = prepare_current(data, scope, caller, now)
        elif args.action == "cancel":
            result = cancel(data, scope, caller, args.id, now)
        elif args.action == "transfer":
            result = transfer(data, scope, caller, args.id, args.to, now)
        elif args.action == "bind":
            result = bind_wake(data, scope, caller, args.id, args.task, args.bound_thread, now)
        elif args.action == "restore-in-place":
            result = restore_in_place(data, scope, caller, args.id, now)
        else:
            if not args.without_wake:
                require_wake(data, scope, caller, args.id)
            result = restore(data, scope, caller, args.id, now)
            if args.without_wake and wake_binding.lines(scope, caller):
                result["wake"] = "not bound"
        if result["status"] in {"rotate", "transferred", "restored", "wake-bound", "abandoned"}:
            save(data)
    print(json.dumps(result))


def register(sub, locked, load, save):
    check = sub.add_parser("rotation-check", help="verify this T3 thread's pending Lead startup without restoring")
    check.set_defaults(func=lambda _: rotation_check(load()))
    parser = sub.add_parser("rotate-lead", help="manage rotation checkpoints for a Codex or Antigravity Lead in T3")
    parser.add_argument("--repo", required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("prepare")
    cancel_action = actions.add_parser("cancel", help="abandon a pending checkpoint as the live bound Coordinator")
    cancel_action.add_argument("id")
    move = actions.add_parser("transfer")
    move.add_argument("id")
    move.add_argument("--to", required=True)
    wake = actions.add_parser("bind")
    wake.add_argument("id")
    wake.add_argument("--task", required=True)
    wake.add_argument("--bound-thread", required=True)
    back = actions.add_parser("restore")
    back.add_argument("id")
    back.add_argument("--without-wake", action="store_true", help="only when T3 gives no webhook URL")
    actions.add_parser("restore-in-place").add_argument("id")
    parser.set_defaults(func=lambda args: command(args, locked, load, save))
