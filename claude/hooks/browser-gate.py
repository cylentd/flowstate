"""Claude Code PreToolUse adapter (Bash tool) for shared/hooks/browser_gate.py.

Reads the hook JSON on stdin; prints a deny decision when a command opens a new agent-browser session
and loadgate has no RAM for another browser. Warn-only (logs) for 7 days after first use.
"""
import json
import os
import sys

_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.expanduser("~"), ".agents", "hooks"))
sys.path.insert(0, os.path.join(_HERE, "..", "..", "shared", "hooks"))   # repo checkout wins when present
from browser_gate import decide  # noqa: E402


def main() -> None:
    try:
        payload = json.load(sys.stdin)
        cmd = (payload.get("tool_input") or {}).get("command") or ""
        reason = decide(cmd)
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
