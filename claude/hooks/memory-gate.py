"""Claude Code PreToolUse adapter (Write and Edit tools) for shared/hooks/memory_check.py.

Reads the hook JSON on stdin, rebuilds the file as it would be after the write, and prints a deny
decision when a memory file or MEMORY.md breaks the shape rules. It is a house rule, off when the user left them out.
"""
import json
import os
import sys

_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.expanduser("~"), ".agents", "hooks"))
sys.path.insert(0, os.path.join(_HERE, "..", "..", "shared", "hooks"))   # repo checkout wins when present
import house_rules  # noqa: E402
from memory_check import check, is_memory_path  # noqa: E402


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def _after(tool: str, args: dict, old: str | None) -> str | None:
    if tool == "Write":
        return args.get("content") or ""
    if tool == "Edit" and old is not None:
        find, repl = args.get("old_string") or "", args.get("new_string") or ""
        return old.replace(find, repl) if args.get("replace_all") else old.replace(find, repl, 1)
    return None


def main() -> None:
    try:
        payload = json.load(sys.stdin)
        args = payload.get("tool_input") or {}
        path = args.get("file_path") or ""
        if not is_memory_path(path) or not house_rules.on():
            return
        old = _read(path)
        new = _after(payload.get("tool_name") or "", args, old)
        reason = check(path, old, new) if new is not None else ""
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
