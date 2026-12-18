"""Queues anything new that gives code a way back onto this PC, and the firewall rule going off.

Malicious extensions, packages and repos run as this user, and most need one of these five
footholds to survive a restart or let an attacker in: an SSH key, a Startup item, a scheduled
task, a Run key, or an SSH server. The Cursor marketplace payload (2026-10-29) used four of them.
The rule from egress-guard.ps1 is a sixth kind of item: it being off is the finding, so it alerts once.

Each new item goes to alerts.log (history) and unseen.txt (the queue guard-watch.ps1 shows on screen
until dismissed). The first run saves a baseline and reports nothing. The queue is written before the
baseline moves, so no finding can be lost in between. A snapshot that fails raises before either
file changes; the log then stops moving and install.ps1 -Check says so.
"""
import csv
import datetime
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HOME = Path(os.environ.get("USERPROFILE", str(Path.home())))
GUARD_DIR = HOME / ".agent-guard"
BASELINE = GUARD_DIR / "baseline.json"
ALERTS = GUARD_DIR / "alerts.log"
UNSEEN = GUARD_DIR / "unseen.txt"
HEARTBEAT = GUARD_DIR / "watch.log"

REPO_OLD_NAME = "agent-config"
REPO_NEW_NAME = "flowstate"
_repo_home_warned = False


def repo_home(home=None):
    """Checkout path; same rules as scripts/repo-home.ps1 (old name until #711 renames it, junction left behind)."""
    global _repo_home_warned
    override = os.environ.get("FLOWSTATE_HOME")
    if override:
        return Path(override)
    root = Path(home or HOME)
    old, new = root / "Github" / REPO_OLD_NAME, root / "Projects" / REPO_NEW_NAME
    if old.exists() and new.exists():
        if old.is_junction() or old.is_symlink():
            return new
        if not _repo_home_warned:
            _repo_home_warned = True
            print(f"warning: both {old} and {new} are real directories; using {old}", file=sys.stderr)
        return old
    return new if new.exists() else old


EGRESS_SCRIPT = Path(__file__).resolve().parent / "egress-guard.ps1"
FIREWALL_OFF = ("outbound rule is off. In an admin PowerShell: "
                f"{repo_home()}\\scripts\\egress-guard.ps1")
STARTUP_SUFFIX = Path("Microsoft/Windows/Start Menu/Programs/Startup")
SSH_KEY_FILES = [HOME / ".ssh/authorized_keys", Path("C:/ProgramData/ssh/administrators_authorized_keys")]
SSH_SERVER = Path("C:/Windows/System32/OpenSSH/sshd.exe")
RUN_KEY = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run"
WINDOWS_TASK_PREFIX = "\\microsoft\\"
# A task's GUID and a Run value's version change on routine updates, so they compare as placeholders.
GUID = re.compile(r"\{?[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\}?", re.IGNORECASE)
VERSION = re.compile(r"\d+(?:\.\d+)+")
CAMPAIGN_NUMBER = re.compile(r"\d{12,}")  # Windows' SoftLanding tasks end in one


def run(*command):
    done = subprocess.run(command, capture_output=True, encoding="oem", errors="replace", check=True,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    return done.stdout


def parse_task_names(csv_text):
    """schtasks /fo csv /nh rows, without Windows' own tasks."""
    names = {CAMPAIGN_NUMBER.sub("<n>", GUID.sub("<guid>", row[0]))
             for row in csv.reader(io.StringIO(csv_text)) if row}
    return sorted(name for name in names if not name.lower().startswith(WINDOWS_TASK_PREFIX))


def parse_run_keys(reg_text):
    """`reg query` value lines, which are the indented ones."""
    return sorted(VERSION.sub("<v>", line.strip()) for line in reg_text.splitlines() if line.startswith("    "))


def firewall_rule_output():
    return run("powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
               f". '{EGRESS_SCRIPT}'; Test-EgressRule")


def parse_firewall(output):
    """Anything but a plain True counts as off, so a lookup that prints nothing still alerts."""
    return [] if output.strip() == "True" else [FIREWALL_OFF]


def ssh_keys():
    """Keys in either file. Only Administrators can read the second, so a locked file counts as an item."""
    keys = set()
    for path in SSH_KEY_FILES:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            continue
        except PermissionError:
            keys.add(f"{path} (unreadable)")
            continue
        keys.update(line.strip() for line in text.splitlines() if line.strip())
    return sorted(keys)


def startup_items():
    roots = [Path(os.environ["APPDATA"]) / STARTUP_SUFFIX, Path(os.environ["PROGRAMDATA"]) / STARTUP_SUFFIX]
    return sorted({item.name for root in roots if root.exists() for item in root.iterdir()})


def snapshot():
    return {
        "ssh_keys": ssh_keys(),
        "startup": startup_items(),
        "tasks": parse_task_names(run("schtasks", "/query", "/fo", "csv", "/nh")),
        "run_keys": parse_run_keys(run("reg", "query", RUN_KEY)),
        "sshd": ["installed"] if SSH_SERVER.exists() else [],
        "firewall": parse_firewall(firewall_rule_output()),
    }


def save(state, path):
    """Atomic, because a half-written baseline would stop every later run."""
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(temp, path)


def append(path, lines):
    with path.open("a", encoding="utf-8") as log:
        log.writelines(f"{line}\n" for line in lines)


def check(now, baseline_path, alerts_path, unseen_path):
    """Queue every item the old baseline lacks, then move the baseline to `now`. Returns the items."""
    if not baseline_path.exists():
        save(now, baseline_path)
        return []
    old = json.loads(baseline_path.read_text(encoding="utf-8"))
    found = [f"{kind}: {item}" for kind, items in now.items() if kind in old
             for item in items if item not in old[kind]]
    if found:
        stamp = datetime.datetime.now().isoformat(timespec="seconds")
        append(alerts_path, [f"{stamp} {line}" for line in found])
        append(unseen_path, found)
    save(now, baseline_path)
    return found


def main():
    GUARD_DIR.mkdir(exist_ok=True)
    found = check(snapshot(), BASELINE, ALERTS, UNSEEN)
    stamp = datetime.datetime.now().isoformat(timespec="seconds")
    append(HEARTBEAT, [f"{stamp} {len(found)} new"])


if __name__ == "__main__":
    sys.exit(main())
