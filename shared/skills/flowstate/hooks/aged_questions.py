"""Add aged ledger questions to registered Coordinator prompts, or stay silent."""
import json
import os
import sys
from pathlib import Path


def prompt_context():
    from .conductor_id import load_ledger
    from ..scripts.flowstate_core.aged_questions import current_aged_questions, question_line
    from ..scripts.flowstate_core.conductor_registry import is_coordinator, one_thread_token
    from ..scripts.flowstate_core.constants import PROMPT_QUESTION_LIMIT

    thread = os.environ.get("T3CODE_THREAD_ID", "").strip()
    if not thread:
        return None
    token = one_thread_token(f"t3:{thread}", "T3CODE_THREAD_ID")
    data = load_ledger()
    if not is_coordinator(data, token):
        return None
    aged = current_aged_questions(data.get("items", []))
    shown = PROMPT_QUESTION_LIMIT - (len(aged) > PROMPT_QUESTION_LIMIT)
    lines = [question_line(item, age) for item, age in aged[:shown]]
    if len(aged) > shown:
        lines.append(f"... {len(aged) - shown} more")
    return "\n".join(lines)


def main():
    global __package__
    try:
        if not __package__:
            sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
            __package__ = "flowstate.hooks"
        context = prompt_context()
        if context:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                                     "additionalContext": context}}))
    except Exception:
        return


if __name__ == "__main__":
    main()
