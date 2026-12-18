"""Compute JSON-safe metrics from a caller-owned, scoped Flowstate snapshot."""
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone
import re

from .aliases import canon
from .codex_context import timestamp
from .dashboard_attempt_metrics import attempt_rows, concurrency, cycle_and_review
from .ledger_brief import CLOSED, OPEN_STATES
from .ledger_levels import EPIC, GOAL, STORY, children_by_parent


ONE_DAY = timedelta(days=1)
ONE_WEEK = timedelta(weeks=1)  # UTC calendar weeks start on ISO Monday.
SAFE_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
BLOCKER_CATEGORIES = frozenset(("approval", "capacity", "dependency", "holding", "routing", "unavailable"))


def safe_key(value):
    return isinstance(value, str) and SAFE_KEY.fullmatch(value) is not None


def midnight(day):
    return datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)


def utc_time(value):
    stamp = timestamp(value)
    try:
        return stamp.astimezone(timezone.utc) if stamp is not None else None
    except OverflowError:
        return None


def scope_resolver(ledger):
    aliases = {old: new for old, new in (ledger.get("aliases") or {}).items()
               if safe_key(old) and safe_key(new)}
    return lambda value: canon({"aliases": aliases}, value) if safe_key(value) else None


def item_index(rows, scope_for, keys):
    """Collapse matching projections and withhold IDs with conflicting evidence."""
    by_id = {}
    conflicts = set()
    incomplete = 0
    for row in rows:
        if not isinstance(row, Mapping):
            incomplete += 1
            continue
        scope = scope_for(row.get("repo"))
        if scope not in keys:
            incomplete += scope is None
            continue
        number = row.get("id")
        if type(number) is not int or number <= 0:
            incomplete += 1
            continue
        entry = {field: row.get(field) for field in ("id", "kind", "state", "goal")}
        entry.update(repo=scope, asked_at=utc_time(row.get("asked_at")),
                     answered_at=utc_time(row.get("answered_at")),
                     has_ask=bool(row.get("asked_at") or row.get("question") or row.get("answer")))
        if type(row.get("parent")) is int:
            entry["parent"] = row["parent"]
        if number in by_id and entry != by_id[number]:
            conflicts.add(number)
        by_id[number] = entry
    items = {n: row for n, row in by_id.items() if n not in conflicts}
    unknown_state = sum(row["kind"] == STORY and row["state"] not in (*OPEN_STATES, *CLOSED)
                        for row in items.values())
    return items, incomplete + len(conflicts) + unknown_state


def landing_evidence(stories, landing_times, observed_at):
    landed = [num for num, story in stories.items() if story["state"] == "landed"]
    dated = {}
    for num in landed:
        stamps = {utc_time(landing_times[key]) for key in (num, str(num)) if key in landing_times}
        if len(stamps) != 1:
            continue
        stamp = stamps.pop()
        if stamp is not None and stamp <= observed_at:
            dated[num] = stamp
    return dated, set(landed) - dated.keys()


def throughput(stories, dated, undated, day, observed_at, incomplete):
    def period(start, end):
        verified = sum(midnight(start) <= stamp < midnight(end) for stamp in dated.values())
        exact = stories and not incomplete and not undated and midnight(end) <= observed_at
        return dict(start=start.isoformat(), end=end.isoformat(),
                    verified_count=verified, count=verified if exact else None)

    week = day - timedelta(days=day.weekday())
    return dict(day=period(day, day + ONE_DAY), week=period(week, week + ONE_WEEK),
                story_count=len(stories), dated_landed_count=len(dated), undated_landed_count=len(undated))


def burn_up(member_ids, dated, undated, start, end, observed_at, scope_known):
    stamps = sorted(dated[num] for num in member_ids & dated.keys())
    before = bisect_left(stamps, start)
    missing = len(member_ids & undated)
    points = []
    day = start.date()
    while midnight(day) < end:
        right = min(end, midnight(day + ONE_DAY))
        cumulative = bisect_left(stamps, right, lo=before)
        exact = scope_known and not missing and right <= observed_at
        points.append(dict(date=day.isoformat(), verified_cumulative=cumulative,
                           cumulative=cumulative if exact else None))
        day += ONE_DAY
    return dict(scope_count=len(member_ids) if scope_known else None, verified_scope_count=len(member_ids),
                dated_landed_count=len(stamps), undated_landed_count=missing,
                verified_before_window=before, points=points)


