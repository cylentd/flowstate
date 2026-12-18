"""Claude Code PreToolUse adapter (Bash and PowerShell tools) for shared/hooks/suite_check.py.

Reads the hook JSON on stdin; prints a deny decision when the command starts a full test suite.
The rule lives in the shared module, found through this file's real path so a linked
~/.claude/hooks resolves to the repo.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "shared", "hooks"))
from suite_check import reason_for_payload  # noqa: E402


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return
    reason = reason_for_payload(payload) if isinstance(payload, dict) else None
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
