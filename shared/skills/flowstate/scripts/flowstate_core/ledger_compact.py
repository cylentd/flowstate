"""Prune dead Git baselines, archive aged closed history to JSONL, and maintain a fast sidecar index."""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .aliases import canon
from .conductor_registry import Fail, session_tokens
from .constants import INDEX_MIN_LEDGER_BYTES

BASELINE_FIELD = "git_metadata"
BUILDER_KINDS = frozenset({"build", "design"})
CLOSED_ITEM_STATES = frozenset({"landed", "dropped"})
LIVE_OUTCOMES = frozenset({"open", "expired"})
INDEX_FILENAME = "ledger.index.json"
ARCHIVE_FILENAME = "ledger.archive.jsonl"
INDEX_KEYS = ("conductors", "coordinators", "executives", "coordinator_bindings", "settled", "aliases")


def _verified_tree_exists(row: dict[str, Any]) -> bool:
    if row.get("isolated"):
        observed = row.get("observed")
        if not isinstance(observed, dict):
            return False
        tree = str(observed.get("tree") or "").strip()
        return bool(tree) and os.path.exists(tree)
    identity = row.get("observed") or row.get("expected") or {}
    tree = str(identity.get("tree") or "").strip()
    return bool(tree) and os.path.exists(tree)


def _closed_item_keys(data: dict[str, Any]) -> set[tuple[str, str]]:
    return {
        (canon(data, item.get("repo")), str(item.get("id")))
        for item in (data.get("items") or [])
        if isinstance(item, dict) and item.get("state") in CLOSED_ITEM_STATES
    }


def _attempt_item_key(data: dict[str, Any], row: dict[str, Any]) -> tuple[str, str]:
    scope = canon(data, (row.get("expected") or {}).get("scope"))
    return scope, str(row.get("item", row.get("task", "")))


def _parse_iso(stamp: Any) -> datetime | None:
    if not isinstance(stamp, str) or not stamp.strip():
        return None
    try:
        parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def prune_dead_baselines(data: dict[str, Any], *, check_trees: bool = False) -> int:
    """Drop `git_metadata` from finalized non-builder, non-accepted, or already-landed attempts."""
    attempts = data.get("attempts")
    if not isinstance(attempts, dict) or not attempts:
        return 0
    closed_items = _closed_item_keys(data)
    pruned = 0
    for row in attempts.values():
        if not isinstance(row, dict) or BASELINE_FIELD not in row:
            continue
        outcome = row.get("outcome")
        if outcome in LIVE_OUTCOMES:
            continue
        keep = (
            outcome == "accepted"
            and row.get("kind") in BUILDER_KINDS
            and _attempt_item_key(data, row) not in closed_items
            and (not check_trees or _verified_tree_exists(row))
        )
        if not keep:
            row.pop(BASELINE_FIELD, None)
            pruned += 1
    return pruned


def archive_path(ledger_file: Path) -> Path:
    return ledger_file.with_name(ARCHIVE_FILENAME)


def _existing_archive_keys(target: Path) -> set[tuple[str, str]]:
    if not target.is_file():
        return set()
    keys: set[tuple[str, str]] = set()
    try:
        with target.open("r", encoding="utf-8") as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                if isinstance(row, dict) and row.get("kind") and row.get("id"):
                    keys.add((str(row["kind"]), str(row["id"])))
    except (OSError, ValueError):
        return keys
    return keys


def _needs_worktree_retention(data: dict[str, Any], row: dict[str, Any], closed_items: set[tuple[str, str]]) -> bool:
    if row.get("outcome") not in ("accepted", "expired") or row.get("kind") not in BUILDER_KINDS:
        return False
    if _attempt_item_key(data, row) in closed_items:
        return False
    return _verified_tree_exists(row)


def _rotation_stamp(row: dict[str, Any], settled: dict[str, Any], *, is_coordinator_rot: bool) -> datetime | None:
    abandoned = row.get("abandoned")
    abandoned_at = abandoned.get("at") if isinstance(abandoned, dict) else abandoned
    if is_coordinator_rot:
        old_settled = (settled.get(row.get("old")) or {}).get("settled") if isinstance(settled, dict) else None
        return _parse_iso(abandoned_at or old_settled or row.get("created"))
    return _parse_iso(row.get("restored") or row.get("restored_in_place") or abandoned_at or row.get("created"))


