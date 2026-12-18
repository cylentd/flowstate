"""Read-only Project Dashboard data: GET /__looks/dashboard.

Combines Flowstate's scoped dashboard_metrics contract (#1306) with exact-head
verdict joins and 24h / 7d Quota & Burn rollups. Read-only, no model calls,
and preserves the same redaction boundary as looks_status.py.
"""
import importlib
import json
import os
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import looks_api
import looks_status
import looks_usage

WINDOW_DAYS = 7
HOURS_24 = timedelta(hours=24)
DAYS_7 = timedelta(days=7)
ONE_DAY = timedelta(days=1)
ONE_WEEK = timedelta(weeks=1)
MODEL_CONCENTRATION_THRESHOLD = 0.80
REWORK_WARNING_THRESHOLD = 0.25
PERCENT = 100
CANONICAL_STAGES = ("build", "review", "qa", "design")
FAILED_OUTCOMES = frozenset(("failed", "rejected", "expired", "error"))
SUCCESS_OUTCOMES = frozenset(("accepted", "passed", "ok"))
PROVIDER_NAMES = {"codex": "codex", "claudeAgent": "claude", "claude": "claude", "antigravity": "antigravity"}
_GOAL_SLUG_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def _module(name):
    looks_api.ledger()  # puts shared/skills/flowstate/scripts on sys.path
    return importlib.import_module(name)


def _canon_repo(value):
    if not isinstance(value, str) or not value.strip():
        return None
    norm = os.path.normpath(value.strip()).replace("\\", "/").removesuffix("/.git")
    return norm.casefold()


def _normalize_provider(value):
    if not isinstance(value, str) or not value.strip():
        return "unknown"
    raw = value.strip()
    return PROVIDER_NAMES.get(raw, raw.lower())


def _normalize_stage(row):
    raw = row.get("stage") or row.get("kind")
    if not isinstance(raw, str) or not raw.strip():
        return "unknown"
    lowered = raw.strip().lower()
    if lowered in CANONICAL_STAGES:
        return lowered
    return "other"


def _token_count(value):
    return type(value) is int and value >= 0


def _safe_goal_slug(label, used):
    cleaned = _GOAL_SLUG_RE.sub("-", str(label).strip()).strip("-._")
    base = cleaned if cleaned and cleaned[0].isalnum() else f"g-{cleaned or 'goal'}"
    candidate = base
    suffix = 2
    while candidate in used:
        candidate = f"{base}-{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def join_review_verdicts(attempts, verdicts, utc_time):
    """Join review attempts to non-panel verdict records via exact head SHA and timestamp interval."""
    by_head = defaultdict(list)
    for rec in verdicts or ():
        if not isinstance(rec, dict) or rec.get("panel"):
            continue
        verdict = rec.get("verdict")
        head = rec.get("head")
        stamp = utc_time(rec.get("time"))
        if verdict not in ("pass", "fail") or not isinstance(head, str) or not head or stamp is None:
            continue
        repo_id = _canon_repo(rec.get("git_common_dir") or rec.get("repo"))
        by_head[head].append((stamp, verdict, repo_id))

    joined = {}
    for receipt_id, row in (attempts or {}).items():
        if not isinstance(row, dict):
            continue
        stage = row.get("kind") or row.get("stage")
        if stage != "review":
            continue
        started = utc_time(row.get("started"))
        delivered = utc_time(row.get("delivered"))
        if started is None or delivered is None or started > delivered:
            continue
        expected = row.get("expected") if isinstance(row.get("expected"), dict) else {}
        observed = row.get("observed") if isinstance(row.get("observed"), dict) else {}
        exp_rev = expected.get("revision")
        obs_rev = observed.get("revision")
        if isinstance(exp_rev, str) and isinstance(obs_rev, str) and exp_rev != obs_rev:
            continue
        head = obs_rev or exp_rev
        if not isinstance(head, str) or not head:
            continue
        att_repo = _canon_repo(observed.get("repo") or expected.get("repo"))
        matches = set()
        for stamp, verdict, v_repo in by_head.get(head, ()):
            if not (started <= stamp <= delivered):
                continue
            if att_repo and v_repo and att_repo != v_repo:
                continue
            matches.add(verdict)
        if len(matches) == 1:
            joined[receipt_id] = matches.pop()
    return joined


