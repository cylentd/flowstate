"""Append one JSON line per land-gate run to gate-log.jsonl.

The log lives in $AGENT_LAND_HOME, else ~/.agent-land. `log_run` never raises:
a logging failure must not change the gate's result.
"""
import json
import os
import subprocess
from datetime import datetime, timezone

LOG_NAME = "gate-log.jsonl"
HOME_ENV = "AGENT_LAND_HOME"
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
GIT_TIMEOUT_S = 10  # a hung git must not hang the land


def log_dir():
    return os.environ.get(HOME_ENV) or os.path.join(os.path.expanduser("~"), ".agent-land")


def log_path():
    return os.path.join(log_dir(), LOG_NAME)


def git_out(root, *args):
    done = subprocess.run(
        ["git", "-C", root, *args], capture_output=True, text=True, timeout=GIT_TIMEOUT_S
    )
    return done.stdout.strip() if done.returncode == 0 else ""


def repo_name(root):
    """Folder name of the main checkout, so a worktree logs under its repo."""
    common = git_out(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if common:
        return os.path.basename(os.path.dirname(common.rstrip("/\\")))
    return os.path.basename(os.path.abspath(root))


def log_run(root, results):
    """results: [(check name, code)] for the checks that ran."""
    try:
        entry = {
            "time": datetime.now(timezone.utc).strftime(TIME_FORMAT),
            "repo": repo_name(root),
            "branch": git_out(root, "symbolic-ref", "--short", "HEAD") or "(detached)",
            "checks": [{"name": n, "code": c} for n, c in results],
        }
        os.makedirs(log_dir(), exist_ok=True)
        with open(log_path(), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
    except Exception:  # noqa: BLE001 - logging must never change the gate result
        pass
