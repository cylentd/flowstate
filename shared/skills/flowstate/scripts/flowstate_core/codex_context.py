"""Read the current, strongly linked Codex or Antigravity context from the local T3 projection."""
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path


ACTIVE_RUN = """
FROM orchestration_v2_projection_threads h
JOIN orchestration_v2_projection_provider_threads p
  ON p.provider_thread_id=h.active_provider_thread_id AND p.thread_id=h.thread_id
JOIN orchestration_v2_projection_provider_turns turn
  ON turn.thread_id=p.thread_id AND turn.provider_thread_id=p.provider_thread_id
JOIN orchestration_v2_projection_run_attempts a
  ON a.attempt_id=turn.run_attempt_id AND a.thread_id=p.thread_id
  AND a.provider_thread_id=p.provider_thread_id
JOIN orchestration_v2_projection_runs r
  ON r.run_id=a.run_id AND r.thread_id=p.thread_id AND r.provider_thread_id=p.provider_thread_id
WHERE h.thread_id=? AND p.provider IN ('codex', 'antigravity') AND p.status='active'
  AND r.status='running' AND turn.status='running'
  AND json_extract(p.payload_json,'$.nativeThreadRef.strength')='strong'
LIMIT 2
"""
SNAPSHOT_QUERY = """
SELECT p.provider, p.payload_json, turn.payload_json, turn.started_at,
       json_extract(p.payload_json,'$.nativeThreadRef.nativeId')
""" + ACTIVE_RUN
# The MCP caller in a message ID is not a thread identity. Match the originating
# message on the run and both ends of the send (T3 projection checked 2026-12-26).
SELF_SEND = """
EXISTS (SELECT 1 FROM orchestration_v2_projection_messages m
        WHERE m.thread_id=r.thread_id AND m.run_id=r.run_id
          AND m.message_id=json_extract(r.payload_json,'$.userMessageId')
          AND json_extract(m.payload_json,'$.senderThreadId')=r.thread_id)
"""
SESSION_QUERY = f"""
SELECT json_extract(p.payload_json,'$.nativeThreadRef.nativeId'),
       json_extract(r.payload_json,'$.userMessageId'),
       json_type(r.payload_json,'$.freshContext')='true' AND {SELF_SEND}, p.provider
""" + ACTIVE_RUN
PROVIDER_QUERY = "SELECT p.provider " + ACTIVE_RUN


def timestamp(value):
    """A projection timestamp must carry a timezone for freshness comparisons."""
    try:
        stamp = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo else None


def current_usage(payload, started_at, now):
    usage = payload.get("tokenUsage") if isinstance(payload, dict) else None
    if not isinstance(usage, dict):
        return None
    updated, started = timestamp(usage.get("updatedAt")), timestamp(started_at)
    if not updated or not started or not started <= updated <= now:
        return None
    used, capacity = usage.get("usedTokens"), usage.get("maxTokens")
    if type(used) is int and type(capacity) is int and 0 <= used <= capacity:
        return used
    return None


def antigravity_usage(provider_payload, started_at, now):
    """Read live Antigravity contextUsage from the active provider-thread projection."""
    usage = provider_payload.get("contextUsage") if isinstance(provider_payload, dict) else None
    if not isinstance(usage, dict):
        return None
    updated = timestamp(usage.get("updatedAt") or provider_payload.get("updatedAt"))
    started = timestamp(started_at)
    if not updated or not started or not started <= updated <= now:
        return None
    used, capacity = usage.get("usedTokens"), usage.get("maxTokens")
    if type(used) is int and type(capacity) is int and 0 <= used <= capacity:
        return used
    return None


def antigravity_transcript_usage(userdata_dir, native_id, started_at, now):
    """Fallback: read the latest fresh token usage from a single unambiguous Antigravity transcript."""
    if not isinstance(native_id, str) or not native_id or Path(native_id).name != native_id or native_id in {".", ".."}:
        return None
    started = timestamp(started_at)
    if not started:
        return None
    root = Path(userdata_dir) / "providers" / "antigravity"
    if not root.is_dir():
        return None
    matches = [p for p in root.glob(f"*/antigravity-acp/brain/{native_id}/.system_generated/logs/transcript.jsonl")
               if p.is_file()]
    if len(matches) != 1:
        return None
    try:
        lines = matches[0].read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    latest = None
    for line in lines:
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            return None
        if not isinstance(record, dict):
            return None
        if "input_tokens" in record:
            latest = record
    if not latest:
        return None
    updated = timestamp(latest.get("created_at"))
    if not updated or not started.replace(microsecond=0) <= updated <= now:
        return None
    inp = latest.get("input_tokens")
    cache = latest.get("cache_read_tokens", 0)
    out = latest.get("output_tokens", 0)
    if all(type(value) is int and value >= 0 for value in (inp, cache, out)):
        return inp + cache + out
    return None


def projection_path():
    home = os.environ.get("T3CODE_HOME")
    return (Path(home) if home else Path.home() / ".t3") / "userdata" / "statev2.sqlite"


def current_row(db, thread, query, *parameters):
    try:
        with closing(sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True, timeout=1)) as conn:
            rows = conn.execute(query, (thread, *parameters)).fetchall()
        return rows[0] if len(rows) == 1 else None
    except (OSError, sqlite3.Error):
        return None


def provider(db, thread):
    """Return the active provider name ('codex' or 'antigravity') for one running thread, if any."""
    row = current_row(db, thread, PROVIDER_QUERY)
    return row[0] if row and isinstance(row[0], str) else None


def sample(db, thread, now):
    """Read context usage and native identity from one active-run snapshot."""
    if row := current_row(db, thread, SNAPSHOT_QUERY):
        prov, provider_raw, turn_raw, started, native = row
        native_id = native if isinstance(native, str) and native else None
        try:
            if prov == "codex":
                used = current_usage(json.loads(turn_raw), started, now)
            elif prov == "antigravity":
                provider_payload = json.loads(provider_raw)
                if isinstance(provider_payload, dict) and provider_payload.get("contextUsage") is not None:
                    used = antigravity_usage(provider_payload, started, now)
                elif native_id:
                    used = antigravity_transcript_usage(Path(db).parent, native_id, started, now)
                else:
                    used = None
            else:
                used = None
            return used, native_id
        except (TypeError, ValueError):
            pass
    return None, None


def session(db, thread, provider=None):
    """Return the active native session and its verified fresh-context self-send, if any."""
    snapshot = current_row(db, thread, SESSION_QUERY)
    if not snapshot:
        return None, None
    native, message, fresh, host = snapshot
    if not isinstance(native, str) or not native or (provider and host != provider):
        return None, None
    return native, message if fresh and isinstance(message, str) else None


def refresh_sent(db, thread, request_id, *, ended_only=False):
    """Return whether the checkpoint's self-send exists, or None if the projection is unreadable."""
    suffix = f":thread-send:{request_id}"
    ended = "AND r.status IN ('completed','failed','interrupted','cancelled','rolled_back')" if ended_only else ""
    query = f"""
    SELECT EXISTS (SELECT 1 FROM orchestration_v2_projection_runs r
     WHERE r.thread_id=? {ended}
       AND json_type(r.payload_json,'$.freshContext')='true'
       AND substr(json_extract(r.payload_json,'$.userMessageId'),-length(?))=?
       AND {SELF_SEND})
    """
    row = current_row(db, thread, query, suffix, suffix)
    return bool(row[0]) if row is not None else None