def _read_lands_jsonl(store_dir, utc_time):
    """Read optional lands.jsonl in the ledger store for explicit landing timestamps."""
    if not store_dir:
        return {}
    path = Path(store_dir) / "lands.jsonl"
    if not path.is_file():
        return {}
    by_id = {}
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict):
                    continue
                num = row.get("item_id") if row.get("item_id") is not None else row.get("id")
                if type(num) is not int or num <= 0:
                    continue
                for field in ("landed_at", "time", "timestamp"):
                    stamp = row.get(field)
                    if isinstance(stamp, str) and utc_time(stamp) is not None:
                        by_id[num] = stamp
                        break
    except OSError:
        return {}
    return by_id


def _history_landed_time(item, utc_time):
    for field in ("history", "events"):
        entries = item.get(field)
        if not isinstance(entries, list):
            continue
        for entry in reversed(entries):
            if not isinstance(entry, dict) or entry.get("state") != "landed":
                continue
            for key in ("landed_at", "at", "time", "timestamp"):
                stamp = entry.get(key)
                if isinstance(stamp, str) and utc_time(stamp) is not None:
                    return stamp
    return None


def verified_landing_times(items, utc_time, *, store_dir=None):
    """Extract landing timestamps from landed_at, lands.jsonl, item history, or landed updated time."""
    from_lands = _read_lands_jsonl(store_dir, utc_time)
    times = {}
    for item in items or ():
        if not isinstance(item, dict) or item.get("state") != "landed":
            continue
        num = item.get("id")
        if type(num) is not int or num <= 0:
            continue
        for candidate in (item.get("landed_at"), from_lands.get(num), _history_landed_time(item, utc_time),
                          item.get("updated")):
            if isinstance(candidate, str) and utc_time(candidate) is not None:
                times[num] = candidate
                break
    return times


def _collect_keys(data, scope_for):
    """Allowed Lead keys from projects, conductors, items, and attempts."""
    keys = []
    seen = set()

    def add(raw):
        key = scope_for(raw)
        if key and key not in seen:
            seen.add(key)
            keys.append(key)

    for _, (_, proj_keys) in looks_status.project_keys(data).items():
        for k in proj_keys:
            add(k)
    for k in (data.get("conductors") or {}):
        add(k)
    for item in (data.get("items") or ()):
        if isinstance(item, dict):
            add(item.get("repo"))
    for row in (data.get("attempts") or {}).values():
        if isinstance(row, dict):
            for field in ("expected", "observed"):
                snap = row.get(field)
                if isinstance(snap, dict):
                    add(snap.get("scope"))
    return keys


def _collect_goals(items, scope_for, allowed):
    """Build goals_by_key and safe display labels without leaking private paths."""
    goals_by_key = defaultdict(dict)
    labels = {}
    used_slugs = defaultdict(set)
    goal_ids = set()

    for item in items or ():
        if not isinstance(item, dict):
            continue
        key = scope_for(item.get("repo"))
        if key not in allowed:
            continue
        if item.get("kind") == "goal" and type(item.get("id")) is int and item["id"] > 0:
            gid = f"goal-{item['id']}"
            goals_by_key[key][gid] = item["id"]
            goal_ids.add((key, item["id"]))
            clean_title = looks_status.clean(item.get("title"))
            labels[f"{key}:{gid}"] = clean_title or f"Goal #{item['id']}"

    for item in items or ():
        if not isinstance(item, dict) or item.get("kind") != "epic":
            continue
        key = scope_for(item.get("repo"))
        if key not in allowed:
            continue
        parent = item.get("parent")
        if type(parent) is int and (key, parent) in goal_ids:
            continue
        goal_str = item.get("goal")
        if isinstance(goal_str, str) and goal_str.strip():
            existing = next((gid for gid, sel in goals_by_key[key].items() if sel == goal_str), None)
            if existing is None:
                gid = _safe_goal_slug(goal_str, used_slugs[key])
                goals_by_key[key][gid] = goal_str
                clean_label = looks_status.clean(goal_str)
                labels[f"{key}:{gid}"] = clean_label or gid

    return dict(goals_by_key), labels


