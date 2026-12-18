"""Portable adapter: the Flowstate Stop hook that flags a launched Lead's chat ask.

Register it from settings.snippet.json at $HOME/.claude/skills/flowstate/hooks/lead_reply_guard.py.
Fails open: a broken or partial install exits 0 and never blocks a reply.
"""
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "flowstate.hooks"

try:
    from .lead_reply import main
except Exception:  # not only ImportError: a broken hook module must not fail the reply
    main = None

if __name__ == "__main__":
    try:
        if main is None:
            print("flowstate hook lead-reply-guard is off: the flowstate skill did not import "
                  "(partial install?)", file=sys.stderr)
        else:
            main()
    except Exception:
        pass
    sys.exit(0)
