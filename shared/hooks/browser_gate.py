"""Gate on commands that open a new agent-browser session (loadgate SPEC section 6, agent browsers).

A command that opens a session not already running reads `lg.py status --json --fits browser --ram 1.5`.
Exit 75 means the machine is out of RAM for another Chrome tree. The gate holds no claim: the live
unmanaged.browsers scan already counts agent-browser Chrome trees. For the first WARN_DAYS after install
the gate only logs the would-be refusal to <LOADGATE_HOME>/browser_gate.log, then it denies.

Fails open: any error reading loadgate, a missing lg.py, or an unparsable command allows the call.
LOADGATE=off/0/false/no (aliases TESTSCHED, TW_SLOTS) allows everything, via loadgate.state.enabled.
Claude adapter: claude/hooks/browser-gate.py. Tests: test_browser_gate.py.
"""
import importlib.util
import json
import os
import shlex
import subprocess
import sys
from datetime import datetime, timedelta

WARN_DAYS = 7
BROWSER_GB = 1.5
BUSY = 75
OPENERS = {"open", "goto", "navigate"}
VALUE_FLAGS = {"--session", "--session-name", "--profile", "--proxy", "--executable-path", "--user-agent",
               "--args", "--headers", "--state", "--provider", "--device", "--extension", "--download-path"}
OFF_VARS = ("LOADGATE", "TESTSCHED", "TW_SLOTS")
INSTALLED = "browser_gate_installed"
LOG = "browser_gate.log"


def home_dir(env=None):
    env = os.environ if env is None else env
    return env.get("LOADGATE_HOME") or os.path.join(os.path.expanduser("~"), ".loadgate")


def lg_code(env=None):
    env = os.environ if env is None else env
    return env.get("LOADGATE_CODE") or os.path.join(os.path.expanduser("~"), ".agents", "testsched")


def lg_path(env=None):
    env = os.environ if env is None else env
    return env.get("BROWSER_GATE_LG") or os.path.join(lg_code(env), "lg.py")


def _segments(cmd):
    lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    segs, cur = [], []
    for tok in lex:
        if tok and set(tok) <= set("&|;()"):
            segs.append(cur)
            cur = []
        else:
            cur.append(tok)
    segs.append(cur)
    return [s for s in segs if s]


def _flags(args):
    """Walk args after `agent-browser`; return (session or None, subcommand or None)."""
    session, i = None, 0
    while i < len(args):
        a = args[i]
        if not a.startswith("-"):
            return session, a
        name, eq, val = a.partition("=")
        if name in VALUE_FLAGS and not eq:
            val = args[i + 1] if i + 1 < len(args) else None
            i += 1
        if name == "--session":
            session = val
        i += 1
    return session, None


def opened_sessions(cmd, env=None):
    """Session names the command would open (open/goto/navigate), in order. Never raises."""
    env = os.environ if env is None else env
    try:
        segs = _segments(cmd)
    except ValueError:
        return []
    names = []
    for seg in segs:
        base = os.path.basename(seg[0].replace("\\", "/")).lower()
        if base not in ("agent-browser", "agent-browser.exe", "agent-browser.cmd"):
            continue
        session, sub = _flags(seg[1:])
        if sub in OPENERS:
            names.append(session or env.get("AGENT_BROWSER_SESSION") or "default")
    return names


def _loadgate_enabled(env):
    """loadgate.state.enabled, loaded by path from the loadgate code dir; None when it cannot be loaded."""
    path = os.path.join(lg_code(env), "loadgate", "state.py")
    try:
        spec = importlib.util.spec_from_file_location("_bg_loadgate_state", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.enabled
    except Exception:
        return None


def is_off(env):
    """True when LOADGATE (or an alias) is off/0/false/no. Without loadgate importable, only "off" counts."""
    enabled = _loadgate_enabled(env)
    if enabled is not None:
        return not enabled(env)
    return any(str(env.get(v, "")).strip().lower() == "off" for v in OFF_VARS)


def _warn_over(home, now):
    path = os.path.join(home, INSTALLED)
    try:
        with open(path, encoding="utf-8") as f:
            start = datetime.fromisoformat(f.read().strip())
    except (OSError, ValueError):
        start = now
        try:
            os.makedirs(home, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(now.isoformat())
        except OSError:
            pass
    return now >= start + timedelta(days=WARN_DAYS)


def refusal(status):
    browsers = ((status or {}).get("unmanaged") or {}).get("browsers") or []
    gb = sum(float(b.get("ram_gb") or 0) for b in browsers)
    waiting = ((status or {}).get("fits") or {}).get("waiting_on") or ["ram"]
    return f"waiting on {', '.join(waiting)}: {len(browsers)} browsers hold {gb:.1f} GB"


def _log(home, row):
    try:
        os.makedirs(home, exist_ok=True)
        with open(os.path.join(home, LOG), "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except OSError:
        pass


def decide(cmd, status_fn=None, home=None, now=None, env=None):
    """None to allow, else the deny reason. Holds no claim: it only reads the live fit."""
    env = os.environ if env is None else env
    if is_off(env):
        return None
    names = opened_sessions(cmd, env)
    if not names:
        return None
    read = (status_fn or read_status)()
    if read is None:
        return None
    rc, status = read
    if rc != BUSY or not isinstance(status, dict):
        return None    # room for a browser, or loadgate itself failed: fail open
    running = {b.get("session") for b in (status.get("unmanaged") or {}).get("browsers") or []}
    for name in names:
        if name in running:
            continue
        reason = refusal(status)
        home = home or home_dir(env)
        now = now or datetime.now()
        if not _warn_over(home, now):
            _log(home, {"at": now.isoformat(timespec="seconds"), "session": name, "would_deny": reason})
            continue
        return reason
    return None


def _lg(args, env=None):
    return subprocess.run([sys.executable, lg_path(env), *args], capture_output=True, text=True, timeout=20)


def read_status():
    """(exit code, parsed status) of `lg.py status --fits browser`, or None when unreadable."""
    try:
        out = _lg(["status", "--json", "--fits", "browser", "--ram", str(BROWSER_GB)])
        return out.returncode, json.loads(out.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