def _collect_blockers(items, scope_for, allowed):
    """Classify open asks and blocked items as launch blockers with safe display metadata."""
    blockers = []
    details = {}
    for item in items or ():
        if not isinstance(item, dict):
            continue
        key = scope_for(item.get("repo"))
        num = item.get("id")
        if key not in allowed or type(num) is not int or num <= 0:
            continue
        if looks_api.is_open(item):
            blockers.append({"key": key, "item_id": num, "category": "approval"})
            decision = looks_status.status_decision(item)
            details[str(num)] = {"label": decision["question"], "href": f"#{num}"}
        elif item.get("state") == "blocked":
            blockers.append({"key": key, "item_id": num, "category": "holding"})
            clean_title = looks_status.clean(item.get("title")) or f"Item #{num}"
            details[str(num)] = {"label": clean_title, "href": None}
    return blockers, details


def _daily_series(dm, data, scope_for, allowed, landing_times, day, now):
    """Build 7-day daily landing counts and previous week count using verified landing evidence."""
    items, incomplete = dm.item_index(data.get("items") or (), scope_for, allowed)
    stories = {num: row for num, row in items.items() if row["kind"] == "story"}
    dated, undated = dm.landing_evidence(stories, landing_times, now)

    def bucket(start_date, end_date):
        verified = sum(dm.midnight(start_date) <= stamp < dm.midnight(end_date) for stamp in dated.values())
        exact = bool(stories) and not incomplete and not undated and dm.midnight(end_date) <= now
        return {"date": start_date.isoformat(), "end": end_date.isoformat(),
                "verified_count": verified, "count": verified if exact else None}

    start_day = day - timedelta(days=WINDOW_DAYS - 1)
    days = [bucket(start_day + timedelta(days=offset), start_day + timedelta(days=offset + 1))
            for offset in range(WINDOW_DAYS)]
    week = day - timedelta(days=day.weekday())
    prev_week = bucket(week - ONE_WEEK, week)
    return days, {"start": prev_week["date"], "end": prev_week["end"],
                  "verified_count": prev_week["verified_count"], "count": prev_week["count"]}


def _attempt_scope(row, scope_for):
    for field in ("expected", "observed"):
        snap = row.get(field)
        if isinstance(snap, dict):
            key = scope_for(snap.get("scope"))
            if key:
                return key
    return None


def _attempt_stamp(row, utc_time):
    for field in ("closed", "delivered", "started"):
        stamp = utc_time(row.get(field))
        if stamp is not None:
            return stamp
    return None


