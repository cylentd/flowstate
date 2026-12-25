"""Read local token telemetry for Looks without exporting transcripts or calling models."""
import json
import os
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock, Thread
from time import monotonic

from looks_api import iso, parse_time


WINDOW = timedelta(days=1)
REFRESH_TTL_S = 60  # collapse simultaneous Looks refreshes into one local scan per minute
RETRY_DELAY_S = 5  # let an unavailable local source recover before launching another scan
OUTLIER_LIMIT = 10  # keep the largest receipts on one short list per provider
KINDS = ("input", "cache_read", "cache_write", "output")
CODEX_FIELDS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")
CLAUDE_FIELDS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")
ANTIGRAVITY_FIELDS = ("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens")
PROVIDERS = {"codex": "codex", "claudeAgent": "claude", "claudeCredits": "claude", "claude": "claude",
             "antigravity": "antigravity"}
NATIVE_THREADS = """
    SELECT provider, thread_id, json_extract(payload_json, '$.nativeThreadRef.nativeId')
    FROM orchestration_v2_projection_provider_threads
    WHERE provider IN ('codex', 'claudeAgent', 'claudeCredits', 'antigravity')
      AND json_extract(payload_json, '$.nativeThreadRef.strength') = 'strong'
"""
_read_lock = Lock()
_refreshes = {}
ROLLOUT_SESSION = re.compile(r"(?i)([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$")


@dataclass(frozen=True)
class Sample:
    stamp: str
    provider: str
    model: str | None
    session: str | None
    input: int
    cache_read: int
    cache_write: int
    output: int


@dataclass(frozen=True)
class NativeCache:
    loaded_at: float
    samples: tuple
    sessions: dict
    files: dict


@dataclass
class NativeRefresh:
    snapshot: NativeCache | None = None
    running: bool = False
    retry_at: float | None = None


def utc_now():
    return datetime.now(timezone.utc)


def token_count(value):
    return type(value) is int and value >= 0


def counts(usage, fields):
    if not isinstance(usage, dict) or "input_tokens" not in usage or "output_tokens" not in usage:
        return None
    values = tuple(usage.get(field, 0) for field in fields)
    return values if all(map(token_count, values)) else None


def object_field(row, field):
    value = row.get(field)
    return value if isinstance(value, dict) else {}


def label(value):
    return value if isinstance(value, str) and value else None


def codex_samples(events, session):
    """Use cumulative deltas. Rate-limit-only and repeated snapshots carry no usage."""
    previous = None
    model = None
    for event in events:
        payload = object_field(event, "payload")
        if event.get("type") == "turn_context":
            model = label(payload.get("model"))
        if payload.get("type") != "token_count":
            continue
        info = object_field(payload, "info")
        total = counts(info.get("total_token_usage"), CODEX_FIELDS)
        if total is None or not event.get("timestamp"):
            continue
        if previous is None:
            delta = counts(info.get("last_token_usage"), CODEX_FIELDS) or total
        else:
            delta = tuple(new - old for new, old in zip(total, previous))
        previous = total
        raw, cached, written, output = delta
        if any(delta) and all(map(token_count, delta)) and raw >= cached + written:
            yield Sample(event["timestamp"], "codex", model, session, raw - cached - written, cached, written, output)


def claude_messages(events):
    """Claude usage belongs to a message id, including messages in subagent transcripts."""
    for event in events:
        if event.get("type") != "assistant":
            continue
        message = object_field(event, "message")
        key = label(message.get("id")) or label(event.get("uuid"))
        values = counts(message.get("usage"), CLAUDE_FIELDS)
        stamp = event.get("timestamp")
        if values is not None and any(values) and stamp:
            yield key, Sample(stamp, "claude", label(message.get("model")), label(event.get("sessionId")), *values)


def antigravity_samples(events, session):
    """Antigravity PLANNER_RESPONSE events carry per-step uncached input, cache read, and output tokens."""
    seen_steps = set()
    for event in events:
        if event.get("type") != "PLANNER_RESPONSE":
            continue
        step = event.get("step_index")
        if step is not None:
            if step in seen_steps:
                continue
            seen_steps.add(step)
        values = counts(event, ANTIGRAVITY_FIELDS)
        stamp = event.get("created_at")
        if values is not None and any(values) and stamp:
            yield Sample(stamp, "antigravity", label(event.get("model")), session, *values)


def unique_messages(messages, seen):
    for key, sample in messages:
        if key not in seen:
            if key:
                seen.add(key)
            yield sample


def events(path, markers):
    with path.open("rb") as handle:
        for line in handle:
            if not any(marker in line for marker in markers):
                continue
            try:
                event = json.loads(line)
            except (ValueError, UnicodeError):
                continue  # includes a partially appended line
            if isinstance(event, dict):
                yield event


def file_version(path, cutoff):
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size) if stat.st_mtime >= cutoff.timestamp() else None


