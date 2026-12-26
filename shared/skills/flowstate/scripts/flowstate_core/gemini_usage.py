"""Estimate consumption from local Antigravity executor errors and planner responses.

One recent exhausted window is the calibration sample. A burst of errors reporting
the same reset is one observation. Token totals are a proxy, not provider credits.
"""
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

WINDOW = timedelta(hours=5)
MAX_SAMPLE_AGE = timedelta(days=7)
HEADROOM_PERCENT = 10
PERCENT = 100
DURATION = re.compile(r'\bresets in\s+(?=\d)(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?\b', re.I)
LOG_TIME = re.compile(r'^E(\d{4} \d\d:\d\d:\d\d)\.')
FIELDS = ('input_tokens', 'cache_read_tokens', 'cache_write_tokens', 'output_tokens')


@dataclass(frozen=True)
class Estimate:
    left: float
    reset: datetime
    paced: bool
    sources: int
    countdown: bool = False


def reset_time(error, now):
    match = DURATION.search(error)
    if match:
        try:
            hours, minutes, seconds = map(int, match.groups('0'))
            delay = timedelta(hours=hours, minutes=minutes, seconds=seconds)
            if delay:
                return now + delay
        except (ValueError, OverflowError):
            return None


def planner_steps(events):
    """Yield each billed step once, including cache reads. Shared with Looks."""
    seen = set()
    for event in events:
        if event.get('type') != 'PLANNER_RESPONSE':
            continue
        step = event.get('step_index')
        if step is not None:
            if not isinstance(step, (int, str)) or step in seen:
                continue
            seen.add(step)
        values = tuple(event.get(key, 0) for key in FIELDS)
        if ('input_tokens' in event and 'output_tokens' in event and event.get('created_at')
                and all(type(value) is int and value >= 0 for value in values) and any(values)):
            yield event, values


def profiles(home):
    local = os.getenv('ANTIGRAVITY_DATA_DIR') or home / '.t3' / 'userdata' / 'providers' / 'antigravity'
    # Additional same-account ACP directories must be explicitly mounted by the operator.
    extra = os.getenv('FLOWSTATE_GEMINI_PEERS', '')
    for root in [Path(local), *(Path(p) for p in extra.split(os.pathsep) if p)]:
        found = [root] if (root / 'brain').is_dir() else list(root.glob('*/antigravity-acp'))
        if len(found) != 1 or not (found[0] / 'brain').is_dir():
            raise ValueError('missing or ambiguous Antigravity profile')
        yield found[0].resolve()


def limits(profile, now):
    latest = None
    paths = ((path.stat().st_mtime, path) for path in (profile / 'log').glob('acp-server*.log'))
    for mtime, path in sorted(paths, reverse=True):
        if latest and mtime < latest.timestamp():
            break  # An older, closed log cannot report a newer limit.
        modified = datetime.fromtimestamp(mtime)
        with path.open('rb') as stream:
            for line in stream:
                if b'agent executor error:' not in line or b'Individual quota reached' not in line:
                    continue
                text = line.decode(errors='replace')
                if stamp := LOG_TIME.match(text):
                    # The ACP prefix is local time without a year. Logs can span New Year.
                    year = modified.year - (stamp[1][:4] > modified.strftime('%m%d'))  # magic-ok: MMDD length
                    at = datetime.strptime(str(year) + stamp[1], '%Y%m%d %H:%M:%S').astimezone(timezone.utc)
                    end = reset_time(text, at)
                    if now - MAX_SAMPLE_AGE <= at <= now and end and end - at <= WINDOW:
                        latest = max(at, latest or at)
                        yield at, end


def responses(stream):
    for line in stream:
        try:
            event = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            # A writer may still be appending the final JSON object.
            if not line.endswith(b'\n') and line.lstrip().startswith(b'{'):
                return
            raise
        if not isinstance(event, dict):
            raise ValueError('invalid transcript event')
        yield event


def samples(profile, start, now):
    for path in (profile / 'brain').glob('*/.system_generated/logs/transcript.jsonl'):
        if path.stat().st_mtime < start.timestamp():
            continue
        with path.open('rb') as stream:
            for event, values in planner_steps(responses(stream)):
                at = datetime.fromisoformat(event['created_at'])
                if start <= at <= now:
                    yield at, sum(values)


def reading(home, now):
    """Estimate the current window from the first response after an idle reset."""
    try:
        roots = set(profiles(home))
        _, end = max((pair for root in roots for pair in limits(root, now)), default=(None, None))
        if not end:
            return None
        if now < end:
            return Estimate(0, end, True, len(roots), countdown=True)
        steps = sorted(pair for root in roots for pair in samples(root, end - WINDOW, now))
        budget = sum(tokens for at, tokens in steps if at < end)
        if not budget:
            return None
        used = 0
        reset = end
        for at, tokens in steps:
            if at < reset:
                continue
            if at >= end:
                end, used = at + WINDOW, 0
            used += tokens
        if end <= now or not used:
            return None
        left = max(0, PERCENT * (budget - used) / budget)
        target = PERCENT * ((end - now) / WINDOW)
        return Estimate(left, end, not left or left + HEADROOM_PERCENT < target, len(roots))
    except (OSError, ValueError, TypeError, OverflowError):
        return None
