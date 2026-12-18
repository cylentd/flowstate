"""Write delivery metrics for a UTC interval [start, end), usually one week.

Live mode reads the local lands log, origin/main and its reflog, main push runs
of --workflow (check.yml; platform.yml for flowstate), and a read-only Flowstate
ledger snapshot. --fixtures replaces these inputs with lands.jsonl, git.tsv (SHA
and committer date), an optional reflog.tsv, runs.json (with a jobs array per
run) and ledger.json.

A week whose end has passed is closed: it is computed once and saved as
<output-dir>/<repo>-<start date>.json. Later runs reuse that file unchanged
when the end and workflow match. Closed reports without a workflow are preserved
and cannot be reused automatically.

Coverage counts a commit only when an attempt finished before the cutoff and
a suite job completed with success or failure:
  check.yml     every job except lane (the picker), workflow-lint, land-checks
                and red-main
  platform.yml  every job (its pull-request job is skipped on a push)
  other         every job
Cancelled, skipped and timed-out jobs never count.

A commit is bucketed by when origin/main's reflog recorded its push; with no such
entry it falls back to the commit date, counted under commit_times.

red_main.per_100_lands is incidents per 100 lands in the lands log (logged_lands),
not per commit. It needs a logged land; its coverage gate counts commits. The two
sides differ in scope: logged_lands counts this machine's log only, while incidents
come from main runs, so they include pushes from all machines.
failed_or_killed_attempts_per_landed_commit counts lands log attempts with result
failed or killed; one with no reason_code is listed as killed or unknown. A
hard-killed attempt is dated by reconciled_at, when land recovery found it.
"""

import argparse
import json
import math
import re
import statistics
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

HOME = Path.home()
LANDS_LOG = HOME / ".agent-timelog" / "lands.jsonl"
FLOWSTATE_CLI = HOME / ".claude" / "skills" / "flowstate" / "scripts" / "flowstate.py"
MAIN = "main"
TRACKING_REF = f"origin/{MAIN}"
WORKFLOW = "check.yml"
RUN_FIELDS = "databaseId,headSha,createdAt,updatedAt,conclusion,status,attempt"
# Jobs that run no suite, per workflow; see the coverage rule above.
NON_SUITE_JOBS = {"check.yml": {"lane", "workflow-lint", "land-checks", "red-main"}}
SUITE_RESULTS = {"success", "failure"}
UNLANDED_RESULTS = {"failed", "killed"}  # Lands log rows of attempts that did not land.
PUSH_SUBJECT = "update by push"
NO_CI_DATA = "no CI data"
RED_CONCLUSIONS = {"failure", "timed_out", "startup_failure"}
RUN_LIMIT = 1000  # GitHub's filtered workflow-run result ceiling.
CI_LOOKBACK = timedelta(weeks=1)  # Detect incidents already open at the start.
COMMAND_TIMEOUT_SECONDS = 120
PER_HUNDRED_LANDS = 100
MIN_CHECK_COVERAGE = 0.80  # Ledger 1800: suppress the rate below 80% coverage.
P95 = 0.95  # Nearest-rank empirical percentile.
UNRUN_CONCLUSIONS = {None, "cancelled", "skipped"}  # A job that gave no test result.
# Ledger 1800 review: a red is not carried across unobserved time. One day is the report's
# smallest bucket (lands_per_day); demo-app ran no workflow at all from 2026-12-06 to 12-13.
CI_GAP = timedelta(days=1)
NO_DATA = "insufficient data"


def utc(value):
    """Interpret a date or naive timestamp as UTC."""
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


def iso(moment):
    return moment.isoformat().replace("+00:00", "Z")


def read_command(*args):
    result = subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace",
                            timeout=COMMAND_TIMEOUT_SECONDS)
    if result.returncode:
        raise ValueError(f"{args[0]} exited {result.returncode}: {result.stderr.strip()}")
    return result.stdout


