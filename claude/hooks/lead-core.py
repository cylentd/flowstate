"""UserPromptSubmit hook: inject claude/lead-core.md on a prompt that starts `ticket-wake `.

A ticket wake runs in the wake home (<repo>/.claude/wake-home) with CLAUDE_CODE_DISABLE_CLAUDE_MDS=1, so
no CLAUDE.md/AGENTS.md chain loads; this file is its only rules.
Any other prompt prints nothing. `--check` reports the file for `install.ps1 -Check`.
"""
import json
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[1] / "lead-core.md"
TRIGGER = "ticket-wake "
MAX_CHARS = 7000  # plan #798 Part 4, lean profile: the injected file's budget


def check() -> str:
    try:
        size = len(CORE.read_text(encoding="utf-8"))
    except OSError:
        return "missing"
    if size == 0:
        return "empty"
    return f"present {size} chars" if size <= MAX_CHARS else f"over budget {size} chars (max {MAX_CHARS})"


def inject() -> None:
    try:
        prompt = json.load(sys.stdin).get("prompt")
        if isinstance(prompt, str) and prompt.startswith(TRIGGER):
            sys.stdout.flush()
            sys.stdout.buffer.write(CORE.read_bytes())  # UTF-8 on disk; never re-encode through the console code page
            sys.stdout.buffer.flush()
    except (OSError, ValueError, AttributeError):
        pass  # a broken hook must never fail the prompt


if __name__ == "__main__":
    if "--check" in sys.argv[1:]:
        print(check())
    else:
        inject()
    sys.exit(0)
