"""Run repository maintenance and report host pressure. --dry-run prints a read-only plan.

Exit codes: 0 clean, 1 a check or maintenance step failed, 2 memory or commit pressure alert.
The report's "threads" entry is informational only and never changes the exit code."""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

import worktree_sweep
from worktree_sweep_git import T3_RETENTION_S, stale_t3_refs

# Maintenance watermarks. Keep a month of merged T3 checkpoint history.
LOOSE_LIMIT, PACK_LIMIT = 500, 3
PRESSURE_LIMIT = 85
PERCENT = 100
BASE = "refs/remotes/origin/main"
TIMEOUT = 120
DEFAULT_LEDGER_ARCHIVE_DAYS = 14  # Keep two weeks of closed attempts/tombstones in hot ledger.json.
FLOWSTATE_CLI = Path(__file__).resolve().parents[1] / "shared/skills/flowstate/scripts/flowstate.py"
THREAD_PROVIDER = None  # A host wrapper sets a callable returning thread findings. Unset, the report says "unknown": no threads were checked.


def output(*args):
    return subprocess.run(args, check=True, timeout=TIMEOUT, stdout=subprocess.PIPE,
                          text=True, encoding="utf-8", errors="surrogateescape").stdout


def linux_pressure(info):
    values = {name: int(value) for name, value in re.findall(r"^(\w+):\s+(\d+)", info, re.M)}
    used = 1 - values["MemAvailable"] / values["MemTotal"]
    commit = values["Committed_AS"] / values["CommitLimit"] if values.get("CommitLimit") else 0
    return PERCENT * max(used, commit)


def mac_pressure(stats, total):
    page = int(re.search(r"page size of (\d+)", stats).group(1))
    pages = {key: int(count) for key, count in re.findall(r"^Pages ([\w ]+):\s+(\d+)", stats, re.M)}
    available = pages["free"] + pages["inactive"] + pages.get("speculative", 0)
    return PERCENT * (1 - page * available / total)


def pressure():
    if sys.platform == "win32":
        script = ("$os = Get-CimInstance Win32_OperatingSystem; "
                  "$mem = Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory; "
                  "@($os.TotalVisibleMemorySize,$os.FreePhysicalMemory,"
                  "$mem.CommittedBytes,$mem.CommitLimit) | ConvertTo-Json -Compress")
        total, free, committed, limit = json.loads(output("powershell", "-NoProfile", "-Command", script))
        return PERCENT * max(1 - free / total, committed / limit)
    if sys.platform == "darwin":
        return mac_pressure(output("vm_stat"), int(output("sysctl", "-n", "hw.memsize")))
    return linux_pressure(Path("/proc/meminfo").read_text(encoding="ascii"))


def alert(percent):
    return 2 if percent > PRESSURE_LIMIT else 0


def needs_gc(stats):
    values = dict(line.split(": ", 1) for line in stats.splitlines() if ": " in line)
    return int(values["count"]) > LOOSE_LIMIT or int(values["packs"]) > PACK_LIMIT


def candidates(rows):
    result = []
    for row in rows.splitlines():
        name, checkout = row.split("\0", 1)
        if not checkout and name not in {"main", "master"}:
            result.append(name)
    return result


def thread_hygiene(provider=None):
    """Report-only thread check. Thread state lives on the host, so the caller injects a provider
    returning a list of finding strings. With none, or on failure, the status is unknown."""
    if provider is None:
        return {"status": "unknown", "findings": []}
    try:
        findings = list(provider())
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"status": "unknown", "findings": []}
    return {"status": "findings" if findings else "clean", "findings": findings}