def load_run_jobs(repo, runs, commits, end):
    for run in runs:
        if run["headSha"] not in commits or utc(run["createdAt"]) >= end:
            continue
        endpoint = f"repos/{repo}/actions/runs/{run['databaseId']}/jobs?filter=all&per_page=100"
        # Sequential requests, including pagination. Any HTTP error aborts collection.
        pages = json.loads(read_command("gh", "api", "--paginate", "--slurp", endpoint))
        run["jobs"] = [job for page in pages for job in page["jobs"]]


def list_runs(args, start, end):
    """Main push runs of the workflow, or None when the repository does not have it."""
    try:
        # A single CLI call, with sequential pagination and no application retries.
        runs = json.loads(read_command(
            "gh", "run", "list", "--repo", args.github_repo, "--branch", MAIN, "--event", "push",
            "--workflow", args.workflow, "--created", f"{iso(start - CI_LOOKBACK)}..{iso(end)}",
            "--limit", str(RUN_LIMIT), "--json", RUN_FIELDS))
    except ValueError as error:
        absent = (f"workflow {args.workflow} not found", "could not find any workflows")
        if any(message in str(error) for message in absent):
            return None
        raise
    if len(runs) >= RUN_LIMIT:
        raise ValueError(f"{args.workflow} run history reached the query limit")
    return runs


def load_inputs(args, start, end, parser):
    if args.fixtures:
        root = args.fixtures
        reflog = root / "reflog.tsv"
        return (
            root / "lands.jsonl", (root / "git.tsv").read_text(encoding="utf-8"),
            reflog.read_text(encoding="utf-8") if reflog.exists() else "",
            json.loads((root / "runs.json").read_text(encoding="utf-8")),
            json.loads((root / "ledger.json").read_text(encoding="utf-8")),
        )
    if not args.checkout or not args.github_repo:
        parser.error("live mode requires --checkout and --github-repo")
    # An old commit can reach main during the report window. Keep the first-parent
    # history intact until push_times can map reflog updates to their commits.
    git = read_command("git", "-C", str(args.checkout), "log", TRACKING_REF, "--first-parent",
                       "--format=%H%x09%cI")
    reflog = read_command("git", "-C", str(args.checkout), "reflog", "show",
                          f"refs/remotes/{TRACKING_REF}", "--date=iso-strict",
                          "--format=%H%x09%gd%x09%gs")
    ledger = json.loads(read_command(sys.executable, str(args.flowstate_cli), "list",
                                     "--all", "--repo", args.repo, "--json"))
    runs = list_runs(args, start, end)
    commits = {line.split("\t")[0] for line in git.splitlines()}
    load_run_jobs(args.github_repo, runs or [], commits, end)
    return args.lands_log, git, reflog, runs, ledger


def push_times(reflog, shas):
    """When each commit reached origin/main, from the reflog's own push entries.

    shas is the first-parent history, newest first. A push covers its tip and the
    commits down to the previous tip; only the tip when that one is not listed.
    """
    position = {sha: index for index, sha in enumerate(shas)}
    entries = [line.split("\t") for line in reflog.splitlines()]
    times = {}
    for index, (tip, selector, subject) in enumerate(entries):
        if subject != PUSH_SUBJECT or tip not in position:
            continue
        first = position[tip]
        previous = entries[index + 1][0] if index + 1 < len(entries) else None
        moment = utc(selector.partition("@{")[2].rstrip("}"))
        for sha in shas[first:position.get(previous, first + 1)]:
            times[sha] = moment
    return times


def attempt_start(row, completed):
    # 'start' in a land row is the branch reflog timestamp, not attempt start.
    seconds = row.get("run_s")
    return None if seconds is None else completed - timedelta(seconds=seconds)


