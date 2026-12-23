"""Post-command and batch bookkeeping for the Flowstate CLI."""
from flowstate_core import coordinator_seen, lead_rotation, ledger_compact
from flowstate_core.constants import LEDGER_FREE_COMMANDS
from flowstate_core.remote_attempt_worker import COMMANDS as REMOTE_WORKER_COMMANDS
from flowstate_core.taste_migration import COMMAND as TASTE_MIGRATE


def new_batch_state():
    return {"renew": False, "notify": False}


def _load_index(ledger_path):
    try:
        return ledger_compact.load_index(ledger_path())
    except FileNotFoundError:
        return {"conductors": {}}


def _command_flags(args, child_batch):
    if args.command == "batch":
        return child_batch["renew"], child_batch["notify"]
    skip_renew = (
        args.command in REMOTE_WORKER_COMMANDS
        or args.command in LEDGER_FREE_COMMANDS
        or args.command == TASTE_MIGRATE
        or (args.command == "rekey" and args.dry_run)
        or (args.command == "compact-ledger" and args.dry_run)
    )
    return not skip_renew, args.command in lead_rotation.CHECKPOINT_COMMANDS


def finish(args, child_batch, batch_state, locked, load, save, now, ledger_path, environ, stderr):
    want_renew, want_notify = _command_flags(args, child_batch)
    if batch_state is not None:
        batch_state["renew"] = batch_state["renew"] or want_renew
        batch_state["notify"] = batch_state["notify"] or want_notify
        return
    if want_renew:
        # A failed command adds no second stderr line (#1531). A dry-run preview is read-only.
        coordinator_seen.renew(locked, load, save, now, environ, fast_load=lambda: _load_index(ledger_path))
    if want_notify:
        lead_rotation.notify_if_due(locked, load, save, stderr)