def goal_membership(items):
    children = children_by_parent(items.values())
    members = defaultdict(set)
    for epic in items.values():
        if epic["kind"] != EPIC:
            continue
        parent = items.get(epic.get("parent"))
        if parent and parent["kind"] == GOAL:
            linkage = (parent["repo"], parent["id"])
        elif isinstance(epic["goal"], str) and epic["goal"]:
            linkage = (epic["repo"], epic["goal"])
        else:
            continue
        members[linkage].update(child["id"] for child in children[epic["id"]] if child["kind"] == STORY)
    for item in items.values():
        if item["kind"] == GOAL:
            members.setdefault((item["repo"], item["id"]), set())
    return members


def goal_metrics(goals_by_key, scope_for, keys, items, dated, undated, window, observed_at, incomplete):
    members = goal_membership(items)
    goals = {key: None for key in keys}
    for raw_key, selected in goals_by_key.items():
        key = scope_for(raw_key)
        if key not in goals or not isinstance(selected, Mapping):
            continue
        result = goals[key] if goals[key] is not None else {}
        for goal_id, selector in selected.items():
            if not safe_key(goal_id) or type(selector) not in (int, str):
                continue
            linkage = key, selector
            result[goal_id] = burn_up(members.get(linkage, set()), dated, undated, *window,
                                     observed_at, not incomplete and linkage in members)
        goals[key] = result
    return goals


def safe_blockers(rows, scope_for, keys):
    if rows is None:
        return None
    entries = set()
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        key, category, number = scope_for(row.get("key")), row.get("category"), row.get("item_id")
        if key not in keys or not isinstance(category, str) or category not in BLOCKER_CATEGORIES:
            continue
        if type(number) is not int or number <= 0:
            return None
        entries.add((key, number, category))
    return [dict(key=key, item_id=number, category=category) for key, number, category in sorted(entries)]


def dashboard_metrics(ledger, *, lead_keys, day, window_start, window_end, as_of,
                      goals_by_key=None, landing_times=None, review_verdicts=None, launch_blockers=None):
    """Use a half-open UTC window and an explicit snapshot observation time.

    ``day`` is a date and timestamps are offset-bearing ISO strings. Use ``as_of``
    from snapshot acquisition. ``window.observed_seconds`` is the concurrency denominator.
    Pass allowed Lead keys and ``{key: {public_goal_id: exact_ledger_label_or_goal_item_id}}``
    from allowed roots. Missing goal data for a key is None. Story landing timestamps must
    be verified by the caller. Review verdicts map attempt IDs to reliably joined final
    'pass' or 'fail' verdicts. Receipt outcomes and panel-lens reports lack that meaning.
    Blockers are adapter-classified {key, item_id, category} records using BLOCKER_CATEGORIES.

    The result contains throughput (UTC day and ISO week), goals (current scope with dated
    cumulative counts), cycle and review (verified landings in the window), concurrency
    (observed delegated receipt intervals by Lead key), and launch_blockers. Counts prefixed
    with 'verified_' are known lower bounds. None denotes unavailable or incomplete evidence.
    Cycle elapsed starts at the earliest measured phase when build evidence is present.
    Concurrency measures start-to-delivery receipt time. ``covered_seconds`` in both timing
    views is the union of the measured intervals.
    """
    start, end, observed_at = map(utc_time, (window_start, window_end, as_of))
    if not (start and end and observed_at and start < end and type(day) is date):
        raise ValueError("expected a UTC day, ordered window and timezone-aware snapshot timestamps")
    ledger = ledger or {}
    scope_for = scope_resolver(ledger)
    keys = sorted({key for raw in lead_keys if (key := scope_for(raw)) is not None})
    items, incomplete = item_index(ledger.get("items") or (), scope_for, set(keys))
    stories = {num: row for num, row in items.items() if row["kind"] == STORY}
    dated, undated = landing_evidence(stories, landing_times or {}, observed_at)
    attempts = attempt_rows(ledger.get("attempts") or {}, scope_for, set(keys), utc_time, observed_at)
    cohort = {num: stamp for num, stamp in dated.items() if start <= stamp < end}
    cycle, review = cycle_and_review(cohort, items, attempts, review_verdicts or {})
    observed_end = min(end, observed_at)
    return dict(
        window=dict(start=start.isoformat(), end=end.isoformat(), as_of=observed_at.isoformat(),
                    requested_seconds=(end - start).total_seconds(),
                    observed_seconds=max(0, (observed_end - start).total_seconds())),
        incomplete_item_count=incomplete,
        throughput=throughput(stories, dated, undated, day, observed_at, incomplete),
        goals=goal_metrics(goals_by_key or {}, scope_for, keys, items, dated, undated,
                           (start, end), observed_at, incomplete),
        cycle=cycle, review=review, concurrency=concurrency(attempts, keys, start, observed_end),
        launch_blockers=safe_blockers(launch_blockers, scope_for, set(keys)),
    )
