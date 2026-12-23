"""Claude Code PreToolUse adapter (Bash and PowerShell tools) for shared/hooks/shell_rules.py.

Reads the hook JSON on stdin. Before 2026-12-07 a rule match is allowed with a warning (shown to the
user as systemMessage and to the model as additionalContext); from then on it is denied.
SHELL_RULES_TODAY=YYYY-MM-DD overrides the clock, for tests. Any error allows silently.
"""
import json
import os
import sys
from datetime import date

_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.expanduser("~"), ".agents", "hooks"))
sys.path.insert(0, os.path.join(_HERE, "..", "..", "shared", "hooks"))   # repo checkout wins when present

SHELLS = {"Bash", "PowerShell"}
TASTE_COMMAND = "taste-record"
BROKEN_HOOK = ("The shell-rules hook failed, so taste-record cannot be checked. Fix ~/.claude/hooks/shell-rules.py "
               "(python install.py --check), then run the taste-reviewer agent again.")


def main() -> None:
    raw = sys.stdin.read()
    try:
        from shell_rules import decide  # inside the try: an import failure must fail open
        from worker_role import assistant_models, first_assistant_model, first_user_text, is_any_worker
        payload = json.loads(raw)
        if payload.get("tool_name") not in SHELLS:
            return
        today = date.fromisoformat(os.environ["SHELL_RULES_TODAY"]) if os.environ.get("SHELL_RULES_TODAY") else None
        thread_id = os.environ.get("T3CODE_THREAD_ID") or ""
        session = thread_id or payload.get("session_id")
        transcript = payload.get("transcript_path")
        caller = {
            "agent_id": payload.get("agent_id"),
            "agent_type": payload.get("agent_type"),
            "thread_id": thread_id,
            "first_text": lambda: first_user_text(transcript),
            "model": lambda: first_assistant_model(transcript),
            "session_models": lambda: assistant_models(transcript),
        }
        kind, text = decide((payload.get("tool_input") or {}).get("command") or "",
                            lambda: is_any_worker(payload, lambda: first_user_text(transcript)),
                            today, session=session, caller=caller)
    except Exception:
        if TASTE_COMMAND not in raw or not any(shell in raw for shell in SHELLS):
            return
        kind, text = "deny", BROKEN_HOOK   # #1496: a broken hook must not let taste-record through
    if kind == "allow":
        return
    out = {"hookEventName": "PreToolUse"}
    result = {"hookSpecificOutput": out}
    if kind == "warn":
        out["additionalContext"] = text
        result["systemMessage"] = text
    else:
        out["permissionDecision"] = "deny"
        out["permissionDecisionReason"] = text
    print(json.dumps(result))


if __name__ == "__main__":
    main()