def _collect_archivable(data: dict[str, Any], cutoff: datetime) -> list[tuple[str, str, str, dict[str, Any]]]:
    evicted: list[tuple[str, str, str, dict[str, Any]]] = []
    attempts = data.get("attempts") or {}
    closed_items = _closed_item_keys(data)
    referenced_builders = {
        str(r.get("builder_attempt"))
        for r in attempts.values()
        if isinstance(r, dict) and r.get("outcome") in LIVE_OUTCOMES and r.get("builder_attempt")
    }
    for key, row in list(attempts.items()):
        if not isinstance(row, dict) or row.get("outcome") == "open" or key in referenced_builders:
            continue
        if row.get("outcome") == "expired" and _attempt_item_key(data, row) not in closed_items:
            continue
        stamp = _parse_iso(row.get("closed") or row.get("started"))
        if stamp is not None and stamp < cutoff and not _needs_worktree_retention(data, row, closed_items):
            evicted.append(("attempts", "attempt", str(key), row))
    live_tokens = set(data.get("coordinators") or {})
    for entry in (data.get("conductors") or {}).values():
        live_tokens.update(session_tokens(entry))
    settled = data.get("settled") or {}
    for key, row in list((data.get("lead_rotations") or {}).items()):
        if not isinstance(row, dict) or row.get("old") in live_tokens or row.get("new") in live_tokens:
            continue
        done = bool(row.get("restored") or row.get("restored_in_place") or row.get("abandoned"))
        stamp = _rotation_stamp(row, settled, is_coordinator_rot=False)
        if done and stamp is not None and stamp < cutoff:
            evicted.append(("lead_rotations", "lead_rotation", str(key), row))
    for key, row in list((data.get("coordinator_rotations") or {}).items()):
        if not isinstance(row, dict) or row.get("old") in live_tokens or row.get("new") in live_tokens:
            continue
        done = row.get("status") == "transferred" or bool(row.get("abandoned"))
        stamp = _rotation_stamp(row, settled, is_coordinator_rot=True)
        if done and stamp is not None and stamp < cutoff:
            evicted.append(("coordinator_rotations", "coordinator_rotation", str(key), row))
    return evicted


def archive_aged_records(
    data: dict[str, Any],
    ledger_file: Path,
    *,
    archive_days: int | None,
    now_dt: datetime | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    counts = {"archived_attempts": 0, "archived_settled": 0, "archived_rotations": 0}
    if archive_days is None:
        return counts
    if archive_days < 1:
        raise Fail("--archive-days must be at least 1", 2)
    now_utc = now_dt or datetime.now(timezone.utc)
    cutoff = now_utc - timedelta(days=archive_days)
    evicted = _collect_archivable(data, cutoff)
    for _, kind, _, _ in evicted:
        bucket = "archived_attempts" if kind == "attempt" else "archived_settled" if kind == "settled" else "archived_rotations"
        counts[bucket] += 1
    if dry_run or not evicted:
        return counts
    target = archive_path(ledger_file)
    seen = _existing_archive_keys(target)
    stamp = now_utc.isoformat(timespec="seconds").replace("+00:00", "Z")
    new_lines = [
        json.dumps({"archived_at": stamp, "kind": kind, "id": key, "record": row}, ensure_ascii=False)
        for _, kind, key, row in evicted
        if (kind, key) not in seen
    ]
    if new_lines:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as stream:
            stream.write("\n".join(new_lines) + "\n")
            stream.flush()
    for map_key, _, key, _ in evicted:
        (data.get(map_key) or {}).pop(key, None)
    return counts


def load_archived_attempts(ledger_file: Path, task: str) -> dict[str, dict[str, Any]]:
    target = archive_path(ledger_file)
    if not target.is_file():
        return {}
    found: dict[str, dict[str, Any]] = {}
    try:
        with target.open("r", encoding="utf-8") as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                entry = json.loads(line)
                record = entry.get("record") if isinstance(entry, dict) else None
                if (
                    isinstance(entry, dict)
                    and entry.get("kind") == "attempt"
                    and isinstance(record, dict)
                    and str(record.get("task")) == str(task)
                ):
                    found[str(entry["id"])] = record
    except (OSError, ValueError):
        return found
    return found


def index_path(ledger_file: Path) -> Path:
    return ledger_file.with_name(INDEX_FILENAME)


def write_index(data: dict[str, Any], ledger_file: Path, *, force: bool = False) -> None:
    """Write an atomic sidecar index when ledger_file is >= 64 KB, forced, or already indexed."""
    target = index_path(ledger_file)
    tmp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
    try:
        st = ledger_file.stat()
        if not (force or target.is_file() or st.st_size >= INDEX_MIN_LEDGER_BYTES):
            return
        payload = {
            "ledger_size": st.st_size,
            "ledger_mtime_ns": st.st_mtime_ns,
            **{key: data.get(key, {}) for key in INDEX_KEYS},
        }
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, target)
    except OSError:
        tmp.unlink(missing_ok=True)


