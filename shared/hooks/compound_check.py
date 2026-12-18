"""Vendor-neutral detector for compound shell commands.

One simple command per shell call: a compound command matches no permission
allowlist prefix and forces a prompt. This module holds the detection rules;
the adapter maps the tool's hook payload onto check():

    ~/.claude/hooks/block-compound-bash.py   (Claude Code PreToolUse, Bash tool)

Rules:
- Quoted strings are stripped first, so `git commit -m "a; b"` passes.
- Backslash-escaped characters are literal and stripped, so `find . -exec cmd {} \\;`
  and `find \\( -name a -o -name b \\)` pass.
- Exception: a `git add ... && git commit ... && git push` chain is allowed.
"""
import re

OPERATORS = [
    (r"&&", "&&"),
    (r"\|\|", "||"),
    (r"(?<![&|])\|(?!\|)", "|"),
    (r";", ";"),
    (r"\$\(", "$(...)"),
    (r"`", "backticks"),
    (r"<<", "heredoc"),
    (r"(?<![<>&\d])>>?(?!&)", "redirect"),
    (r"(?<![<&])<(?![<&])", "redirect"),
    (r"(?<!&)&\s*$", "background &"),
    (r"^\s*\(", "subshell"),
    (r"^\s*(for|while|until)\s", "loop"),
]

COMMIT_CHAIN_PART = re.compile(r"^git\s+(add|commit|push)\b")


def strip_quotes(cmd: str) -> str:
    cmd = re.sub(r'"(?:\\.|[^"\\])*"', '""', cmd)
    cmd = re.sub(r"'[^']*'", "''", cmd)
    return cmd


def strip_escapes(cmd: str) -> str:
    return re.sub(r"\\.", "", cmd)


def is_commit_chain(cmd: str) -> bool:
    parts = [p.strip() for p in cmd.split("&&")]
    return len(parts) > 1 and all(COMMIT_CHAIN_PART.match(p) for p in parts)


def check(cmd: str) -> list[str]:
    """Return sorted operator labels found in cmd; empty list means allowed."""
    if not cmd or is_commit_chain(cmd):
        return []
    bare = strip_escapes(strip_quotes(cmd))
    return sorted({label for pattern, label in OPERATORS if re.search(pattern, bare)})


def reason(hits: list[str]) -> str:
    return (
        "Compound shell command blocked (found: " + ", ".join(hits) + "). "
        "One simple command per call. Split into separate calls in the same "
        "message so they run in parallel; use path-aware flags (git -C, gh -R) "
        "instead of cd &&; put a genuinely needed pipe in a script under "
        "~/.agents/scripts/. Backslash-escaped operators (find -exec ... \\;) are fine."
    )
