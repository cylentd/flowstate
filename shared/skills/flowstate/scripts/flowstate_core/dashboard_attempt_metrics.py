"""Stage, verdict, and concurrency calculations over observed receipt intervals."""
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from .write_guard import WORKER_THREAD_PREFIX


ATTEMPT_STAGES = ("build", "review", "qa")
STAGES = (*ATTEMPT_STAGES, "owner_wait")
TRANSPORT_OUTCOMES = ("cancelled", "limit")
REVIEW_VERDICTS = ("pass", "fail")


@dataclass(frozen=True)
class Attempt:
    receipt_id: str
    key: str
    item_id: int | None
    stage: str | None
    started: datetime | None
    delivered: datetime | None
    closed: datetime | None
    worker: str | None
    outcome: str | None

    @property
    def transport_only(self):
        return self.outcome in TRANSPORT_OUTCOMES

    def interval(self):
        if self.started is not None and self.delivered is not None and self.started <= self.delivered:
            return self.started, self.delivered
        return None


def linked_item(row):
    value = row.get("item", row.get("task"))
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        try:
            return int(value)
        except ValueError:
            return None
    return None


def attempt_rows(rows, scope_for, keys, utc_time, observed_at):
    attempts = []
    for receipt_id, row in rows.items():
        if not isinstance(row, Mapping):
            continue
        expected, observed = row.get("expected"), row.get("observed")
        expected_key = scope_for(expected.get("scope")) if isinstance(expected, Mapping) else None
        observed_key = scope_for(observed.get("scope")) if isinstance(observed, Mapping) else None
        key = expected_key or observed_key
        if key not in keys:
            continue
        checked = expected_key is not None and expected_key == observed_key
        delivered = utc_time(row.get("delivered")) if checked else None
        outcome = row.get("outcome")
        if outcome in TRANSPORT_OUTCOMES or (delivered is not None and delivered > observed_at):
            delivered = None
        thread = row.get("delivered_thread")
        worker = (thread if delivered is not None and isinstance(thread, str)
                  and thread.startswith(WORKER_THREAD_PREFIX) and thread != WORKER_THREAD_PREFIX else None)
        attempts.append(Attempt(receipt_id, key, linked_item(row), row.get("kind") or row.get("stage"),
                                utc_time(row.get("started")), delivered, utc_time(row.get("closed")),
                                worker, outcome))
    return attempts


def merge_intervals(intervals):
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            start, previous_end = merged.pop()
            end = max(end, previous_end)
        merged.append((start, end))
    return merged


def seconds(intervals):
    return sum((end - start).total_seconds() for start, end in intervals)


def interval_load(intervals):
    """Return time with any active interval, overlap time, and peak simultaneous intervals."""
    events = defaultdict(int)
    for start, end in intervals:
        if start < end:
            events[start] += 1
            events[end] -= 1
    covered = overlap = active = peak = 0
    previous = min(events, default=None)
    for stamp in sorted(events):
        span = (stamp - previous).total_seconds()
        covered += span if active else 0
        overlap += span if active > 1 else 0
        active += events[stamp]
        peak = max(peak, active)
        previous = stamp
    return covered, overlap, peak


def concurrency(attempts, keys, start, end):
    """Attribute elapsed receipt time by worker identity within each scoped Lead key."""
    by_key = defaultdict(lambda: defaultdict(list))
    missing = defaultdict(set)
    for row in attempts:
        if start >= end or row.transport_only or (row.started is not None and row.started >= end):
            continue
        receipt_end = row.delivered or row.closed
        if receipt_end is not None and receipt_end <= start:
            continue
        bounds = row.interval()
        if bounds is not None and row.worker is not None:
            left, right = max(start, bounds[0]), min(end, bounds[1])
            if left < right:
                by_key[row.key][row.worker].append((left, right))
        else:
            missing[row.key].add(row.receipt_id)
    results = {}
    for key in keys:
        workers = by_key[key]
        intervals = [span for worker_intervals in workers.values() for span in merge_intervals(worker_intervals)]
        covered, _, peak = interval_load(intervals)
        worker_seconds = seconds(intervals)
        results[key] = dict(average_workers=worker_seconds / (end - start).total_seconds() if workers else None,
                            peak_workers=peak if workers else None, covered_seconds=covered,
                            worker_seconds=worker_seconds, sample_count=len(workers),
                            unmeasured_attempt_count=len(missing[key]))
    return results