def land_metrics(log, repo, start, end):
    lands_per_day = Counter()
    failures = Counter()
    ready_by_branch = {}
    elapsed = []
    events = []
    with log.open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("repo") != repo:
                continue
            stamp = row.get("landed")
            if not stamp and row.get("result") in UNLANDED_RESULTS:
                # A hard-killed attempt has only the time land recovery reconciled it.
                stamp = row.get("finished") or row.get("reconciled_at")
            if stamp and (completed := utc(stamp)) < end:
                events.append((completed, row))
    for completed, row in sorted(events, key=lambda event: event[0]):
        branch = row["branch"]
        begun = attempt_start(row, completed)
        if begun is not None:
            ready_by_branch[branch] = min(begun, ready_by_branch.get(branch, begun))
        if row.get("landed"):
            ready = ready_by_branch.pop(branch, None)
            if completed >= start:
                lands_per_day[completed.date()] += 1
                if ready is not None:
                    elapsed.append((completed - ready).total_seconds())
        elif completed >= start:
            unnamed = "killed" if row["result"] == "killed" else "unknown"
            failures[row.get("reason_code") or unnamed] += 1
    return lands_per_day, elapsed, failures


def run_attempts(run):
    """(number, jobs, is latest) per attempt, leaving out jobs a rerun copied forward."""
    numbered = {}
    seen = set()
    for job in sorted(run.get("jobs", []), key=lambda job: job.get("run_attempt", 1)):
        number = job.get("run_attempt", 1)
        identity = (job.get("name"), job.get("completed_at"))
        if number > 1 and identity[1] and identity in seen:
            continue
        seen.add(identity)
        numbered.setdefault(number, []).append(job)
    latest = max([run.get("attempt", 1), *numbered])
    return [(number, jobs, number == latest) for number, jobs in numbered.items()]


def history_missing(run):
    """A rerun whose earlier attempts are not all in the job list cannot be reconstructed."""
    present = {job.get("run_attempt", 1) for job in run.get("jobs", [])}
    return not set(range(1, run.get("attempt", 1))) <= present


def job_results(run, jobs, end):
    """(moment, job) of each test result dated before the exclusive end."""
    for job in jobs:
        if job["conclusion"] not in UNRUN_CONCLUSIONS:
            completed = utc(job.get("completed_at") or run["updatedAt"])
            if completed < end:
                yield completed, job


def attempt_conclusion(run, jobs, latest, end):
    """How an attempt had finished by the end, or None if it had not.

    Only the latest attempt may read the run's own state; a rerun overwrites it.
    """
    if latest:
        done = run["status"] == "completed" and utc(run["updatedAt"]) < end
        return run["conclusion"] if done else None
    finished = [job for job in jobs if job.get("completed_at") and utc(job["completed_at"]) < end]
    if not jobs or len(finished) < len(jobs):
        return None
    results = {job["conclusion"] for job in jobs}
    if results & RED_CONCLUSIONS:
        return "failure"
    return "cancelled" if "cancelled" in results else "success"


def attempt_events(run, number, jobs, latest, end):
    """(started, events); an event is (moment, run created, conclusion or "" if only seen)."""
    created = utc(run["createdAt"])
    conclusion = attempt_conclusion(run, jobs, latest, end)
    if not conclusion:
        return created, []
    stamps = [job.get("started_at") or job.get("completed_at") for job in jobs]
    started = created if number == 1 else min((utc(stamp) for stamp in stamps if stamp), default=created)
    results = list(job_results(run, jobs, end))
    events = [(moment, created, job["conclusion"] if job["conclusion"] in RED_CONCLUSIONS else "")
              for moment, job in results]
    if events and conclusion == "success":
        green = utc(run["updatedAt"]) if latest else max(moment for moment, _ in results)
        events.append((green, created, "success"))
    return started, events


def observed_stretches(runs, end):
    """Yield (last result, events) for attempts no more than CI_GAP apart.

    A span stays within one attempt, so a late rerun cannot fill the gap before it.
    """
    attempts = [attempt_events(run, *attempt, end) for run in runs for attempt in run_attempts(run)]
    last, events = None, []
    for started, found in sorted(attempts, key=lambda attempt: attempt[0]):
        if not found:
            continue
        if events and started - last > CI_GAP:
            yield last, events
            last, events = None, []
        latest = max(moment for moment, _, _ in found)
        last = latest if last is None else max(last, latest)
        events += found
    if events:
        yield last, events


