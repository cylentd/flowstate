"""Claude Code PreToolUse adapter (Bash tool) for ~/.agents/hooks/compound_check.py.

Reads the hook JSON on stdin; prints a deny decision when the command is compound.
Detection rules live in the shared module.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.expanduser("~"), ".agents", "hooks"))
from compound_check import check, reason  # noqa: E402


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return
    cmd = (payload.get("tool_input") or {}).get("command") or ""
    hits = check(cmd)
    if not hits:
        return
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason(hits),
        }
    }))


if __name__ == "__main__":
    main()