def stage_intervals(story, landed, attempts):
    stages = {stage: [] for stage in STAGES}
    unmeasured = 0
    for row in attempts:
        if row.stage not in ATTEMPT_STAGES or row.transport_only:
            continue
        bounds = row.interval()
        if bounds is not None and bounds[1] <= landed:
            stages[row.stage].append(bounds)
        elif row.started is None or row.started <= landed:
            unmeasured += 1
    asked, answered = story["asked_at"], story["answered_at"]
    if asked is not None and answered is not None and asked <= answered <= landed:
        stages["owner_wait"].append((asked, answered))
    elif story["has_ask"] and (asked is None or asked <= landed):
        unmeasured += 1
    return stages, unmeasured


def cycle_story(story, landed, attempts):
    stages, unmeasured = stage_intervals(story, landed, attempts)
    # Include an answered ask or another recorded stage that began before the first build.
    start = min((span[0] for spans in stages.values() for span in spans), default=None) if stages["build"] else None
    unions = {stage: merge_intervals(spans) for stage, spans in stages.items()}
    intervals = [span for spans in unions.values() for span in spans]
    covered, overlap, _ = interval_load(intervals)
    elapsed = (landed - start).total_seconds() if start is not None else None
    return dict(item_id=story["id"], key=story["repo"],
                stage_seconds={stage: seconds(spans) if spans else None for stage, spans in unions.items()},
                covered_seconds=covered, overlap_seconds=overlap, elapsed_seconds=elapsed,
                residual_seconds=elapsed - covered if elapsed is not None else None,
                unmeasured_record_count=unmeasured)


def review_events(attempts, landed, verdicts):
    events = defaultdict(list)
    undelivered = False
    for row in attempts:
        if row.stage != "review" or row.transport_only:
            continue
        if row.delivered is None:
            undelivered |= row.started is None or row.started <= landed
        elif row.delivered <= landed:
            verdict = verdicts.get(row.receipt_id) if row.interval() is not None else None
            events[row.delivered].append((row.started, verdict if verdict in REVIEW_VERDICTS else None))
    return events, undelivered


def review_story(landed, attempts, verdicts):
    events, undelivered = review_events(attempts, landed, verdicts)
    if not events:
        return None, None
    verdict_sets = {finished: {verdict for _, verdict in rows} for finished, rows in events.items()}
    first = verdict_sets[min(events)]
    first_pass = True if first == {"pass"} else False if first == {"fail"} else None
    failures = [finished for finished, results in verdict_sets.items() if results == {"fail"}]
    if failures:
        failed = min(failures)
        corrected = any(row.stage == "build" and row.outcome == "accepted" and row.interval() is not None
                        and failed <= row.started <= row.delivered <= landed and failed < row.delivered
                        for row in attempts)
        rereviewed = any(finished > failed and verdict_sets[finished] in ({"pass"}, {"fail"})
                         and any(started is not None and failed <= started <= finished for started, _ in rows)
                         for finished, rows in events.items())
        return first_pass, True if corrected or rereviewed else None
    complete_passes = all(results == {"pass"} for results in verdict_sets.values())
    return first_pass, False if complete_passes and not undelivered else None


def rate(values):
    known = [value for value in values if value is not None]
    return dict(count=sum(known), sample_count=len(known), unknown_count=len(values) - len(known),
                rate=sum(known) / len(known) if known else None)


def cycle_and_review(cohort, items, attempts, verdicts):
    by_story = defaultdict(list)
    for row in attempts:
        if row.item_id in cohort and row.key == items[row.item_id]["repo"]:
            by_story[row.item_id].append(row)
    cycles = []
    first_pass, rework = [], []
    for number in sorted(cohort):
        story_attempts = by_story[number]
        cycles.append(cycle_story(items[number], cohort[number], story_attempts))
        passed, corrected = review_story(cohort[number], story_attempts, verdicts)
        first_pass.append(passed)
        rework.append(corrected)
    stage_counts = {stage: sum(row["stage_seconds"][stage] is not None for row in cycles) for stage in STAGES}
    return (dict(story_count=len(cycles), stage_sample_counts=stage_counts, stories=cycles),
            dict(first_pass=rate(first_pass), rework=rate(rework)))
