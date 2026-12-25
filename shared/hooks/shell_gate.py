"""Consolidated PreToolUse shell dispatcher: compound_check, suite_check, shell_rules, and git_c_check in one process."""
from __future__ import annotations

import json
import os
from datetime import date

SHELLS = {"Bash", "PowerShell"}
TASTE_COMMAND = "taste-record"
BROKEN_HOOK = (
    "The shell-gate hook failed, so taste-record cannot be checked. Fix ~/.claude/hooks/shell-gate.py "
    "(python install.py --check), then run the taste-reviewer agent again."
)
ALLOW_GIT_C_REASON = "allow-git-c: safe git -C, land.ps1 or worktree remove call"


def _deny_output(reason_text: str) -> dict:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason_text,
        }
    }


def _allow_output(reason_text: str) -> dict:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": reason_text,
        }
    }


def _warn_output(warning_text: str) -> dict:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": warning_text,
        },
        "systemMessage": warning_text,
    }


def _house_rules_on() -> bool:
    try:
        from house_rules import on
        return on()
    except Exception:
        return True  # a partial install keeps the checks


def _house_rule_refusal(payload: dict, tool: str, cmd: str) -> str:
    """Why the house rules refuse this command, or ''. The dev-server rule is in shell_rules."""
    if tool == "Bash":
        from compound_check import check as check_compound, reason as compound_reason

        if hits := check_compound(cmd):
            return compound_reason(hits)

    from suite_check import reason_for_payload

    return reason_for_payload(payload) or ""


def evaluate(raw: str) -> dict | None:
    """Evaluate a raw PreToolUse stdin JSON string across all four shell checks in one process."""
    try:
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return None
        tool = payload.get("tool_name")
        if tool not in SHELLS:
            return None
        cmd = (payload.get("tool_input") or {}).get("command") or ""

        house_rules = _house_rules_on()
        if house_rules and (refusal := _house_rule_refusal(payload, tool, cmd)):
            return _deny_output(refusal)

        from shell_rules import decide as decide_shell_rules
        from worker_role import assistant_models, first_assistant_model, first_user_text, is_any_worker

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
        kind, text = decide_shell_rules(
            cmd,
            lambda: is_any_worker(payload, lambda: first_user_text(transcript)),
            today,
            session=session,
            caller=caller,
            house_rules=house_rules,
        )
        if kind == "deny":
            return _deny_output(text)
        if kind == "warn":
            return _warn_output(text)

    except Exception:
        if TASTE_COMMAND in raw and any(shell in raw for shell in SHELLS):
            return _deny_output(BROKEN_HOOK)
        return None

    try:
        from git_c_check import bash_ok, powershell_ok

        git_ok = bash_ok if tool == "Bash" else powershell_ok
        if git_ok(cmd):
            return _allow_output(ALLOW_GIT_C_REASON)
    except Exception:
        # Optional auto-approval falls back to the normal permission flow.
        pass
    return None
