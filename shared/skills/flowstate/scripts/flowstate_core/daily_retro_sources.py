"""Read the wake observation log and reviewer verdict files for `daily-retro`, keeping what was missed."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
from typing import Any

from .self_pull import _parse_utc

OBSERVATION_MARKER = "ledger-observation (not a confirmed missed delivery): "
LOOKUP_FAILED_MARKER = "lookup-unavailable: "
RUN_MARKER = "run: "
STATE_RESET_MARKER = "state-reset: "
WAKE_SENT = re.compile(r"wake-sent: (?:orchestrator|ea) t3:\S+ rows=[1-9][0-9]*")
# Three runs of the 20-minute coordinator-idle-wake job (scripts/jobs.ps1); longest real gap: 22 min, 2026-12-26.
MAX_RUN_GAP = timedelta(minutes=60)

MISSING_WAKE_LOG = "wake observation log (--wake-log from coordinator_idle_wake.py --detect-only)"
MISSING_WAKE_LOOKUP = "wake log recorded failed lookup (lookup-unavailable) in window"
MISSING_WAKE_MALFORMED = "wake log contains malformed entry in window"
MISSING_WAKE_EMPTY = "wake log has no recorded runs"
MISSING_WAKE_COVERAGE = "wake log starts after the window began"
MISSING_WAKE_GAP = "wake detector did not run for part of the window"
MISSING_VERDICTS = "verdict files (~/.agent-land/verdicts or --verdicts-dir)"
MISSING_UNREADABLE_VERDICTS = "unreadable verdict file(s)"


@dataclass(frozen=True)
class WakeLog:
    observations: list[tuple[datetime, dict[str, Any]]]
    failed_lookups: list[datetime | None]
    malformed: list[datetime | None]
    runs: list[datetime]
    started: datetime | None


def _observation(payload: str) -> dict[str, Any] | None:
    try:
        row = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(row, dict):
        return None
    named = all(isinstance(row.get(key), str) and row[key].strip() for key in ("kind", "scope"))
    return row if named else None


def read_wake_log(wake_log: Path | None) -> WakeLog | None:
    if wake_log is None or not wake_log.is_file():
        return None
    try:
        lines = wake_log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    observations: list[tuple[datetime, dict[str, Any]]] = []
    failed_lookups: list[datetime | None] = []
    malformed: list[datetime | None] = []
    stamps: list[datetime] = []
    seen_stamp = False
    runs: list[datetime] = []
    for line in lines:
        if not line.strip():
            continue
        stamp_text, sep, body = line.partition(" ")
        stamp = _parse_utc(stamp_text) if sep else None
        if stamp is None:
            # Send mode wrote bare lines; in an append-only log, those before the first stamp predate its coverage.
            if seen_stamp:
                malformed.append(None)
            continue
        seen_stamp = True
        # send_claimed records a send attempt. Only the separate run line proves detector coverage.
        if WAKE_SENT.fullmatch(body):
            continue
        stamps.append(stamp)
        if body.startswith(LOOKUP_FAILED_MARKER):
            failed_lookups.append(stamp)
        elif body.startswith(RUN_MARKER):
            runs.append(stamp)
        elif body.startswith(OBSERVATION_MARKER) and (row := _observation(body[len(OBSERVATION_MARKER):])):
            observations.append((stamp, row))
        elif not body.startswith(STATE_RESET_MARKER):
            malformed.append(stamp)
    return WakeLog(observations, failed_lookups, malformed, runs, min(stamps, default=None))


def _unwatched(runs: list[datetime], cutoff: datetime, now: datetime) -> bool:
    points = [cutoff, *sorted(run for run in runs if cutoff <= run <= now), now]
    return any(later - earlier > MAX_RUN_GAP for earlier, later in zip(points, points[1:]))


def wake_window_issue(wake_log: WakeLog | None, cutoff: datetime, now: datetime) -> str | None:
    """Why the log cannot account for every stall in [cutoff, now], or None when it can."""
    if wake_log is None:
        return MISSING_WAKE_LOG
    if any(ts is None or cutoff <= ts <= now for ts in wake_log.failed_lookups):
        return MISSING_WAKE_LOOKUP
    if any(ts is None or cutoff <= ts <= now for ts in wake_log.malformed):
        return MISSING_WAKE_MALFORMED
    if not wake_log.runs and not wake_log.observations:
        return MISSING_WAKE_EMPTY
    if wake_log.started is None or wake_log.started > cutoff:
        return MISSING_WAKE_COVERAGE
    if _unwatched(wake_log.runs, cutoff, now):
        return MISSING_WAKE_GAP
    return None


def _verdict(path: Path) -> dict[str, Any] | None:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or _parse_utc(record.get("time")) is None:
        return None
    return record


def read_verdicts_source(verdicts_dir: Path | None) -> tuple[list[dict[str, Any]], str | None]:
    """(readable verdicts, why they are not the whole set)."""
    home = Path(os.environ.get("AGENT_LAND_HOME") or Path.home() / ".agent-land")
    try:
        paths = sorted(path for path in (verdicts_dir or home / "verdicts").iterdir() if path.suffix == ".json")
    except OSError:
        return [], MISSING_VERDICTS
    loaded = [(path.name, _verdict(path)) for path in paths]
    records = [record for _, record in loaded if record is not None]
    unreadable = [name for name, record in loaded if record is None]
    if unreadable:
        return records, f"{MISSING_UNREADABLE_VERDICTS}: {len(unreadable)}, first {unreadable[0]}"
    return records, None
