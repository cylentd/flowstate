"""Register the scheduler jobs declared in scripts/jobs.ps1, so a rebuilt machine gets its schedule back."""

import json
import os
from pathlib import Path
import subprocess
import sys

import launchd_jobs
from install_entrypoints import default_jobs
from install_extras import EXTRAS
from personal_jobs import LEGACY_CATALOG

SCRIPT = "scripts/register-jobs.ps1"


def default_job_names(root):
    return default_jobs((root / LEGACY_CATALOG).read_text(encoding="utf-8-sig"))


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key in .flowstate/config.json")
        result[key] = value
    return result


def _valid_preserved_name(name):
    # Native PowerShell -File receives the names as a single comma-separated argument.
    return (isinstance(name, str) and bool(name) and name == name.strip() and name.isprintable()
            and not name.startswith("-") and not any(char in name for char in ',"*?[]\\/'))


def install_options(home):
    """The install settings in Flowstate's config, all checked before anything is planned."""
    try:
        config = json.loads((home / ".flowstate/config.json").read_text(encoding="utf-8-sig"),
                            object_pairs_hook=_unique_json_object)
    except FileNotFoundError:
        return {}
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ValueError(f"invalid JSON in .flowstate/config.json: {error}") from error
    if not isinstance(config, dict):
        raise ValueError(".flowstate/config.json must contain an object")
    install = config.get("install", {})
    if not isinstance(install, dict):
        raise ValueError("install must be an object in .flowstate/config.json")
    if install.keys() - {"allJobs", "extras", "preserveDisabledJobs"}:
        raise ValueError("unknown install option in .flowstate/config.json; "
                         "expected allJobs, extras or preserveDisabledJobs")
    if not isinstance(install.get("allJobs", False), bool):
        raise ValueError("install.allJobs must be a boolean")
    extras = install.get("extras", [])
    if not isinstance(extras, list) or not all(name in EXTRAS for name in extras):
        raise ValueError(f"install.extras must be an array of {', '.join(EXTRAS)}")
    preserve = install.get("preserveDisabledJobs", [])
    if not isinstance(preserve, list) or not all(map(_valid_preserved_name, preserve)):
        raise ValueError("install.preserveDisabledJobs must be an array of valid task names")
    return install


def configured_jobs(home):
    install = install_options(home)
    return install.get("allJobs", False), tuple(install.get("preserveDisabledJobs", []))


def jobs_command(root, names, check, preserve_disabled_jobs):
    command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(root / SCRIPT)]
    if check:
        command.append("-Check")
    if names:
        command += ["-Only", ",".join(names)]
    if preserve_disabled_jobs:
        command += ["-PreserveDisabledJobs", ",".join(preserve_disabled_jobs)]
    return command


def sync_jobs(plan, root, *, check, all_jobs, isolated, preserve_disabled_jobs=(), run=subprocess.run):
    """Register (or with check, verify) the jobs; True when every selected job is in place.

    Skipped on an isolated home: the scheduler is machine state, not home state. macOS runs the jobs
    marked Mac through launchd. Other systems have no scheduler here.
    """
    names = None if all_jobs else default_job_names(root)
    if not isolated and os.name != "nt" and sys.platform == "darwin":
        return launchd_jobs.sync(plan, root, Path.home(), check=check, preserve=preserve_disabled_jobs, run=run)
    if isolated or os.name != "nt":
        plan.report("jobs", True, f"skipped (isolated home or no scheduler); defaults: {', '.join(names or [])}")
        return True
    ok = run(jobs_command(root, names, check, preserve_disabled_jobs)).returncode == 0
    plan.report("jobs", ok, "scheduler jobs from scripts/jobs.ps1" + ("" if ok else "  run install.ps1 -Check"))
    return ok


def remove_jobs(plan, root, *, check, isolated, run=subprocess.run):
    """Unregister (or with check, list) every job an install registered; True when none is left."""
    if not isolated and os.name == "nt":
        gone = run([*jobs_command(root, None, check, ()), "-Remove"]).returncode == 0
        plan.problems += not gone
        return gone
    if not isolated and sys.platform == "darwin":
        return launchd_jobs.remove(plan, root, Path.home(), check=check, run=run)
    return True


def settle_jobs(plan, root, *, wanted, decided, check, isolated, run=subprocess.run, **options):
    """Register the jobs this install includes, or remove them when this run decided to leave them out."""
    if wanted:
        return sync_jobs(plan, root, check=check, isolated=isolated, run=run, **options)
    return not decided or remove_jobs(plan, root, check=check, isolated=isolated, run=run)