def load_index(ledger_file: Path) -> dict[str, Any]:
    """Read the fast sidecar index when coherent with ledger_file, else load full ledger_file."""
    from . import ledger_io

    st = ledger_file.stat()
    sidecar = index_path(ledger_file)
    try:
        parsed = json.loads(sidecar.read_text(encoding="utf-8"))
        if (
            isinstance(parsed, dict)
            and parsed.get("ledger_size") == st.st_size
            and parsed.get("ledger_mtime_ns") == st.st_mtime_ns
        ):
            parsed.setdefault("conductors", {})
            return parsed
    except (OSError, ValueError):
        return ledger_io.load(ledger_file)
    return ledger_io.load(ledger_file)


def _projected_bytes(data: dict[str, Any], archive_days: int | None, ledger_file: Path) -> int:
    if archive_days is None:
        return len(json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))
    cutoff = datetime.now(timezone.utc) - timedelta(days=archive_days)
    evicted = {(m, k) for m, _, k, _ in _collect_archivable(data, cutoff)}
    clone = dict(data)
    for map_key in ("attempts", "lead_rotations", "coordinator_rotations"):
        if isinstance(clone.get(map_key), dict):
            clone[map_key] = {k: v for k, v in clone[map_key].items() if (map_key, str(k)) not in evicted}
    return len(json.dumps(clone, indent=2, ensure_ascii=False).encode("utf-8"))


def register(sub, locked, load, save, ledger_path_fn) -> None:
    def execute(args) -> int:
        path = ledger_path_fn()
        if args.dry_run:
            before_bytes = path.stat().st_size if path.is_file() else 0
            data = load()
            pruned = prune_dead_baselines(data, check_trees=True)
            archived = archive_aged_records(data, path, archive_days=args.archive_days, dry_run=True)
            after_bytes = _projected_bytes(data, args.archive_days, path) if before_bytes else 0
        else:
            with locked():
                before_bytes = path.stat().st_size if path.is_file() else 0
                data = load()
                pruned = prune_dead_baselines(data, check_trees=True)
                archived = archive_aged_records(data, path, archive_days=args.archive_days, dry_run=False)
                save(data)
                write_index(data, path, force=True)
                after_bytes = path.stat().st_size if path.is_file() else 0
        saved = max(0, before_bytes - after_bytes)
        result = {
            "dry_run": bool(args.dry_run),
            "pruned_baselines": pruned,
            **archived,
            "before_bytes": before_bytes,
            "after_bytes": after_bytes,
            "saved_bytes": saved,
        }
        if args.json:
            print(json.dumps(result))
        else:
            mode = "dry-run" if args.dry_run else "compacted"
            arch_total = sum(archived.values())
            print(f"{mode}: pruned {pruned} baseline(s), archived {arch_total} aged record(s), saved {saved} bytes")
        return 0

    cmd = sub.add_parser("compact-ledger", help="prune dead git_metadata, archive aged history, and refresh sidecar index")
    cmd.add_argument("--archive-days", type=int, help="move closed attempts and retired rotations older than N days to ledger.archive.jsonl")
    cmd.add_argument("--dry-run", action="store_true", help="estimate space savings without writing ledger.json")
    cmd.add_argument("--json", action="store_true", help="print machine-readable compaction stats")
    cmd.set_defaults(func=execute)
