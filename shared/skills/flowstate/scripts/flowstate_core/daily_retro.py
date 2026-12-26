"""`daily-retro`: deterministic, zero-token daily retro report over Flowstate records.

A number that cannot be computed completely is reported unknown, never zero and never partial.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import statistics
from typing import Any

from . import daily_retro_format
from .conductor_registry import Fail, with_fix
from .daily_retro_checks import MISSING_GITHUB_PRS, evaluate_pr_checks, window_prs
from .daily_retro_github import fetch_github_prs, load_github_prs
from .daily_retro_pr_repos import select_repo_prs
from .daily_retro_promotion import failed_reviews, promotion_flags
from .daily_retro_repo import Repository, observed_repos, resolve_repository
from .daily_retro_sources import WakeLog, read_verdicts_source, read_wake_log, wake_window_issue
from .daily_retro_stalls import Stall, collect_stalls, missed_rotations, stalled_threads, stalled_workers
from .scope_keys import scope_key
from .self_pull import _parse_utc

WINDOW_24H_HOURS = 24  # Daily retro short window.
WINDOW_7D_DAYS = 7  # Daily retro rolling weekly window.
WINDOW_7D_HOURS = WINDOW_7D_DAYS * WINDOW_24H_HOURS
RATE_PRECISION = 3  # Decimal places for per-landed-PR rates.
MEDIAN_PRECISION = 1  # Decimal places for median unstick minutes.

MISSING_NO_PRS = "no landed PRs in window"
MISSING_REPO_SCOPE = "one repository (the records hold several; pass --repo or --github-repo)"
MISSING_UNTRACKED = "Flowstate records for repository {}"
MISSING_LEDGER = "Flowstate ledger (no ledger.json in the store)"
OPEN_STALL_LISTS = (  # Report keys answered from the ledger alone, with the reader of each.
    ("stalled_threads", stalled_threads),
    ("stalled_workers", stalled_workers),
    ("missed_rotation_wakes", missed_rotations),
)
MISSING_UNSTICK = (
    "no resolved stall unstick timestamps in window "
    "(ledger records delivered->closed, answered_at->acted_at, rotation created->restored; "
    "wake log does not record unstick times)"
)

__all__ = ["build_report", "fetch_github_prs", "load_github_prs", "register"]


@dataclass(frozen=True)
class Selection:
    """The records one report covers, and why parts of them cannot be counted."""

    target: str | None
    repository: Repository | None
    scope_issue: str | None
    prs: list[dict[str, Any]] | None
    pr_issue: str | None
    wake_log: WakeLog | None
    verdicts: list[dict[str, Any]]
    verdicts_missing: str | None
    stalls: list[Stall]


def _iso_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _ok(value: Any, **extra: Any) -> dict[str, Any]:
    return {"value": value, "status": "ok", "missing": None, **extra}


def _unknown(missing: str, **extra: Any) -> dict[str, Any]:
    return {"value": None, "status": "unknown", "missing": missing, **extra}


def _scope_issue(
    repository: Repository | None, target: str | None, observed: set[str], has_prs: bool,
) -> str | None:
    if repository is None:
        return MISSING_REPO_SCOPE if has_prs and len(observed) > 1 else None
    if not observed & (repository.names | repository.scopes):
        return MISSING_UNTRACKED.format(target)
    return None


def _select(
    data: dict[str, Any], repo: str | None, github_repo: str | None,
    github_prs: list[dict[str, Any]] | None, wake_log: Path | None, verdicts_dir: Path | None,
    ledger_gap: str | None,
) -> Selection:
    picked = select_repo_prs(data, github_prs, repo, github_repo)
    target = repo or (github_repo.split("/", 1)[-1] if github_repo else None) or picked.repo_name
    repository = resolve_repository(data, target) if target else None
    wake = read_wake_log(wake_log)
    verdicts, verdicts_missing = read_verdicts_source(verdicts_dir)
    observed = observed_repos(data, [row for _, row in wake.observations] if wake else [], verdicts)
    return Selection(
        target=target,
        repository=repository,
        scope_issue=ledger_gap or _scope_issue(repository, target, observed, github_prs is not None),
        prs=picked.prs,
        pr_issue=picked.issue,
        wake_log=wake,
        verdicts=verdicts,
        verdicts_missing=verdicts_missing,
        stalls=collect_stalls(data, wake, repository),
    )


def _rate_metric(
    numerator: int | None, denominator: int | None,
    missing_num: str | None, missing_den: str | None, num_key: str,
) -> dict[str, Any]:
    missing = [reason for reason in (missing_num, missing_den) if reason]
    if missing:
        return _unknown("; ".join(missing), **{num_key: numerator})
    if denominator == 0:
        return _unknown(MISSING_NO_PRS, **{num_key: numerator})
    return _ok(round(numerator / denominator, RATE_PRECISION), **{num_key: numerator})


def _median_metric(stalls: list[Stall], stall_gap: str | None) -> dict[str, Any]:
    """The median covers the same stalls as the rate, so every one of them needs an unstick time."""
    times = [stall.unstick_minutes for stall in stalls if stall.unstick_minutes is not None]
    if stall_gap:
        return _unknown(f"unstick times incomplete: {stall_gap}", samples=len(times))
    if len(times) < len(stalls):
        untimed = len(stalls) - len(times)
        return _unknown(f"unstick time not recorded for {untimed} of {len(stalls)} stalls", samples=len(times))
    if not times:
        return _unknown(MISSING_UNSTICK, samples=0)
    return _ok(round(statistics.median(times), MEDIAN_PRECISION), samples=len(times))


def _check_rate_metric(prs: list[dict[str, Any]] | None, pr_missing: str | None) -> dict[str, Any]:
    if prs is None:
        return _unknown(pr_missing or MISSING_GITHUB_PRS, failed_checks=None)
    if not prs:
        return _unknown(MISSING_NO_PRS, failed_checks=0)
    failed_checks, check_missing = evaluate_pr_checks(prs)
    if failed_checks is None:
        return _unknown(check_missing, failed_checks=None)
    return _ok(round(failed_checks / len(prs), RATE_PRECISION), failed_checks=failed_checks)


def _window_metrics(selection: Selection, hours: int, now: datetime) -> dict[str, Any]:
    cutoff = now - timedelta(hours=hours)
    prs, pr_missing = window_prs(selection.prs, cutoff, now)
    pr_missing = selection.pr_issue or pr_missing
    pr_count = len(prs) if prs is not None else None

    stalls = [stall for stall in selection.stalls if cutoff <= stall.event_at <= now]
    stall_gap = selection.scope_issue or wake_window_issue(selection.wake_log, cutoff, now)

    review_gap = selection.scope_issue or selection.verdicts_missing
    reviews = None if review_gap else len(failed_reviews(selection.verdicts, selection.repository, cutoff, now))

    return {
        "hours": hours,
        "landed_prs": _ok(pr_count) if prs is not None else _unknown(pr_missing),
        "stalls_per_landed_pr": _rate_metric(
            None if stall_gap else len(stalls), pr_count, stall_gap, pr_missing, "stalls"),
        "median_time_to_unstick_minutes": _median_metric(stalls, stall_gap),
        "failed_check_rate_per_landed_pr": _check_rate_metric(prs, pr_missing),
        "failed_review_rate_per_landed_pr": _rate_metric(
            reviews, pr_count, review_gap, pr_missing, "failed_reviews"),
    }


def build_report(
    data: dict[str, Any] | None,
    now: datetime,
    *,
    repo: str | None = None,
    github_repo: str | None = None,
    offline: bool = False,
    github_prs: list[dict[str, Any]] | None = None,
    wake_log: Path | None = None,
    verdicts_dir: Path | None = None,
) -> dict[str, Any]:
    """Build the complete read-only daily retro report dict. `data` is None when there is no ledger."""
    ledger_gap = MISSING_LEDGER if data is None else None
    data = data or {}
    selection = _select(data, repo, github_repo, github_prs, wake_log, verdicts_dir, ledger_gap)
    flags, flags_missing = promotion_flags(
        data, selection.repository, selection.wake_log, selection.verdicts,
        now - timedelta(days=WINDOW_7D_DAYS), now, window_days=WINDOW_7D_DAYS,
        scope_issue=selection.scope_issue, verdicts_missing=selection.verdicts_missing,
    )
    return {
        "generated_at": _iso_utc(now),
        "repo": scope_key(data, selection.target) if selection.target else None,
        "github_repo": github_repo,
        "offline": offline,
        "ledger_missing": ledger_gap,
        **{key: None if ledger_gap else find(data, now, selection.repository) for key, find in OPEN_STALL_LISTS},
        "windows": {
            "24h": _window_metrics(selection, WINDOW_24H_HOURS, now),
            "7d": _window_metrics(selection, WINDOW_7D_HOURS, now),
        },
        "p1_promotion_flags": flags,
        "p1_promotion_missing": flags_missing,
    }


def _resolve_now(raw: str | None) -> datetime:
    if raw is None:
        return datetime.now(timezone.utc)
    parsed = _parse_utc(raw)
    if parsed is None:
        raise Fail(f"invalid --now timestamp '{raw}', expected ISO 8601 UTC", 2)
    return parsed


def register(sub, load, ledger_path) -> None:
    parser = sub.add_parser(
        "daily-retro",
        help="read-only daily retro report: stalls, 24h/7d rates, and P1 promotion flags",
    )
    parser.add_argument("--repo", help="report on the repository this scope key or folder name belongs to")
    parser.add_argument("--github-repo", help="OWNER/REPO for sequential GitHub GraphQL PR/check query")
    parser.add_argument("--github-json", type=Path, help="offline JSON file with GitHub GraphQL or PR list output")
    parser.add_argument("--offline", action="store_true", help="skip all GitHub network calls")
    parser.add_argument("--wake-log", type=Path, help="path to coordinator_idle_wake.py --detect-only log")
    parser.add_argument("--verdicts-dir", type=Path, help="override directory containing reviewer verdict JSON files")
    parser.add_argument("--now", help="override UTC timestamp (ISO 8601) for deterministic runs")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")

    def run(args) -> int:
        try:
            data = load() if ledger_path().is_file() else None  # load() reads a missing ledger as empty
            now = _resolve_now(args.now)
            if args.github_json is not None:
                prs = load_github_prs(args.github_json)
            elif args.offline or not args.github_repo:
                prs = None
            else:
                prs = fetch_github_prs(args.github_repo, cutoff=now - timedelta(days=WINDOW_7D_DAYS))
            report = build_report(
                data, now, repo=args.repo, github_repo=args.github_repo,
                offline=bool(args.offline or (args.github_json is None and not args.github_repo)),
                github_prs=prs, wake_log=args.wake_log, verdicts_dir=args.verdicts_dir,
            )
        except (AttributeError, TypeError, ValueError) as err:
            raise with_fix(f"daily-retro cannot read the ledger ({err})", "check ledger.json syntax", 1)
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            print(daily_retro_format.format_report(report))
        return 0

    parser.set_defaults(func=run)