def red_incidents(runs, start, end):
    """Incidents opened in the window, plus the final state of one already open at its start."""
    red_since = latest = carry = None
    starts, recovered, unknown = [], [], 0
    for last, events in observed_stretches(runs, end):
        for moment, created, conclusion in sorted(events):
            if not conclusion or (latest is not None and created < latest):
                continue
            latest = created
            if conclusion == "success":
                if red_since is not None and red_since >= start:
                    recovered.append((moment - red_since).total_seconds())
                elif red_since is not None and moment >= start:
                    carry = "recovered"
                red_since = None
            elif red_since is None:
                red_since = moment
                if moment >= start:
                    starts.append(iso(moment))
        # Silence longer than CI_GAP before the next run, or before the end.
        if red_since is not None and end - last > CI_GAP:
            if red_since >= start:
                unknown += 1
            elif last + CI_GAP >= start:
                carry = "recovery_unknown"
            red_since = None
    if red_since is not None and red_since < start:
        carry = "unrecovered"
    return starts, recovered, unknown, {"incidents": int(carry is not None), "state": carry}


def red_main(runs, start, end, checked_count, commit_count, land_count):
    """Incidents and their recovery.

    per_100_lands takes land_count from this machine's lands log only, while the
    incidents come from all machines' pushes to main.
    """
    starts, recovered, unknown, carry_in = red_incidents(runs, start, end)
    observed = {
        "incidents": len(starts),
        "recovered_seconds": recovered,
        "unrecovered": len(starts) - len(recovered) - unknown,
        "recovery_unknown": unknown,
        "incident_starts": starts,
        "carry_in": carry_in,
    }
    coverage = f"{checked_count}/{commit_count}"
    if commit_count and checked_count / commit_count >= MIN_CHECK_COVERAGE:
        rate = len(starts) * PER_HUNDRED_LANDS / land_count if land_count else NO_DATA
        return {**observed, "per_100_lands": rate, "coverage": coverage}
    report = {**dict.fromkeys(observed, NO_DATA), "per_100_lands": NO_DATA, "coverage": coverage}
    if checked_count or starts or carry_in["incidents"]:
        report["partial_observed"] = observed
    return report


def check_coverage(runs, shas, workflow, end):
    """(commits with a suite result, how each of their runs had finished by the end)."""
    skipped = NON_SUITE_JOBS.get(workflow, set())
    checked, conclusions = set(), Counter()
    for run in runs:
        if run["headSha"] not in shas:
            continue
        known = []
        for number, jobs, latest in run_attempts(run) or [(1, [], True)]:
            conclusion = attempt_conclusion(run, jobs, latest, end)
            if not conclusion:
                continue
            known.append((number, conclusion))
            if any(job["conclusion"] in SUITE_RESULTS and job.get("name") not in skipped
                   for _, job in job_results(run, jobs, end)):
                checked.add(run["headSha"])
        if known:
            conclusions[max(known)[1]] += 1
    return checked, conclusions


