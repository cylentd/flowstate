"""Find the audit writer bundled in the sibling Flowstate skill."""

import sys
from pathlib import Path


def append_event(hook: str, mode: str, rule: str, session: str | None, excerpt: str) -> None:
    try:
        skills = str(Path(__file__).resolve().parent.parent / "skills")
        if skills not in sys.path:
            sys.path.insert(0, skills)
        from flowstate.hooks.warn_log import append_event as write_event
    except (ImportError, OSError, RuntimeError):
        return  # A partial install must not affect enforcement.
    write_event(hook, mode, rule, session, excerpt)