def maintain_ledger(dry_run, archive_days=DEFAULT_LEDGER_ARCHIVE_DAYS):
    """Prune dead git_metadata and archive aged closed history from the active Flowstate ledger."""
    if not FLOWSTATE_CLI.is_file():
        return {"status": "unavailable"}
    store_proc = subprocess.run([sys.executable, str(FLOWSTATE_CLI), "store-path"],
                                capture_output=True, text=True, timeout=TIMEOUT)
    if store_proc.returncode != 0 or not store_proc.stdout.strip():
        return {"status": "no-store"}
    ledger_file = Path(store_proc.stdout.strip()) / "ledger.json"
    if not ledger_file.is_file():
        return {"status": "no-ledger"}
    cmd = [sys.executable, str(FLOWSTATE_CLI), "compact-ledger", "--archive-days", str(archive_days), "--json"]
    if dry_run:
        cmd.append("--dry-run")
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT, check=True)
    return json.loads(done.stdout)


def process_commands():
    if sys.platform == "win32":
        return worktree_sweep.process_cmdlines()
    try:
        return output("ps", "-ax", "-o", "command=").splitlines()
    except (OSError, subprocess.SubprocessError):
        return None  # The sweep protects every worktree if process inspection fails.


def maintain(repo, dry_run, report):
    def git(*args):
        return output("git", "-C", str(repo), *args)

    root = Path(git("rev-parse", "--show-toplevel").strip())
    # Preserve branches checked out at entry even if the sweep retires their worktrees.
    branches = candidates(git("for-each-ref", "--merged=" + BASE,
                              "--format=%(refname:strip=2)%00%(worktreepath)%(symref)", "refs/heads/"))
    result = worktree_sweep.sweep(worktree_sweep.Config.default(), repo=str(root),
                                 dry_run=dry_run, cmdlines=process_commands, prune_refs=False)
    report["sweep"] = result.summary
    if result.aborted:
        raise RuntimeError(result.summary)

    report["branches"], report["refs"] = [], []
    for branch in branches:
        if not dry_run:
            # Recheck containment after the sweep. Git also refuses a concurrent checkout.
            if branch not in candidates(git("for-each-ref", "--merged=" + BASE,
                                            "--format=%(refname:strip=2)%00%(worktreepath)%(symref)",
                                            "refs/heads/" + branch)):
                continue
            try:
                git("branch", "-d", "--", branch)
            except subprocess.CalledProcessError:
                report.setdefault("retained", []).append(branch)
                continue
        report["branches"].append(branch)
    for ref, oid in stale_t3_refs(repo, BASE, time.time() - T3_RETENTION_S):
        if not dry_run:
            git("update-ref", "--no-deref", "-d", ref, oid)
        report["refs"].append(ref)
    report["gc"] = needs_gc(git("count-objects", "-v"))
    if report["gc"] and not dry_run:
        git("-c", "gc.packRefs=false", "gc", "--auto")


def publish(report, dry_run):
    payload = json.dumps(report, sort_keys=True)
    print(payload)
    if dry_run:
        return
    jobs = Path.home() / ".agent-jobs"
    jobs.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=jobs, mode="w", delete=False) as stream:
        stream.write(payload + "\n")
    os.replace(stream.name, jobs / "ops-watchdog.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.dry_run:
        os.environ["GIT_OPTIONAL_LOCKS"] = "0"
    report = {"dry_run": args.dry_run, "repo": str(args.repo.resolve()),
              "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat()}
    status = 0
    try:
        percent = pressure()
        report["pressure_percent"] = round(percent, 2)
        status = alert(percent)
        if status:
            report["warning"] = f"Memory or commit pressure exceeds {PRESSURE_LIMIT}%"
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, ZeroDivisionError, AttributeError) as exc:
        report["pressure_error"] = str(exc)
        status = 1
    try:
        maintain(args.repo, args.dry_run, report)
    except (OSError, subprocess.SubprocessError, RuntimeError, ValueError, KeyError) as exc:
        report["maintenance_error"] = str(exc)
        status = status or 1
    try:
        report["ledger_compact"] = maintain_ledger(args.dry_run)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        report["ledger_compact_error"] = str(exc)
    report["threads"] = thread_hygiene(THREAD_PROVIDER)
    publish(report, args.dry_run)
    return status


if __name__ == "__main__":
    sys.exit(main())