def read_codex(path):
    match = ROLLOUT_SESSION.search(path.stem)
    yield from codex_samples(events(path, (b'"token_count"', b'"turn_context"')), match[1] if match else None)


def read_claude(path):
    yield from claude_messages(events(path, (b'"assistant"',)))


def read_antigravity(path):
    session = path.parents[2].name if len(path.parents) >= 3 else None  # magic-ok: brain/<conv>/.system_generated/logs/transcript.jsonl
    yield from antigravity_samples(events(path, (b'"PLANNER_RESPONSE"',)), session)


def read_files(paths, cutoff, parse, prior, current):
    for path in sorted(paths):
        version = file_version(path, cutoff)
        if version is None:
            continue
        cached = prior.get(path)
        if cached is None or cached[0] != version:
            try:
                cached = (version, tuple(parse(path)))
            except OSError:
                continue  # retry an unreadable file even when its version stays the same
        current[path] = cached
        yield from cached[1]


def telemetry_roots(profile):
    codex = Path(os.environ.get("CODEX_HOME") or profile / ".codex")
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or profile / ".claude") / "projects"
    antigravity = Path(
        os.environ.get("ANTIGRAVITY_DATA_DIR") or profile / ".t3" / "userdata" / "providers" / "antigravity"
    )
    return codex, claude, antigravity


def _antigravity_transcripts(root):
    if root is None or not root.is_dir():
        return ()
    found = set(root.glob("*/antigravity-acp/brain/*/.system_generated/logs/transcript.jsonl"))
    found.update(root.glob("brain/*/.system_generated/logs/transcript.jsonl"))
    return sorted(found)


def native_samples(profile, cutoff, prior, current, *, roots=None):
    resolved = roots if roots is not None else telemetry_roots(profile)
    codex, claude = resolved[0], resolved[1]
    antigravity = resolved[2] if len(resolved) > 2 else None
    rollouts = {path.name: path for path in (codex / "archived_sessions").glob("rollout-*.jsonl")}
    # An open rollout takes precedence over an archive copy of the same file. Old rollouts can be appended to.
    rollouts.update((path.name, path) for path in (codex / "sessions").glob("*/*/*/rollout-*.jsonl"))
    yield from read_files(rollouts.values(), cutoff, read_codex, prior, current)
    messages = read_files(claude.rglob("*.jsonl"), cutoff, read_claude, prior, current)
    yield from unique_messages(messages, set())
    if antigravity is not None:
        yield from read_files(_antigravity_transcripts(antigravity), cutoff, read_antigravity, prior, current)


def session_threads(profile):
    db = profile / ".t3" / "userdata" / "statev2.sqlite"
    sessions = defaultdict(set)
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0)) as connection:
            for provider, thread, session in connection.execute(NATIVE_THREADS):
                if session:
                    sessions[PROVIDERS[provider], session].add(thread)
    except sqlite3.Error:
        return {}
    return sessions


def attempt_index(attempts):
    index = defaultdict(list)
    for row in attempts.values():
        started = parse_time(row.get("started"))
        end = parse_time(row.get("delivered") or row.get("closed"))
        thread = row.get("delivered_thread")
        if thread and started and end and row.get("stage"):
            index[PROVIDERS.get(row.get("provider")), thread].append((started, end, row["stage"]))
    return index


def stage_for(sample, index, sessions):
    threads = sessions.get((sample.provider, sample.session), ())
    if len(threads) != 1:
        return None
    stamp = parse_time(sample.stamp)
    rows = index.get((sample.provider, next(iter(threads))), ())
    matches = [stage for start, end, stage in rows if start <= stamp <= end]
    return matches[0] if len(matches) == 1 else None


def hourly_totals(samples, index, sessions, cutoff, now):
    totals = defaultdict(lambda: dict.fromkeys(KINDS, 0))
    for sample in samples:
        stamp = parse_time(sample.stamp)
        if stamp is None or not cutoff <= stamp <= now:
            continue
        hour = iso(stamp.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0))
        stage = stage_for(sample, index, sessions)
        bucket = totals[hour, sample.provider, sample.model, stage]
        for kind in KINDS:
            bucket[kind] += getattr(sample, kind)
    return [dict(hour=h, provider=p, model=m, stage=s, **values)
            for (h, p, m, s), values in sorted(totals.items(), key=lambda entry: tuple(x or "" for x in entry[0]))]


def _antigravity_transcript_tokens(ag_root, native_id):
    if not native_id or ag_root is None or not ag_root.is_dir():
        return None
    patterns = (
        f"*/antigravity-acp/brain/{native_id}/.system_generated/logs/transcript.jsonl",
        f"brain/{native_id}/.system_generated/logs/transcript.jsonl",
    )
    for pattern in patterns:
        for path in ag_root.glob(pattern):
            try:
                total = sum(s.input + s.cache_read + s.cache_write + s.output for s in read_antigravity(path))
            except OSError:
                continue
            if total > 0:
                return total
    return None


