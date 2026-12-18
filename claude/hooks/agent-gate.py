"""Claude Code PreToolUse adapter (Agent/Task tool) for shared/hooks/agent_gate.py.

Reads the hook JSON on stdin; prints a deny decision when a subagent dispatch pays frontier rates
for non-frontier work, or sends a read-only lookup to the generic agent type.
"""
import json
import os
import sys

_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.expanduser("~"), ".agents", "hooks"))
sys.path.insert(0, os.path.join(_HERE, "..", "..", "shared", "hooks"))   # repo checkout wins when present
from agent_gate import decide  # noqa: E402


def main() -> None:
    try:
        payload = json.load(sys.stdin)
        reason = decide(payload.get("tool_input") or {})
    except Exception:
        return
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
