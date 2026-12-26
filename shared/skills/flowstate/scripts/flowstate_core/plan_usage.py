"""How much of each subscription plan is left: what Codex and Claude write to disk, plus marks in plans.json.

Codex logs its quota and Claude Code caches its own. Other plans are known from a limit error or a person's mark.
"""
import json
import math
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from tempfile import NamedTemporaryFile

from .conductor_registry import Fail

OK, LOW, OUT = 'ok', 'low', 'out'
STATES = (OK, LOW, OUT)
PERCENT = 100
RECENT_LOGS = 20  # as scripts/looks_snapshot.py: enough to find the latest reading among parallel sessions
# Read the recent end of each log, then further back until a report is complete. Reading 20 whole logs took 7 s
# (2026-12-23), so the search has a limit.
TAIL_BYTES = 512 * 1024
MAX_TAIL_BYTES = 32 * 1024 * 1024
TAIL_GROWTH = 4
WINDOWS = ('primary', 'secondary')
# Claude Code does not document how often it refreshes its usage cache. One in live use was 114 minutes old
# (2026-12-25, n=1), so this allows the five hours of Claude's short usage window.
CLAUDE_CACHE_MAX_AGE = timedelta(hours=5)
MS_PER_SECOND = 1000
RETRY_AFTER = timedelta(hours=5)  # Claude's short usage window; used when a limit error names no reset time
CREDITS_RETRY_AFTER = timedelta(days=1)  # #2245 (2026-12-24): no error names the renewal date, so try daily


@dataclass(frozen=True)
class Reading:
    left: float
    reset: datetime


def marks_path(home):
    return home / '.flowstate' / 'plans.json'


def parse_time(text):
    """An ISO time; one without an offset is this machine's local time."""
    try:
        return datetime.fromisoformat(text).astimezone(timezone.utc)
    except (OSError, OverflowError) as err:  # Windows has no local time before 1970
        raise ValueError(f'time out of range: {text}') from err


