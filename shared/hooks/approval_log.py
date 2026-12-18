"""Vendor-neutral rules: log the reapproval tokens Owner types.

The testing skill's freeze.py asks for `reapprove <token>` when a repo opts in to approvals. A
UserPromptSubmit hook is the only place that line can come from, because a subagent cannot fire it.

    ~/.claude/hooks/approval-log.py   (Claude Code UserPromptSubmit)

`log_approvals(prompt)` appends {time, token} to `<home>/approvals.jsonl` (home: $AGENT_LAND_HOME,
else ~/.agent-land) for each token in the prompt. It only logs; it never blocks.
freeze_approvals.py reads the same file: keep HOME_ENV, DEFAULT_HOME, APPROVALS_FILE and TOKEN_LEN in step.
"""
import datetime
import json
import os
import pathlib
import re

HOME_ENV = "AGENT_LAND_HOME"
DEFAULT_HOME = ".agent-land"
APPROVALS_FILE = "approvals.jsonl"
TOKEN_LEN = 12    # hex chars; freeze_approvals.TOKEN_LEN
PHRASE = re.compile(rf"(?<![0-9A-Za-z])reapprove[ \t]+([0-9a-f]{{{TOKEN_LEN}}})(?![0-9A-Za-z])")


def approvals_path():
    home = os.environ.get(HOME_ENV)
    return (pathlib.Path(home) if home else pathlib.Path.home() / DEFAULT_HOME) / APPROVALS_FILE


def tokens_in(prompt):
    return PHRASE.findall(prompt) if isinstance(prompt, str) else []


def log_approvals(prompt):
    """Append one row per token in `prompt`; returns how many. Raises OSError when the log is unwritable."""
    tokens = tokens_in(prompt)
    if not tokens:
        return 0
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    path = approvals_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        for token in tokens:
            fh.write(json.dumps({"time": stamp, "token": token}) + "\n")
    return len(tokens)
