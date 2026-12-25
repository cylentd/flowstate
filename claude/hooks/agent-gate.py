"""Claude Code PreToolUse adapter (Agent/Task tool) for shared/hooks/agent_gate.py.

Reads the hook JSON on stdin; prints a deny decision when a subagent dispatch pays frontier rates
for non-frontier work, or sends a read-only lookup to the generic agent type.
"""
import json
import os
import sys
from functools import cache

_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.expanduser("~"), ".agents", "hooks"))
sys.path.insert(0, os.path.join(_HERE, "..", "..", "shared", "hooks"))   # repo checkout wins when present
import house_rules  # noqa: E402
from agent_gate import decide, unverified  # noqa: E402
from worker_role import first_user_text  # noqa: E402
from t3_tool_gate import is_nested  # noqa: E402
from worker_routing_hook import is_unregistered  # noqa: E402


def _nested(*who) -> bool:
    try:
        return is_nested(*who)
    except Exception:
        return False  # a damaged transcript: the caller is unknown, and every other rule still applies


def _caller(payload: dict) -> dict:
    """Who makes this call: a session outside Flowstate, a worker, or neither."""
    from flowstate.hooks.conductor_id import load_ledger
    who = (payload, os.environ.get("T3CODE_THREAD_ID", "").strip(), cache(load_ledger),
           cache(lambda: first_user_text(payload.get("transcript_path"))))
    chosen = house_rules.on()
    return dict(unregistered=is_unregistered(*who, house_rules=chosen), nested=_nested(*who), house_rules=chosen)


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return
    try:
        reason = decide(payload.get("tool_input") or {}, **_caller(payload))
    except Exception:
        reason = unverified(payload)
    if not reason:
        return
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }))


if __name__ == "__main__":
    main()
