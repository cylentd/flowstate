"""Register the scheduler jobs declared in scripts/jobs.ps1, so a rebuilt machine gets its schedule back."""

import json
import os
import subprocess

from install_entrypoints import default_jobs
from personal_jobs import LEGACY_CATALOG

SCRIPT = "scripts/register-jobs.ps1"


def default_job_names(root):
    return default_jobs((root / LEGACY_CATALOG).read_text(encoding="utf-8-sig"))


def configured_all_jobs(home):
    """True when the user's ~/.flowstate/config.json says `"install": {"allJobs": true}` (a user override)."""
    try:
        config = json.loads((home / ".flowstate/config.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return False
    install = config.get("install") if isinstance(config, dict) else None
    return isinstance(install, dict) and install.get("allJobs") is True


def jobs_command(root, names, check):
    command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(root / SCRIPT)]
    if check:
        command.append("-Check")
    if names:
        command += ["-Only", ",".join(names)]
    return command


def sync_jobs(plan, root, *, check, all_jobs, isolated, run=subprocess.run):
    """Register (or with check, verify) the jobs; True when every selected job is in place.

    Skipped on an isolated home and off Windows: Task Scheduler is machine state, not home state.
    """
    names = None if all_jobs else default_job_names(root)
    if isolated or os.name != "nt":
        plan.report("jobs", True, f"skipped (isolated home or no Task Scheduler); defaults: {', '.join(names or [])}")
        return True
    ok = run(jobs_command(root, names, check)).returncode == 0
    plan.report("jobs", ok, "scheduler jobs from scripts/jobs.ps1" + ("" if ok else "  run install.ps1 -Check"))
    return ok
