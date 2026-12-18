"""The approvals half of freeze.py: proof that Owner typed a `Test-Reapproved` or `Test-Tightened` yes.

A repo opts in with `{"freeze": {"approvals": true}}` in `.testing.json`, read from the base's committed
copy so a branch cannot switch it off. Then a changed entry named by either trailer passes only when the
token for the change is in `<home>/approvals.jsonl` (home: $AGENT_LAND_HOME, else ~/.agent-land).
The token is the first TOKEN_LEN hex chars of sha256 over the origin URL, then the sorted
`key=old hash>new hash` lines of the entries that need it (a deleted entry hashes as empty), so it fits one
repo and one edit. Owner types `reapprove <token>`; the UserPromptSubmit hook approval_log.py logs it. A
subagent cannot fire that hook.

The proof catches a mistaken or careless trailer, not an agent that deliberately writes to the log.
"""
import hashlib
import json
import os
import pathlib

import verdict

HOME_ENV = verdict.HOME_ENV    # approval_log.py keeps its own copy; test_approval_log.py checks they agree
DEFAULT_HOME = verdict.DEFAULT_HOME
TOKEN_LEN = 12    # hex chars: short enough to type from a prompt, 48 bits is plenty against a guess
APPROVALS_FILE = "approvals.jsonl"


def enabled(root, base):
    """True when `.testing.json` as committed at `base` holds freeze.approvals true."""
    block = verdict.base_config(root, base).get("freeze", {})
    return isinstance(block, dict) and block.get("approvals") is True


def approvals_path():
    home = os.environ.get(HOME_ENV)
    return (pathlib.Path(home) if home else pathlib.Path.home() / DEFAULT_HOME) / APPROVALS_FILE


def token_for(keys, olds, heads, url):
    """The token for a change: `keys` are the entries, `olds` and `heads` map key -> hash at the fork
    point and at HEAD, `url` is the origin URL."""
    lines = (f"{k}={olds.get(k, '')}>{heads.get(k, '')}" for k in sorted(keys))
    text = url + "\n" + "\n".join(lines)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:TOKEN_LEN]


def origin_url(root):
    """The repo's origin URL as text ('' when it has none)."""
    return verdict.remote_url(root).decode("utf-8", "replace")


def logged_tokens():
    """The set of tokens in the approvals log; a missing log is empty, a damaged line is skipped."""
    found = set()
    try:
        raw = approvals_path().read_bytes()
    except OSError:
        return found
    for line in raw.splitlines():
        try:
            token = json.loads(line.decode("utf-8")).get("token")
        except (ValueError, AttributeError):
            continue    # UnicodeDecodeError is a ValueError
        if isinstance(token, str):
            found.add(token)
    return found