def _quota_burn_window(dm, data, lead_keys, scope_for, allowed, landing_times, review_verdicts, cutoff, now,
                       *, resolved_tokens=None):
    """Compute honest Quota & Burn stats for one time window [cutoff, now]."""
    attempts = data.get("attempts") or {}
    resolved = resolved_tokens or {}
    in_window = []
    for receipt_id, row in attempts.items():
        if not isinstance(row, dict):
            continue
        key = _attempt_scope(row, scope_for)
        if key not in allowed:
            continue
        stamp = _attempt_stamp(row, dm.utc_time)
        if stamp is None or not (cutoff <= stamp <= now):
            continue
        in_window.append((receipt_id, row))

    total_runs = len(in_window)
    pm_groups = defaultdict(lambda: {"runs": 0, "recorded_tokens": 0, "recorded_runs": 0, "unknown_token_runs": 0})
    stage_groups = {s: {"runs": 0, "recorded_tokens": 0, "recorded_runs": 0, "unknown_token_runs": 0}
                    for s in CANONICAL_STAGES}

    recorded_token_runs = 0
    unknown_token_runs = 0
    total_tokens = 0
    failed_runs = 0
    settled_runs = 0

    for receipt_id, row in in_window:
        provider = _normalize_provider(row.get("provider"))
        raw_model = row.get("model")
        model = raw_model.strip() if isinstance(raw_model, str) and raw_model.strip() else None
        stage = _normalize_stage(row)
        tokens = row.get("tokens")
        if not _token_count(tokens):
            tokens = resolved.get(receipt_id)
        has_tokens = _token_count(tokens)

        pm = pm_groups[(provider, model)]
        pm["runs"] += 1
        st = stage_groups.setdefault(stage, {"runs": 0, "recorded_tokens": 0, "recorded_runs": 0, "unknown_token_runs": 0})
        st["runs"] += 1

        if has_tokens:
            pm["recorded_tokens"] += tokens
            pm["recorded_runs"] += 1
            st["recorded_tokens"] += tokens
            st["recorded_runs"] += 1
            recorded_token_runs += 1
            total_tokens += tokens
        else:
            pm["unknown_token_runs"] += 1
            st["unknown_token_runs"] += 1
            unknown_token_runs += 1

        outcome = row.get("outcome")
        if outcome in FAILED_OUTCOMES:
            failed_runs += 1
            settled_runs += 1
        elif outcome in SUCCESS_OUTCOMES:
            settled_runs += 1

    by_provider_model = []
    for (provider, model), stats in sorted(pm_groups.items(), key=lambda e: (-e[1]["runs"], e[0][0], e[0][1] or "")):
        share = round(stats["runs"] / total_runs, 4) if total_runs else None
        by_provider_model.append({
            "provider": provider,
            "model": model,
            "runs": stats["runs"],
            "recorded_tokens": stats["recorded_tokens"] if stats["recorded_runs"] else None,
            "recorded_runs": stats["recorded_runs"],
            "unknown_token_runs": stats["unknown_token_runs"],
            "share": share,
        })

    stage_order = list(CANONICAL_STAGES) + sorted(s for s in stage_groups if s not in CANONICAL_STAGES)
    by_stage = []
    for stage in stage_order:
        stats = stage_groups[stage]
        if stage not in CANONICAL_STAGES and stats["runs"] == 0:
            continue
        by_stage.append({
            "stage": stage,
            "runs": stats["runs"],
            "recorded_tokens": stats["recorded_tokens"] if stats["recorded_runs"] else None,
            "recorded_runs": stats["recorded_runs"],
            "unknown_token_runs": stats["unknown_token_runs"],
        })

    # Verified landed stories in [cutoff, now]
    items, _ = dm.item_index(data.get("items") or (), scope_for, allowed)
    stories = {num: row for num, row in items.items() if row["kind"] == "story"}
    dated, undated = dm.landing_evidence(stories, landing_times, now)
    verified_landed = sum(cutoff <= stamp <= now for stamp in dated.values())
    runs_per_story = round(total_runs / verified_landed, 2) if verified_landed > 0 else None

    # Review rework rate for this window from dashboard_metrics
    window_metrics = dm.dashboard_metrics(
        data, lead_keys=lead_keys, day=now.date(),
        window_start=looks_api.iso(cutoff), window_end=looks_api.iso(now), as_of=looks_api.iso(now),
        landing_times=landing_times, review_verdicts=review_verdicts,
    )
    rework = window_metrics["review"]["rework"]
    failure = {
        "count": failed_runs,
        "sample_count": settled_runs,
        "unknown_count": total_runs - settled_runs,
        "rate": round(failed_runs / settled_runs, 4) if settled_runs else None,
    }

    warnings = []
    if total_runs > 0:
        for entry in by_provider_model:
            if entry["share"] is not None and entry["share"] > MODEL_CONCENTRATION_THRESHOLD:
                pct = round(entry["share"] * PERCENT)
                model_label = entry["model"] or "Unknown model"
                warnings.append({
                    "code": "model_concentration",
                    "provider": entry["provider"],
                    "model": entry["model"],
                    "share": entry["share"],
                    "message": f"One model ({model_label}) carries {pct}% of runs (>80%).",
                })
    if rework["rate"] is not None and rework["rate"] > REWORK_WARNING_THRESHOLD:
        pct = round(rework["rate"] * PERCENT)
        warnings.append({
            "code": "high_rework",
            "rate": round(rework["rate"], 4),
            "message": f"Rework rate is {pct}% (>25%).",
        })

    return {
        "from_time": looks_api.iso(cutoff),
        "through": looks_api.iso(now),
        "total_runs": total_runs,
        "recorded_token_runs": recorded_token_runs,
        "unknown_token_runs": unknown_token_runs,
        "total_recorded_tokens": total_tokens if recorded_token_runs else None,
        "token_coverage": round(recorded_token_runs / total_runs, 4) if total_runs else None,
        "by_provider_model": by_provider_model,
        "by_stage": by_stage,
        "runs_per_landed_story": {
            "value": runs_per_story,
            "runs": total_runs,
            "verified_landed_stories": verified_landed,
            "undated_landed_stories": len(undated),
        },
        "rework": rework,
        "failure": failure,
        "warnings": warnings,
    }


