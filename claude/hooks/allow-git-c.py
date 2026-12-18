"""Claude Code PreToolUse adapter (Bash + PowerShell) for ~/.agents/hooks/git_c_check.py.

Reads the hook JSON on stdin; prints an allow decision for a safe `git -C <path>`
status/diff/log/land call, a repo's land.ps1 by absolute path, or the worktree
removal after a land, and nothing otherwise (the normal permission flow runs).
Replaces the `git -C *` allow rules that Claude Code flagged on 2026-10-06.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.expanduser("~"), ".agents", "hooks"))
from git_c_check import bash_ok, powershell_ok  # noqa: E402

CHECKS = {"Bash": bash_ok, "PowerShell": powershell_ok}


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return
    ok = CHECKS.get(payload.get("tool_name"))
    cmd = (payload.get("tool_input") or {}).get("command") or ""
    if not ok or not ok(cmd):
        return
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": "allow-git-c: safe git -C, land.ps1 or worktree remove call",
        }
    }))


if __name__ == "__main__":
    main()
