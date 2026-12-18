"""Attribute a completed T3 worker turn without recording its transcript."""
import json
import os
import sqlite3
from contextlib import closing
from itertools import islice
from pathlib import Path
from uuid import UUID

from .attempt_usage import usage_counts
from .codex_context import projection_path, timestamp
from .conductor_registry import Fail


TURN_QUERY = """
SELECT r.run_id, json_extract(v.payload_json, '$.nativeTurnRef.nativeId'),
       r.requested_at, v.started_at, v.completed_at
FROM orchestration_v2_projection_provider_threads p
JOIN orchestration_v2_projection_provider_turns v USING (thread_id, provider_thread_id)
JOIN orchestration_v2_projection_run_attempts a
  ON a.attempt_id=v.run_attempt_id AND a.thread_id=p.thread_id
  AND a.provider_thread_id=p.provider_thread_id
JOIN orchestration_v2_projection_runs r
  ON r.run_id=a.run_id AND r.thread_id=p.thread_id AND r.provider_thread_id=p.provider_thread_id
WHERE p.thread_id=:thread AND p.provider='codex'
  AND r.status=:status AND v.status=:status
  AND json_extract(p.payload_json, '$.nativeThreadRef.strength')='strong'
  AND json_extract(p.payload_json, '$.nativeThreadRef.nativeId')=:session
  AND json_extract(v.payload_json, '$.nativeTurnRef.strength')='strong'
  AND (:turn IS NULL OR json_extract(v.payload_json, '$.nativeTurnRef.nativeId')=:turn)
  AND NOT EXISTS (
    SELECT 1 FROM orchestration_v2_projection_run_attempts other
    WHERE other.run_id=r.run_id AND other.attempt_id<>a.attempt_id
  )
  AND NOT EXISTS (
    SELECT 1 FROM orchestration_v2_projection_provider_turns other
    WHERE other.run_attempt_id=a.attempt_id AND other.provider_turn_id<>v.provider_turn_id
  )
LIMIT 2
"""


def canonical_id(value):
    return isinstance(value, str) and str(UUID(value)) == value


def projected_turn(thread, session, status, turn=None):
    try:
        if not thread or not canonical_id(session):
            return None
        db = projection_path().resolve().as_uri()
        with closing(sqlite3.connect(f"{db}?mode=ro", uri=True, timeout=1)) as conn:
            rows = conn.execute(TURN_QUERY, dict(thread=thread, session=session, status=status, turn=turn)).fetchall()
        if len(rows) == 1 and canonical_id(rows[0][1]):
            return rows[0]
    except (OSError, sqlite3.Error, ValueError):
        pass
    return None


def current_worker():
    thread, session = os.environ.get("T3CODE_THREAD_ID"), os.environ.get("CODEX_THREAD_ID")
    active = projected_turn(thread, session, "running")
    if active:
        return dict(thread=thread, session=session, run=active[0], turn=active[1])
    return None


def completed_worker(row, worker):
    link = projected_turn(worker["thread"], worker["session"], "completed", worker["turn"])
    if not link or link[0] != worker["run"]:
        return False
    requested, begun, completed = map(timestamp, link[2:])
    started, delivered = timestamp(row["started"]), timestamp(row["delivered"])
    # Receipt timestamps are stored to the second.
    return (all((requested, begun, completed, started, delivered))
            and started <= requested <= begun
            and begun.replace(microsecond=0) <= delivered <= completed)


def unique_owner(rows, worker):
    identity = worker["session"], worker["turn"]
    bindings = (row.get("codex_worker") or {} for row in rows.values())
    return sum((value.get("session"), value.get("turn")) == identity for value in bindings) == 1


def rollout_usage(path, worker):
    session, turn = worker["session"], worker["turn"]
    active_turn = None
    final_answer = False
    usage = None
    with path.open(encoding="utf-8") as source:
        header = json.loads(next(source))
        if header["type"] != "session_meta" or header["payload"]["id"] != session:
            return None
        for line in source:
            entry = json.loads(line)
            if not isinstance(entry, dict):
                return None
            payload = entry.get("payload")
            if not isinstance(payload, dict):
                continue
            kind = entry["type"]
            event = payload.get("type")
            if kind == "event_msg" and event == "task_started":
                active_turn = payload.get("turn_id")
                final_answer = False
                usage = None
            if active_turn != turn:
                continue
            if kind == "response_item":
                final_answer = (event == "message" and payload.get("role") == "assistant"
                                and payload.get("phase") == "final_answer")
                usage = None
            if payload.get("turn_id") != turn:
                continue
            if kind == "token_usage_record":
                if (payload.get("thread_id"), payload.get("session_id"), payload.get("root_turn_id")) != (
                    session, session, turn
                ):
                    return None
                # A subtotal before the final answer cannot cover that response.
                if final_answer:
                    usage = payload.get("turn_token_usage")
            elif kind == "event_msg" and event == "task_complete":
                return usage_counts("codex", usage) if usage is not None else None
    return None


def capture(rows, row):
    worker = row.get("codex_worker")
    if not worker or not row.get("codex_delivery") or not unique_owner(rows, worker):
        return None
    if not completed_worker(row, worker):
        return None
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        matching = list(islice((home / "sessions").rglob(f"rollout-*-{worker['session']}.jsonl"), 2))
        if len(matching) == 1:
            return rollout_usage(matching[0], worker)
    except (OSError, ValueError, TypeError, KeyError, StopIteration, Fail):
        pass
    return None
