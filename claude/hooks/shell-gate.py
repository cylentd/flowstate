"""Claude Code PreToolUse single-process shell adapter (Bash|PowerShell) for shared/hooks/shell_gate.py."""
import json
import os
import sys

_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.expanduser("~"), ".agents", "hooks"))
sys.path.insert(0, os.path.join(_HERE, "..", "..", "shared", "hooks"))

TASTE_COMMAND = "taste-record"
SHELLS = ("Bash", "PowerShell")
BROKEN_HOOK = (
    "The shell-gate hook failed, so taste-record cannot be checked. Fix ~/.claude/hooks/shell-gate.py "
    "(python install.py --check), then run the taste-reviewer agent again."
)


def main() -> None:
    raw = sys.stdin.read()
    try:
        from shell_gate import evaluate
        result = evaluate(raw)
    except Exception:
        if TASTE_COMMAND not in raw or not any(shell in raw for shell in SHELLS):
            return
        result = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": BROKEN_HOOK,
            }
        }
    if result is not None:
        print(json.dumps(result))


if __name__ == "__main__":
    main()