def resolve_attempt_tokens(profile, attempts):
    """Fill missing attempt token counts from T3 provider threads and Antigravity transcripts."""
    missing = {
        attempt_id: row.get("delivered_thread")
        for attempt_id, row in (attempts or {}).items()
        if isinstance(row, dict) and not token_count(row.get("tokens")) and label(row.get("delivered_thread"))
    }
    if not missing:
        return {}
    db = Path(profile) / ".t3" / "userdata" / "statev2.sqlite"
    if not db.is_file():
        return {}
    ag_root = telemetry_roots(Path(profile))[2]
    by_thread = {}
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0)) as connection:
            for thread in set(missing.values()):
                best_used = 0
                native_id = None
                for (raw_payload,) in connection.execute(
                    "SELECT payload_json FROM orchestration_v2_projection_provider_threads WHERE thread_id = ?",
                    (thread,),
                ):
                    try:
                        payload = json.loads(raw_payload) if isinstance(raw_payload, str) else {}
                    except ValueError:
                        continue
                    ref = object_field(payload, "nativeThreadRef")
                    if label(ref.get("nativeId")):
                        native_id = ref["nativeId"]
                    used = object_field(payload, "contextUsage").get("usedTokens")
                    if token_count(used) and used > best_used:
                        best_used = used
                transcript_total = _antigravity_transcript_tokens(ag_root, native_id)
                if transcript_total is not None:
                    by_thread[thread] = transcript_total
                elif best_used > 0:
                    by_thread[thread] = best_used
    except sqlite3.Error:
        return {}
    return {aid: by_thread[thread] for aid, thread in missing.items() if thread in by_thread}


def attempt_outliers(attempts, cutoff, now, *, resolved_tokens=None):
    known = defaultdict(list)
    unknown = defaultdict(int)
    resolved = resolved_tokens or {}
    for attempt, row in attempts.items():
        closed = parse_time(row.get("closed"))
        if closed is None or not cutoff <= closed <= now:
            continue
        provider = PROVIDERS.get(row.get("provider"), row.get("provider") or "unknown")
        tokens = row.get("tokens")
        if not token_count(tokens):
            tokens = resolved.get(attempt)
        if token_count(tokens):
            known[provider].append(dict(attempt=attempt, provider=provider, model=row.get("model"),
                                        stage=row.get("stage"), tokens=tokens))
        else:
            unknown[provider] += 1
    largest = [row for p in sorted(known) for row in sorted(known[p], key=lambda r: -r["tokens"])[:OUTLIER_LIMIT]]
    return largest, {provider: len(rows) for provider, rows in known.items()}, dict(unknown)


def refresh_failed(refresh):
    with _read_lock:
        refresh.snapshot = None
        refresh.running = False
        refresh.retry_at = monotonic() + RETRY_DELAY_S


def refresh_native(refresh, profile, roots, cutoff, prior):
    files = {}
    try:
        samples = tuple(native_samples(profile, cutoff, prior, files, roots=roots))
        sessions = session_threads(profile)
    except Exception:
        # Errors from local telemetry may contain paths or log content.
        refresh_failed(refresh)
        return
    with _read_lock:
        refresh.snapshot = NativeCache(monotonic(), samples, sessions, files)
        refresh.retry_at = None
        refresh.running = False


def native_snapshot(profile, cutoff):
    roots = telemetry_roots(profile)
    with _read_lock:
        refresh = _refreshes.setdefault((profile, *roots), NativeRefresh())
        snapshot = refresh.snapshot
        clock = monotonic()
        if refresh.retry_at is not None and clock < refresh.retry_at:
            return "unavailable", None
        status = "refreshing" if snapshot else "pending"
        if refresh.running:
            return status, snapshot
        if snapshot and clock - snapshot.loaded_at < REFRESH_TTL_S:
            return "ready", snapshot
        refresh.running = True
        refresh.retry_at = None

    prior = snapshot.files if snapshot else {}
    try:
        Thread(target=refresh_native, args=(refresh, profile, roots, cutoff, prior), daemon=True).start()
    except RuntimeError:
        refresh_failed(refresh)
        return "unavailable", None
    return status, snapshot


def build_usage(profile, attempts, now):
    cutoff = now - WINDOW
    status, snapshot = native_snapshot(profile, cutoff)
    hourly = hourly_totals(snapshot.samples, attempt_index(attempts), snapshot.sessions, cutoff, now) if snapshot else []
    resolved = resolve_attempt_tokens(profile, attempts)
    outliers, recorded, unknown = attempt_outliers(attempts, cutoff, now, resolved_tokens=resolved)
    return dict(from_time=iso(cutoff), through=iso(now), native_status=status, hourly=hourly, outliers=outliers,
                recorded_attempts=recorded, unknown_attempts=unknown, quota_points=None)
