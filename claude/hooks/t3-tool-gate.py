"""Claude Code PreToolUse adapter (t3-code MCP tools) for shared/hooks/t3_tool_gate.py.

Reads the hook JSON on stdin. Before 2026-12-07 a nested-dispatch or send match is allowed with a warning (shown to the
user as systemMessage and to the model as additionalContext); from then on it is denied.
The claude_routine_worker rule is denied at once.
T3_TOOL_GATE_TODAY=YYYY-MM-DD overrides the clock, for tests. Any error allows silently.
The ledger is read from FLOWSTATE_DIR / AGENT_CONDUCTOR_DIR, else the default store.
"""
import json
import os
import sys
from datetime import date

_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.expanduser("~"), ".agents", "hooks"))
sys.path.insert(0, os.path.join(_HERE, "..", "..", "shared", "hooks"))   # repo checkout wins when present
from t3_tool_gate import _registry, decide  # noqa: E402
from worker_role import first_user_text  # noqa: E402

MCP_PREFIX = "mcp__t3-code__"


def _load_ledger() -> dict:
    _registry()   # puts shared/skills on sys.path
    from flowstate.hooks.conductor_id import load_ledger
    return load_ledger()


def main() -> None:
    try:
        payload = json.load(sys.stdin)
        if not str(payload.get("tool_name") or "").startswith(MCP_PREFIX):
            return
        today = date.fromisoformat(os.environ["T3_TOOL_GATE_TODAY"]) if os.environ.get("T3_TOOL_GATE_TODAY") else None
        kind, text = decide(payload, os.environ.get("T3CODE_THREAD_ID", ""), _load_ledger,
                            lambda: first_user_text(payload.get("transcript_path")), today)
    except Exception:
        return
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
