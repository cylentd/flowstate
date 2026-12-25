"""Register the jobs.ps1 entries marked `Mac = $true` as launchd agents, so each is still declared once."""
from collections import namedtuple
import os
from pathlib import Path
import plistlib
import re
import subprocess
import time

from install_python import stable_python
from personal_jobs import LEGACY_CATALOG
import run_job

Job = namedtuple("Job", "name script minutes")
SECONDS_PER_MINUTE = 60
LOAD_ATTEMPTS = 5  # bootout can return before the old agent is gone; bootstrap then fails
NICE = 10  # cleanup gives way to agents and builds
ENTRY = re.compile(r"^    @\{\n(.*?)^    \}", re.M | re.S)
MARKED = re.compile(r"^[^#\n]*\bMac = \$true", re.M)
NAME = re.compile(r'\bName = "([^"]+)"')
SCRIPT = re.compile(r"^[^#\n]*\$JobsRepo\\(scripts\\[\w-]+\.py)\b", re.M)
MINUTES = re.compile(r"^[^#\n]*\bEveryMinutes = (\d+)", re.M)
# launchd gives an agent a bare PATH; git's credential helper and the sweep need these.
TOOLS = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin")


def mac_jobs(catalog):
    jobs = []
    for body in ENTRY.findall(catalog):
        if not MARKED.search(body):
            continue
        name = NAME.search(body).group(1)
        script, minutes = SCRIPT.search(body), MINUTES.search(body)
        if not script or not minutes:
            raise ValueError(f"{name}: a Mac job needs a $JobsRepo\\scripts\\*.py script and EveryMinutes")
        jobs.append(Job(name, script.group(1).replace("\\", "/"), int(minutes.group(1))))
    return jobs


def account():
    """(uid, home folder) of the logged-in account, whatever HOME says."""
    import pwd  # POSIX only

    return os.getuid(), Path(pwd.getpwuid(os.getuid()).pw_dir)


def agent(job, home):
    log = str(home / ".agent-jobs" / f"{job.name}.launchd.log")
    return plistlib.dumps({
        "Label": f"flowstate.{job.name}",
        "ProgramArguments": [str(stable_python()), str(home / run_job.CODE / "scripts/run_job.py"), job.script],
        "StartInterval": job.minutes * SECONDS_PER_MINUTE,
        "EnvironmentVariables": {"PATH": ":".join(TOOLS)},
        "StandardOutPath": log, "StandardErrorPath": log,
        "ProcessType": "Background", "LowPriorityIO": True, "Nice": NICE,
    })


def sync(plan, root, home, *, check, preserve=(), run=subprocess.run):
    """Load (or with check, verify) each agent; True when all are in place."""
    uid, account_home = account()
    if home.resolve() != account_home.resolve():
        plan.report("jobs", True, "skipped (HOME is not this account's; launchd is per account)")
        return True
    domain, before = f"gui/{uid}", plan.problems

    def launchctl(*args):
        return run(["launchctl", *args], capture_output=True, text=True)

    for job in mac_jobs((root / LEGACY_CATALOG).read_text(encoding="utf-8-sig")):
        target = f"{domain}/flowstate.{job.name}"
        plist = home / "Library/LaunchAgents" / f"flowstate.{job.name}.plist"
        loaded = launchctl("print", target).returncode == 0
        if job.name in preserve:
            plan.report("jobs", not loaded, f"{job.name}  {'EXPECTED DISABLED' if loaded else 'DISABLED (preserved)'}")
            continue
        wanted, wrapper = agent(job, home), home / run_job.CODE / "scripts/run_job.py"
        ok = loaded and wrapper.is_file() and plist.is_file() and plist.read_bytes() == wanted
        detail = f"{job.name} through launchd every {job.minutes} min"
        if not ok and not check:
            ok, error = register(launchctl, domain, target, loaded, plist, wanted, home, wrapper)
            detail += error
        plan.report("jobs", ok, detail)
    return plan.problems == before


def register(launchctl, domain, target, loaded, plist, wanted, home, wrapper):
    """Returns (ok, error text)."""
    run_job.refresh(home)
    if not wrapper.is_file():
        return False, f"  {wrapper} is missing; it arrives when origin/main has it"
    for folder in (plist.parent, home / ".agent-jobs"):
        folder.mkdir(parents=True, exist_ok=True)
    if loaded:
        launchctl("bootout", target)
    plist.write_bytes(wanted)
    for attempt in range(LOAD_ATTEMPTS):
        time.sleep(attempt)
        done = launchctl("bootstrap", domain, str(plist))
        if done.returncode == 0:
            break
    return done.returncode == 0, "" if done.returncode == 0 else f"  launchctl: {done.stderr.strip()}"