def marks(home):
    try:
        data = json.loads(marks_path(home).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as err:
        raise Fail(f'plans: cannot read {marks_path(home)}: {err}', 2) from err
    if not isinstance(data, dict):
        raise Fail(f'plans: {marks_path(home)} must hold a JSON object', 2)
    return data


def chain(row):
    """(end time, mark) for a saved mark, then for each looser mark it covers. Raises on a broken one."""
    rows = []
    while True:
        if row['state'] not in STATES or not 0 <= row.get('left', PERCENT) <= PERCENT:
            raise ValueError(f'unknown state or percent in {row}')
        rows.append((parse_time(row['until']), row))
        if 'after' not in row:
            return rows
        row = row['after']


def saved_chain(home, plan):
    saved = marks(home)
    try:
        return chain(saved[plan]) if plan in saved else []
    except (KeyError, TypeError, ValueError, AttributeError) as err:
        raise Fail(f'plans: the saved mark for {plan} in {marks_path(home)} is broken ({err!r}). '
                   f'Replace it with `flowstate.py plan-set {plan} <ok|low|out>`.', 2) from err


def active_mark(home, plan, now):
    """The saved mark that has not ended, else {}."""
    return next((row for until, row in saved_chain(home, plan) if until > now), {})


def covered(home, plan, state, until):
    """The looser mark that outlasts a new one, so a short outage does not erase it."""
    try:
        rows = saved_chain(home, plan)
    except Fail:
        return None  # the new mark replaces a broken one
    return next((row for end, row in rows if end > until and STATES.index(row['state']) < STATES.index(state)), None)


def reopens(home, plan, state, until, now):
    """True when a new mark would loosen or shorten the current one."""
    if state == OK:
        return True
    try:
        held = active_mark(home, plan, now)
    except Fail:
        return True  # a broken mark may hide a restriction
    if not held or STATES.index(held['state']) < STATES.index(state):
        return False
    return held['state'] != state or until < parse_time(held['until'])


def mark(home, plan, state, *, until, left=None, now=None, check=None, source=None):
    """Save a mark. `check(reopening)` runs under the file lock, so it judges the mark it replaces. A false
    answer keeps the old mark."""
    from .ledger_io import locked, retry_busy  # it imports the receipts, which import the routing modules

    path = marks_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    with locked(path.parent, filename='plans.json.lock'):
        if check and not check(reopens(home, plan, state, until, now or datetime.now(timezone.utc))):
            return
        data = marks(home)
        held = data.get(plan)
        row = dict(state=state, source=source, until=until.astimezone(timezone.utc).isoformat(timespec='seconds'), left=left,
                   after=covered(home, plan, state, until))
        entry = {key: value for key, value in row.items() if value is not None}
        # Keep a provider countdown in front of a manual override until reset.
        if (state == OK and isinstance(held, dict) and held.get('source') == 'provider'
                and held.get('state') == OUT):
            reset = parse_time(held['until'])
            if reset > (now or datetime.now(timezone.utc)):
                if until <= reset:
                    return
                entry = dict(held, after=entry)
        data[plan] = entry
        with NamedTemporaryFile(dir=path.parent, suffix='.tmp', delete=False, mode='w', encoding='utf-8') as stream:
            stream.write(json.dumps(data, indent=2) + '\n')
        retry_busy(lambda: os.replace(stream.name, path), 'write the plan states')


def log_events(path):
    """The recent quota reports in one Codex session log, back to at least one that is complete."""
    size, tail = path.stat().st_size, TAIL_BYTES
    while True:
        events = list(tail_events(path, size - tail))
        if tail >= min(size, MAX_TAIL_BYTES) or any(complete(rates) for _, rates in events):
            return events
        tail *= TAIL_GROWTH


def complete(rates):
    """True when a report accounts for every window. Codex writes null for one the plan does not have (all 16,720
    reports in 60 logs, 2026-12-23). A window that is absent or malformed may be used up in an older report."""
    found = [read_window(rates.get(name)) for name in WINDOWS]
    return any(found) and all(row or name in rates and rates[name] is None for name, row in zip(WINDOWS, found))


def tail_events(path, start):
    """(timestamp, rate limits) for each quota report after this byte."""
    with path.open('rb') as stream:
        stream.seek(max(0, start))
        for line in stream:
            if b'"rate_limits"' not in line:
                continue
            try:
                event = json.loads(line)
                rates = event['payload']['rate_limits']
                if rates and rates.get('limit_id') in (None, 'codex'):
                    yield parse_time(event['timestamp']), rates
            except (ValueError, KeyError, TypeError, AttributeError):
                continue  # a partial line, or an event of another shape


def read_window(window):
    """(percent left, reset) for one reported window, or None when it is missing or malformed."""
    try:
        used = window['used_percent']
        if isinstance(used, bool) or not used >= 0:  # `not >=` also refuses NaN
            return None
        return PERCENT - used, datetime.fromtimestamp(window['resets_at'], timezone.utc)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


def codex_reading(home, now):
    """The tightest unfinished Codex window, or None. Each window keeps its newest report, because a later
    report can leave one out. Windows are told apart by length: a plan change can swap primary and secondary."""
    try:
        logs = sorted((home / '.codex' / 'sessions').glob('*/*/*/rollout-*.jsonl'),
                      key=lambda path: path.stat().st_mtime, reverse=True)[:RECENT_LOGS]
        events = sorted((event for path in logs for event in log_events(path)), key=lambda event: event[0])
    except OSError:
        return None
    windows = {}
    for _, rates in events:
        for name in WINDOWS:
            if (found := read_window(rates.get(name))) and found[1] > now:
                windows[str(rates[name].get('window_minutes') or name)] = found
    return Reading(*min(windows.values())) if windows else None


def claude_reading(home, now):
    """Claude's weekly window from Claude Code's undocumented usage cache, or None when it is missing, stale or
    malformed. The file also holds account identifiers: take only the usage block and never print or log it."""
    try:
        cache = json.loads((home / '.claude.json').read_text(encoding='utf-8'))['cachedUsageUtilization']
        fetched = datetime.fromtimestamp(cache['fetchedAtMs'] / MS_PER_SECOND, timezone.utc)
        week = cache['utilization']['seven_day']
        used, reset = week['utilization_precise'], datetime.fromisoformat(week['resets_at'])
        if isinstance(used, bool) or not math.isfinite(used) or used < 0 or reset.tzinfo is None:
            return None
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None
    if now - fetched > CLAUDE_CACHE_MAX_AGE or reset <= now:
        return None
    return Reading(PERCENT - used, reset)


READERS = {'codex': codex_reading, 'claude': claude_reading}
