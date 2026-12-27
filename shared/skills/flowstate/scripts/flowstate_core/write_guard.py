"""Refuse ledger writes from a delegated worker that has no private store (#852 rule a, plan unit U1).

A QA or test agent that runs a mutating ledger command without FLOWSTATE_DIR writes the real ledger
(2 junk items on 2026-11-29, #844 QA). The guard runs in flowstate.main() after argument parsing.
The WORKER_ALLOWED_COMMANDS list is the one source of which commands a worker may run on the real
ledger; other hooks import it.
"""
from datetime import date

WORKER_THREAD_PREFIX = "thread:delegated-task:"
STORE_OVERRIDES = ("FLOWSTATE_DIR", "AGENT_CONDUCTOR_DIR")
ENFORCE_FROM = date(2026, 12, 7)  # Owner 2026-11-29: new blocks warn for 7 days, then block.
EXIT_REFUSED = 5  # Distinct from 2 (invalid item), 3 (already answered) and 4 (lease busy).

# Command names as flowstate.py dispatches them; a ticket subcommand is "ticket <name>".
# Commands a worker may run without a private store: reads and receipt writes.
# A successful attempt-check can assign the verified worker to its linked running item.
WORKER_ALLOWED_COMMANDS = frozenset({
    "list", "who", "brief", "questions", "answers", "tree", "greet", "aged-questions", "store-path",
    "chain", "orchestrator-for", "orchestrator-reports", "coordinator-for", "coordinator-reports", "lead-for",
    "digest", "routing-status", "routing-export", "routing-diff", "route", "worker-hosts", "select-worker-host",
    "incident-export",
    "idle-check",  # read-only: lists idle live Leads (#1498)
    "daily-retro",  # read-only: deterministic daily retro report (#2334)
    "attempt-check", "attempt-deliver", "attempt-report", "attempt-split", "attempt-verify",
    "attempt-remote-check", "attempt-remote-deliver",  # #1734: never touch a ledger
    "cloud-wait",  # reads the ledger and origin only
    "ticket authority", "ticket stale",
    "taste-record",  # writes taste.json beside captures and records the ledger round with --item (#1535)
    "challenges", "holds", "owner-approval", "portfolio", "owner-vision",
    "batch",  # each line is guarded on its own by main()
})

# Refused to a worker even with a private store: authority checks, grants and Owner-only operations.
PRIVILEGED_COMMANDS = frozenset({
    "ea-action",
    "challenge", "ea", "ea-ack", "ea-brief", "ea-inbox", "ea-report", "hold", "hold-lift", "holds-migrate", "launch-ea", "launch-orchestrator", "override",
    "landing-authority", "portfolio-add", "relay-owner", "replace-orchestrator", "taste-correct", "taste-migrate",
})

ROUTING_WRITES = ("routing-set", "plan-set", "routing-copy")  # per user, so a private ledger store does not isolate them


def command_name(args):
    """The guard's key for parsed arguments, including guarded subcommands."""
    action = getattr(args, f"{args.command}_command", None)
    return f"{args.command} {action}" if action else args.command


def refusal(command, env):
    """The refusal message for a worker's mutating command with no private store, else None."""
    if not env.get("T3CODE_THREAD_ID", "").startswith(WORKER_THREAD_PREFIX):
        return None
    if command in ROUTING_WRITES:
        return "flowstate: only the Lead or user may change the per-user worker routing."
    if command in PRIVILEGED_COMMANDS:
        return f"flowstate: a delegated worker may never run '{command}'. Report the need to the Lead."
    if command in WORKER_ALLOWED_COMMANDS or any(env.get(name) for name in STORE_OVERRIDES):
        return None
    return (f"flowstate: a delegated worker may not run '{command}' on the real ledger. "
            "Set FLOWSTATE_DIR to a temporary folder first, or ask the Lead to record it.")


def guard(command, env, today, err):
    """None to proceed, else the exit code. Before ENFORCE_FROM a refusal only warns on `err`."""
    message = refusal(command, env)
    if message is None:
        return None
    if today < ENFORCE_FROM and command not in ROUTING_WRITES and command not in PRIVILEGED_COMMANDS:
        print(f"{message} (warning only; this write is blocked from {ENFORCE_FROM.isoformat()})", file=err)
        return None
    print(message, file=err)
    return EXIT_REFUSED
