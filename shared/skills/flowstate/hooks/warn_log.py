"""Append audit events for the warn-to-block hooks, including standalone Flowstate installs."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

# Keep rollout evidence alongside the agent-land receipts by default.
DEFAULT_LOG_PATH = Path(".agent-land") / "hook-warns.jsonl"
LOG_PATH_ENV = "AGENT_HOOK_WARN_LOG"
# The audit event contract keeps only a 200-character excerpt of the triggering input.
EXCERPT_LIMIT = 200

# Win32 CreateFile flags. An append-only handle lets the kernel append each record atomically.
FILE_APPEND_DATA = 0x0004
FILE_SHARE_READ_WRITE_DELETE = 0x0007  # Let other hooks append and readers inspect or rotate the log.
OPEN_ALWAYS = 4
FILE_ATTRIBUTE_NORMAL = 0x0080


def _append_line(path: Path, line: bytes) -> None:
    if os.name != "nt":
        with path.open("ab", buffering=0) as log:
            log.write(line)
        return

    import _winapi

    handle = _winapi.CreateFile(str(path), FILE_APPEND_DATA, FILE_SHARE_READ_WRITE_DELETE,
                                0, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, 0)
    try:
        _winapi.WriteFile(handle, line)
    finally:
        _winapi.CloseHandle(handle)


def append_event(hook: str, mode: str, rule: str, session: str | None, excerpt: str,
                 *, tail: bool = False) -> None:
    try:
        override = os.environ.get(LOG_PATH_ENV)
        path = Path(override).expanduser() if override else Path.home() / DEFAULT_LOG_PATH
        event = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "hook": hook,
            "mode": mode,
            "rule": rule,
            "session": str(session or ""),
            "excerpt": excerpt[-EXCERPT_LIMIT:] if tail else excerpt[:EXCERPT_LIMIT],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        _append_line(path, (json.dumps(event) + "\n").encode("utf-8"))
    except Exception:
        pass  # Audit logging must leave the hook decision alone.
