"""Claude Code UserPromptSubmit adapter for ~/.agents/hooks/approval_log.py.

Reads the hook JSON on stdin and logs any `reapprove <token>` in the prompt. Prints nothing and
always exits 0, a failed import or write included: it must never block a prompt.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.expanduser("~"), ".agents", "hooks"))
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(HERE)), "shared", "hooks"))    # a checkout run


def main() -> None:
    try:
        from approval_log import log_approvals
        payload = json.load(sys.stdin)
        log_approvals(payload.get("prompt"))
    except Exception:
        return


if __name__ == "__main__":
    main()