def summarize(repo, start, end, workflow, log, git, reflog, runs, ledger):
    dated = dict(line.split("\t") for line in git.splitlines())
    pushed = push_times(reflog, list(dated))
    commits = {sha: pushed.get(sha) or utc(stamp) for sha, stamp in dated.items()}
    landed_shas = {sha for sha, stamp in commits.items() if start <= stamp < end}
    commit_count = len(landed_shas)
    main_checks = [run for run in runs or []
                   if run["headSha"] in commits and utc(run["createdAt"]) < end]
    unavailable = [run for run in main_checks if history_missing(run)]
    usable = [run for run in main_checks if run not in unavailable]
    checked_shas, conclusions = check_coverage(usable, landed_shas, workflow, end)
    lands_per_day, elapsed, failures = land_metrics(log, repo, start, end)
    elapsed.sort()
    days = {}
    day = start.date()
    while datetime.combine(day, datetime.min.time(), timezone.utc) < end:
        days[day.isoformat()] = lands_per_day[day]
        day += timedelta(days=1)

    def attempts(count):
        return {"count": count, "per_commit": count / commit_count if commit_count else None}

    return {
        "repo": repo, "workflow": workflow, "start_utc": iso(start), "end_exclusive_utc": iso(end),
        "lands_per_day": days, "logged_lands": sum(days.values()), "first_parent_commits": commit_count,
        "ready_to_landed_seconds": {
            "samples": len(elapsed), "missing": sum(days.values()) - len(elapsed),
            "median": statistics.median(elapsed) if elapsed else None,
            "p95": elapsed[math.ceil(P95 * len(elapsed)) - 1] if elapsed else None,
        },
        "failed_or_killed_attempts_per_landed_commit": {
            "total": attempts(sum(failures.values())),
            "by_reason": {reason: attempts(count) for reason, count in sorted(failures.items())},
        },
        "commit_times": {"push": len(landed_shas & pushed.keys()),
                         "commit_date_fallback": len(landed_shas - pushed.keys())},
        "red_main": NO_CI_DATA if runs is None else red_main(
            usable, start, end, len(checked_shas), commit_count, sum(days.values())),
        "check_runs_returned": sum(utc(run["createdAt"]) < end for run in runs or []),
        "check_coverage": NO_CI_DATA if runs is None else {
            "commits_with_completed_check": len(checked_shas),
            "commits_without_completed_check": commit_count - len(checked_shas),
            "completed_conclusions": dict(sorted(conclusions.items())),
        },
        "history_unavailable": [run.get("databaseId") or run["headSha"] for run in unavailable],
        "ledger_landed_updates": sum(
            item["state"] == "landed" and bool(item.get("updated")) and start <= utc(item["updated"]) < end
            for item in ledger
        ),
    }


def saved_week(output, end, workflow):
    """True when this week was saved closed, so it must not be computed again."""
    if not output.exists():
        return False
    saved = json.loads(output.read_text(encoding="utf-8"))
    if not saved.get("closed"):
        return False
    if saved["end_exclusive_utc"] != iso(end):
        raise ValueError(f"{output} is already saved with end {saved['end_exclusive_utc']}")
    if not saved.get("workflow"):
        raise ValueError(f"{output} is already saved without a workflow")
    if saved["workflow"] != workflow:
        raise ValueError(f"{output} is already saved with workflow {saved['workflow']}")
    return True


def write_week(args, output, parser):
    closed = args.end <= datetime.now(timezone.utc)
    inputs = load_inputs(args, args.start, args.end, parser)
    metrics = summarize(args.repo, args.start, args.end, args.workflow, *inputs)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps({**metrics, "closed": closed}, indent=2) + "\n"
    output.write_text(text, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="repository key in the lands log and ledger")
    parser.add_argument("--start", type=utc, required=True, help="inclusive UTC date or timestamp")
    parser.add_argument("--end", type=utc, required=True, help="exclusive UTC date or timestamp")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--checkout", type=Path, help="local checkout with a current origin/main")
    parser.add_argument("--github-repo", help="OWNER/REPO for gh run list")
    parser.add_argument("--workflow", default=WORKFLOW, help="workflow file that runs the suites")
    parser.add_argument("--lands-log", type=Path, default=LANDS_LOG)
    parser.add_argument("--flowstate-cli", type=Path, default=FLOWSTATE_CLI)
    parser.add_argument("--fixtures", type=Path, help="directory with offline inputs")
    args = parser.parse_args()
    if not re.fullmatch(r"[\w.-]+", args.repo) or args.start >= args.end:
        parser.error("expected a repository key and a start before the end")
    output = args.output_dir / f"{args.repo}-{args.start.date()}.json"
    try:
        if not saved_week(output, args.end, args.workflow):
            write_week(args, output, parser)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"delivery metrics: {error}\n")
    print(output)


if __name__ == "__main__":
    main()
