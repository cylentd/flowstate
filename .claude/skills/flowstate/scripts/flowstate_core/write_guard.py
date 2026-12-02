"""Refuse ledger writes from a delegated worker that has no private store.

A QA or test agent that runs a mutating ledger command without FLOWSTATE_DIR would write the real
ledger. The guard runs in flowstate.main() after argument parsing. WORKER_ALLOWED_COMMANDS is the
one source of which commands a worker may run on the real ledger.
"""

WORKER_THREAD_PREFIX = "thread:delegated-task:"
STORE_OVERRIDES = ("FLOWSTATE_DIR", "AGENT_CONDUCTOR_DIR")
EXIT_REFUSED = 5  # Distinct from 2 (invalid item), 3 (already answered) and 4 (lease busy).

# Command names as flowstate.py dispatches them; a ticket subcommand is "ticket <name>".
# Commands a worker may run without a private store: pure reads, plus attempt-* which record only
# the attempt's own receipt (attempt-check writes one), so none of them touches ledger items.
WORKER_ALLOWED_COMMANDS = frozenset({
    "list", "who", "brief", "questions", "tree", "aged-questions", "store-path",
    "chain", "coordinator-for",
    "attempt-check", "attempt-report", "attempt-split",
    "ticket authority", "ticket stale",
})


def command_name(args):
    """The guard's key for parsed arguments: `command`, or `ticket <subcommand>`."""
    ticket = getattr(args, "ticket_command", None)
    return f"{args.command} {ticket}" if ticket else args.command


def refusal(command, env):
    """The refusal message for a worker's mutating command with no private store, else None."""
    if not env.get("T3CODE_THREAD_ID", "").startswith(WORKER_THREAD_PREFIX):
        return None
    if command in WORKER_ALLOWED_COMMANDS or any(env.get(name) for name in STORE_OVERRIDES):
        return None
    return (f"flowstate: a delegated worker may not run '{command}' on the real ledger. "
            "Set FLOWSTATE_DIR=<tmp> (a temp dir) first, or ask the Lead to record it.")


def guard(command, env, err):
    """None to proceed, else the exit code after printing the refusal on `err`."""
    message = refusal(command, env)
    if message is None:
        return None
    print(message, file=err)
    return EXIT_REFUSED