def build_dashboard(now=None, *, verdicts=None):
    """Build the full read-only Project Dashboard payload."""
    now = now or datetime.now(timezone.utc)
    dm = _module("flowstate_core.dashboard_metrics")
    led = looks_api.ledger()
    data = led.load()
    scope_for = dm.scope_resolver(data)
    lead_keys = _collect_keys(data, scope_for)
    allowed = set(lead_keys)

    if verdicts is None:
        verdicts = looks_status.observer_sources().read_verdicts() or []

    store_dir = led.store_dir() if hasattr(led, "store_dir") else None
    landing_times = verified_landing_times(data.get("items") or (), dm.utc_time, store_dir=store_dir)
    review_verdicts = join_review_verdicts(data.get("attempts") or {}, verdicts, dm.utc_time)
    resolved_tokens = looks_usage.resolve_attempt_tokens(Path(looks_api.HOME_DIR), data.get("attempts") or {})
    goals_by_key, goal_labels = _collect_goals(data.get("items") or (), scope_for, allowed)
    blockers, blocker_details = _collect_blockers(data.get("items") or (), scope_for, allowed)

    day = now.date()
    win_start = dm.midnight(day - timedelta(days=WINDOW_DAYS - 1))
    win_end = dm.midnight(day + ONE_DAY)
    metrics = dm.dashboard_metrics(
        data, lead_keys=lead_keys, day=day,
        window_start=looks_api.iso(win_start), window_end=looks_api.iso(win_end), as_of=looks_api.iso(now),
        goals_by_key=goals_by_key, landing_times=landing_times,
        review_verdicts=review_verdicts, launch_blockers=blockers,
    )
    daily_throughput, previous_week = _daily_series(dm, data, scope_for, allowed, landing_times, day, now)

    key_names = {}
    for key in lead_keys:
        game = looks_api.game_of(key, data)
        key_names[key] = looks_status.short_name(looks_status.close_cut(game["name"]))

    quota_burn = {
        "24h": _quota_burn_window(dm, data, lead_keys, scope_for, allowed, landing_times, review_verdicts,
                                  now - HOURS_24, now, resolved_tokens=resolved_tokens),
        "7d": _quota_burn_window(dm, data, lead_keys, scope_for, allowed, landing_times, review_verdicts,
                                 now - DAYS_7, now, resolved_tokens=resolved_tokens),
    }

    return {
        "generated": looks_api.iso(now),
        "lead_keys": lead_keys,
        "key_names": key_names,
        "goal_labels": goal_labels,
        "blocker_details": blocker_details,
        "metrics": metrics,
        "daily_throughput": daily_throughput,
        "previous_week": previous_week,
        "quota_burn": quota_burn,
    }
