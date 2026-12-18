"""Claude Code PreToolUse adapter (all tools) for shared/hooks/tool_budget.py.

Reads the hook JSON on stdin. For a worker agent it counts the call, warns at the budget and
denies non-commit tools at twice the budget. Any error allows silently.
"""
import json
import os
import sys

_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.expanduser("~"), ".agents", "hooks"))
sys.path.insert(0, os.path.join(_HERE, "..", "..", "shared", "hooks"))   # repo checkout wins when present
from tool_budget import bump, decide, first_user_text  # noqa: E402

STATE_DIR = os.path.join(os.path.expanduser("~"), ".agent-hooks", "tool-budget")


def main() -> None:
    try:
        payload = json.load(sys.stdin)
        counted = bump(STATE_DIR, str(payload.get("session_id", "")), payload,
                       lambda: first_user_text(payload.get("transcript_path")))
        if not counted:
            return
        kind, text = decide(counted[0], counted[1], payload.get("tool_name", ""),
                            payload.get("tool_input") or {})
    except Exception:
        return
    if kind == "allow":
        return
    out = {"hookEventName": "PreToolUse"}
    if kind == "warn":
        out["additionalContext"] = text
    else:
        out["permissionDecision"] = "deny"
        out["permissionDecisionReason"] = text
    print(json.dumps({"hookSpecificOutput": out}))


if __name__ == "__main__":
    main()
