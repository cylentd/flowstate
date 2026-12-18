#!/usr/bin/env python3
"""Baseline test-run scorecard CLI over structured test-run telemetry JSONL.

Reports Speed, Precision, Flakes, and Escapes from `$AGENT_TEST_TELEMETRY`
(or `~/.agent-timelog/test-runs.jsonl`).
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys

TELEMETRY_ENV = "AGENT_TEST_TELEMETRY"
TELEMETRY_NAME = "test-runs.jsonl"
DEFAULT_TOP = 5
P50 = 50
P95 = 95
PERCENT_SCALE = 100.0
WALL_PRECISION = 3
RATE_PRECISION = 4
CANONICAL_LANES = ("impacted", "full-fallback", "full")
ESCAPE_EVENT_TYPES = frozenset({"escape", "red_main", "red-main"})
ESCAPE_COMMIT_RE = re.compile(r"\b(?:revert|red[- ]main|fix[- ]red)\b", re.IGNORECASE)
TIME_KEYS = ("ts", "landed", "finished", "date")
GIT_FIELD_SEP = "\x1f"
GIT_LOG_FIELDS = 3


def default_telemetry_path():
    override = os.environ.get(TELEMETRY_ENV)
    if override:
        return Path(override)
    return Path.home() / ".agent-timelog" / TELEMETRY_NAME


def parse_timestamp(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def is_valid_run(row):
    return (
        isinstance(row, dict)
        and parse_timestamp(row.get("ts")) is not None
        and isinstance(row.get("repo"), str)
        and isinstance(row.get("lane"), str)
        and isinstance(row.get("passed"), bool)
        and _is_number(row.get("total_wall_s"))
        and _is_int(row.get("suites_run"))
        and _is_int(row.get("suites_total"))
        and isinstance(row.get("suites"), list)
    )


def load_telemetry(path):
    """Return (rows, malformed_lines, exists) for a telemetry JSONL file."""
    if not path.is_file():
        return [], 0, False
    rows, malformed = [], 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                parsed = json.loads(line)
            except ValueError:
                malformed += 1
                continue
            if is_valid_run(parsed):
                rows.append(parsed)
            else:
                malformed += 1
    return rows, malformed, True


def filter_runs(rows, repo, cutoff):
    kept = []
    for row in rows:
        if repo and row["repo"] != repo:
            continue
        if cutoff is not None:
            ts = parse_timestamp(row["ts"])
            if ts is None or ts < cutoff:
                continue
        kept.append(row)
    return kept


def percentile(values, pct):
    """Inclusive linear-interpolated percentile, rounded to WALL_PRECISION."""
    if not values:
        return None
    ordered = sorted(float(val) for val in values)
    if len(ordered) == 1:
        return round(ordered[0], WALL_PRECISION)
    pos = (len(ordered) - 1) * (pct / PERCENT_SCALE)
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    frac = pos - lo
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * frac, WALL_PRECISION)


def _rate(numerator, denominator):
    if denominator <= 0:
        return None
    return round(numerator / denominator, RATE_PRECISION)


def _wall_summary(walls):
    if not walls:
        return {"p50": None, "p95": None, "max": None}
    return {
        "p50": percentile(walls, P50),
        "p95": percentile(walls, P95),
        "max": round(max(walls), WALL_PRECISION),
    }


def _slowest_suites(rows, top):
    by_suite = defaultdict(list)
    for row in rows:
        for suite in row["suites"]:
            if isinstance(suite, dict) and isinstance(suite.get("name"), str) and _is_number(suite.get("wall_s")):
                by_suite[suite["name"]].append(float(suite["wall_s"]))
    ranked = [
        {
            "name": name,
            "runs": len(walls),
            "p50_wall_s": percentile(walls, P50),
            "p95_wall_s": percentile(walls, P95),
            "max_wall_s": round(max(walls), WALL_PRECISION),
        }
        for name, walls in by_suite.items()
    ]
    ranked.sort(key=lambda item: (-item["p50_wall_s"], -item["max_wall_s"], item["name"]))
    return ranked[:top]


def compute_speed(rows, top):
    total = len(rows)
    passed = sum(1 for row in rows if row["passed"])
    walls = [float(row["total_wall_s"]) for row in rows]
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["lane"]].append(row)
    ordered_lanes = [lane for lane in CANONICAL_LANES if lane in grouped]
    ordered_lanes.extend(sorted(lane for lane in grouped if lane not in CANONICAL_LANES))
    by_lane = {}
    for lane in ordered_lanes:
        members = grouped[lane]
        lane_walls = [float(row["total_wall_s"]) for row in members]
        lane_passed = sum(1 for row in members if row["passed"])
        by_lane[lane] = {
            "runs": len(members),
            "pass_rate": _rate(lane_passed, len(members)),
            **_wall_summary(lane_walls),
        }
    return {
        "runs": total,
        "passed_runs": passed,
        "pass_rate": _rate(passed, total),
        "total_wall_s": _wall_summary(walls),
        "by_lane": by_lane,
        "slowest_suites": _slowest_suites(rows, top),
    }


def compute_precision(rows, top):
    total = len(rows)
    impacted = [row for row in rows if row["lane"] == "impacted"]
    fallbacks = [row for row in rows if row["lane"] == "full-fallback"]
    full = [row for row in rows if row["lane"] == "full"]
    reasons = Counter(
        row.get("fallback_reason") or "unspecified"
        for row in fallbacks
    )
    ranked_reasons = [
        {"reason": reason, "count": count}
        for reason, count in sorted(reasons.items(), key=lambda pair: (-pair[1], pair[0]))[:top]
    ]
    skip_ratios = [
        1.0 - (row["suites_run"] / row["suites_total"])
        for row in impacted
        if row["suites_total"] > 0
    ]
    mean_skip = round(sum(skip_ratios) / len(skip_ratios), RATE_PRECISION) if skip_ratios else None
    return {
        "impacted_runs": len(impacted),
        "full_fallback_runs": len(fallbacks),
        "full_runs": len(full),
        "impacted_share": _rate(len(impacted), total),
        "full_fallback_rate": _rate(len(fallbacks), total),
        "fallback_reasons": ranked_reasons,
        "mean_suite_skip_ratio": mean_skip,
    }


def is_flake(suite):
    outcome = suite.get("outcome")
    retries = suite.get("retries", 0)
    if outcome == "flake":
        return True
    return outcome == "pass" and _is_int(retries) and retries > 0


def compute_flakes(rows, top):
    executions = 0
    total_flakes = 0
    suite_execs = Counter()
    suite_flakes = Counter()
    for row in rows:
        for suite in row["suites"]:
            if not isinstance(suite, dict) or not isinstance(suite.get("name"), str):
                continue
            name = suite["name"]
            executions += 1
            suite_execs[name] += 1
            if is_flake(suite):
                total_flakes += 1
                suite_flakes[name] += 1
    ranked = [
        {
            "name": name,
            "flakes": count,
            "executions": suite_execs[name],
            "flake_rate": _rate(count, suite_execs[name]),
        }
        for name, count in suite_flakes.items()
    ]
    ranked.sort(key=lambda item: (-item["flakes"], -item["flake_rate"], item["name"]))
    return {
        "suite_executions": executions,
        "flake_count": total_flakes,
        "flake_rate": _rate(total_flakes, executions),
        "flakiest_suites": ranked[:top],
    }


def _row_timestamp(row):
    for key in TIME_KEYS:
        ts = parse_timestamp(row.get(key))
        if ts is not None:
            return ts
    return None


def _is_escape_row(row):
    if row.get("escape") is True or row.get("red_main") is True:
        return True
    if any(row.get(key) in ESCAPE_EVENT_TYPES for key in ("type", "kind", "event")):
        return True
    failed = row.get("outcome") == "failed" or row.get("result") == "failed"
    return failed and row.get("branch") == "main"


def _escapes_from_file(path, repo, cutoff):
    if not path.is_file():
        return 0, 0, 0, False
    escapes, landed, malformed = 0, 0, 0
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                malformed += 1
                continue
            if not isinstance(row, dict):
                malformed += 1
                continue
            if repo and isinstance(row.get("repo"), str) and row["repo"] != repo:
                continue
            if cutoff is not None:
                ts = _row_timestamp(row)
                if ts is not None and ts < cutoff:
                    continue
            if _is_escape_row(row):
                escapes += 1
            elif row.get("result") == "landed" or row.get("outcome") == "landed":
                landed += 1
    return escapes, landed, malformed, True


def _escapes_from_git(repo_path, cutoff):
    cmd = ["git", "-C", str(repo_path), "log", "main", f"--format=%H{GIT_FIELD_SEP}%aI{GIT_FIELD_SEP}%s"]
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0:
        return 0, False
    count = 0
    for line in done.stdout.splitlines():
        parts = line.split(GIT_FIELD_SEP, GIT_LOG_FIELDS - 1)
        if len(parts) < GIT_LOG_FIELDS:
            continue
        _, date_str, subject = parts
        if cutoff is not None:
            ts = parse_timestamp(date_str)
            if ts is not None and ts < cutoff:
                continue
        if ESCAPE_COMMIT_RE.search(subject):
            count += 1
    return count, True


def compute_escapes(escapes_path, git_repo, repo, cutoff, passed_runs):
    sources = []
    total_escapes = 0
    landed_runs = 0
    malformed = 0
    if escapes_path is not None:
        count, landed, bad, ok = _escapes_from_file(Path(escapes_path), repo, cutoff)
        if ok:
            sources.append("file")
            total_escapes += count
            landed_runs += landed
            malformed += bad
    if git_repo is not None:
        count, ok = _escapes_from_git(Path(git_repo), cutoff)
        if ok:
            sources.append("git")
            total_escapes += count
    if not sources:
        return {
            "configured": False,
            "source": None,
            "count": None,
            "denominator": None,
            "rate": None,
            "malformed_lines": 0,
        }
    denominator = passed_runs if passed_runs > 0 else landed_runs
    return {
        "configured": True,
        "source": "+".join(sources),
        "count": total_escapes,
        "denominator": denominator,
        "rate": _rate(total_escapes, denominator),
        "malformed_lines": malformed,
    }


def build_scorecard(
    rows,
    *,
    telemetry_path,
    malformed_lines,
    repo=None,
    days=None,
    now=None,
    top=DEFAULT_TOP,
    escapes_path=None,
    git_repo=None,
):
    now_dt = now or datetime.now(timezone.utc)
    cutoff = now_dt - timedelta(days=days) if days is not None else None
    filtered = filter_runs(rows, repo, cutoff)
    speed = compute_speed(filtered, top)
    return {
        "telemetry_path": str(telemetry_path),
        "filters": {
            "repo": repo,
            "days": days,
            "now": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "top": top,
        },
        "malformed_lines": malformed_lines,
        "speed": speed,
        "precision": compute_precision(filtered, top),
        "flakes": compute_flakes(filtered, top),
        "escapes": compute_escapes(escapes_path, git_repo, repo, cutoff, speed["passed_runs"]),
    }


def _fmt_pct(value):
    return "n/a" if value is None else f"{value * PERCENT_SCALE:.1f}%"


def _fmt_sec(value):
    return "n/a" if value is None else f"{value:.1f}s"


def _render_speed(speed):
    wall = speed["total_wall_s"]
    lines = [
        "Speed:",
        (f"  {speed['runs']} runs ({speed['passed_runs']} passed, "
         f"{_fmt_pct(speed['pass_rate'])}) | "
         f"p50 {_fmt_sec(wall['p50'])} | p95 {_fmt_sec(wall['p95'])} | max {_fmt_sec(wall['max'])}"),
    ]
    for lane, stats in speed["by_lane"].items():
        lines.append(
            f"  lane {lane}: {stats['runs']} runs ({_fmt_pct(stats['pass_rate'])}) | "
            f"p50 {_fmt_sec(stats['p50'])} | p95 {_fmt_sec(stats['p95'])} | max {_fmt_sec(stats['max'])}"
        )
    if speed["slowest_suites"]:
        lines.append("  slowest suites:")
        for item in speed["slowest_suites"]:
            lines.append(
                f"    {item['name']} (n={item['runs']}): "
                f"p50 {_fmt_sec(item['p50_wall_s'])} | max {_fmt_sec(item['max_wall_s'])}"
            )
    return lines


def _render_precision(precision):
    lines = [
        "Precision:",
        (f"  impacted {_fmt_pct(precision['impacted_share'])} ({precision['impacted_runs']}) | "
         f"full-fallback {_fmt_pct(precision['full_fallback_rate'])} ({precision['full_fallback_runs']}) | "
         f"full ({precision['full_runs']}) | "
         f"mean skip {_fmt_pct(precision['mean_suite_skip_ratio'])}"),
    ]
    if precision["fallback_reasons"]:
        reasons = ", ".join(f"{item['reason']}={item['count']}" for item in precision["fallback_reasons"])
        lines.append(f"  fallback reasons: {reasons}")
    return lines


def _render_flakes(flakes):
    lines = [
        "Flakes:",
        (f"  {flakes['flake_count']} flakes / {flakes['suite_executions']} suite runs "
         f"({_fmt_pct(flakes['flake_rate'])})"),
    ]
    for item in flakes["flakiest_suites"]:
        lines.append(
            f"    {item['name']}: {item['flakes']}/{item['executions']} ({_fmt_pct(item['flake_rate'])})"
        )
    return lines


def _render_escapes(escapes):
    if not escapes["configured"]:
        return ["Escapes:", "  n/a (no escape source configured; pass --escapes or --git-repo)"]
    return [
        "Escapes:",
        (f"  {escapes['count']} escapes / {escapes['denominator']} runs "
         f"({_fmt_pct(escapes['rate'])}) [source: {escapes['source']}]"),
    ]


def render_text(report):
    sections = [
        *_render_speed(report["speed"]),
        *_render_precision(report["precision"]),
        *_render_flakes(report["flakes"]),
        *_render_escapes(report["escapes"]),
    ]
    return "\n".join(sections)


def build_parser():
    ap = argparse.ArgumentParser(description="Test-run scorecard: Speed, Precision, Flakes, and Escapes.")
    ap.add_argument("--telemetry", default=None,
                    help="telemetry JSONL path (default: $AGENT_TEST_TELEMETRY or ~/.agent-timelog/test-runs.jsonl)")
    ap.add_argument("--repo", default=None, help="filter runs by repo name")
    ap.add_argument("--days", type=float, default=None, help="rolling window in days relative to --now or UTC now")
    ap.add_argument("--now", default=None, help="override current UTC timestamp (ISO-8601) for deterministic filtering")
    ap.add_argument("--top", type=int, default=DEFAULT_TOP, metavar="N",
                    help=f"number of slowest/flakiest suites to show (default {DEFAULT_TOP})")
    ap.add_argument("--escapes", default=None, help="optional JSONL of escape/red-main events or lands.jsonl")
    ap.add_argument("--git-repo", default=None, help="optional git repo to scan main commits for escape markers")
    ap.add_argument("--json", action="store_true", dest="as_json", help="output structured JSON")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    now_dt = datetime.now(timezone.utc)
    if args.now is not None:
        now_dt = parse_timestamp(args.now)
        if now_dt is None:
            print(f"scorecard: invalid --now timestamp: {args.now}", file=sys.stderr)
            return 2
    path = Path(args.telemetry) if args.telemetry else default_telemetry_path()
    rows, malformed, _ = load_telemetry(path)
    if malformed:
        print(f"scorecard: {malformed} malformed line(s) skipped.", file=sys.stderr)
    report = build_scorecard(
        rows,
        telemetry_path=path,
        malformed_lines=malformed,
        repo=args.repo,
        days=args.days,
        now=now_dt,
        top=max(1, args.top),
        escapes_path=args.escapes,
        git_repo=args.git_repo,
    )
    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        print(render_text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
