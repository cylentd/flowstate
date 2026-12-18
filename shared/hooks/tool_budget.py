"""Tool-call budget for worker agents (pure rules plus a small counter store).

A worker is a T3 delegated task (its first user message starts "Act as the " and mentions
"sub-agent"). Native subagents (hook input has agent_id) are skipped: maxTurns caps them. Every PreToolUse call of a worker is
counted. At the budget it gets a warning; at twice the budget only commit-and-report tools work.
Any internal error means allow (the adapter swallows exceptions).
"""
import json
import os
import re
import time

# is_worker skips native subagents on purpose: their type carries a maxTurns cap, and the hook cannot
# read their prompt's `Tool budget:` line, so a fixed 40 would stop briefed long units.
# first_user_text is re-exported: the adapter and tests import it from here.
from worker_role import first_user_text, is_worker  # noqa: F401

# 40: the unit size in shared/instructions.md ("size each unit to finish in about 40 tool calls").
DEFAULT_BUDGET = 40
# 200: ceiling for a `Tool budget: N` line, so a brief cannot disable the rule.
BUDGET_CAP = 200
# 2: room to finish the step, commit and report after the warning.
HARD_STOP_FACTOR = 2
# 3 days: counter files outlive any real worker; older ones are litter.
STATE_MAX_AGE_S = 3 * 24 * 3600
WARN = ("Tool budget reached ({n} calls). Finish the step you are on, commit, and report. "
        "You have {n} more calls before tools are refused.")
STOP = ("Tool budget spent ({total} calls). Commit what works and report what is left; "
        "the conductor will start a fresh unit.")

ALWAYS_ALLOWED = {"Read"}
SHELLS = {"Bash", "PowerShell"}
GIT_OK = re.compile(r"^\s*git(\s+-C\s+\S+)?\s+(add|commit|status|diff|log|stash)(\s|$)")
QUOTED = re.compile(r"\"[^\"]*\"|'[^']*'")
CHAINING = re.compile(r"&&|\|\||[;|&`>\n]|\$\(")
SUBSTITUTION = re.compile(r"\$\(|`")
BUDGET_LINE = re.compile(r"^\s*Tool budget:\s*(\d+)\s*$", re.MULTILINE)


def parse_budget(first_text: str | None) -> int:
    m = BUDGET_LINE.search(first_text or "")
    if not m or int(m.group(1)) < 1:
        return DEFAULT_BUDGET
    return min(int(m.group(1)), BUDGET_CAP)


def _shell_allowed(cmd: str) -> bool:
    # Substitution runs inside double quotes too, so check for it before quoted text is stripped.
    return bool(GIT_OK.match(cmd)) and not SUBSTITUTION.search(cmd) and not CHAINING.search(QUOTED.sub("", cmd))


def decide(n: int, budget: int, tool: str, tool_input: dict) -> tuple[str, str]:
    """Return (kind, text) where kind is allow, warn or deny, for call number n."""
    if n == budget:
        return "warn", WARN.format(n=budget)
    if n < budget * HARD_STOP_FACTOR:
        return "allow", ""
    if tool in ALWAYS_ALLOWED:
        return "allow", ""
    if tool in SHELLS and _shell_allowed(str((tool_input or {}).get("command", ""))):
        return "allow", ""
    return "deny", STOP.format(total=budget * HARD_STOP_FACTOR)


def _prune(state_dir: str) -> None:
    cutoff = time.time() - STATE_MAX_AGE_S
    for name in os.listdir(state_dir):
        p = os.path.join(state_dir, name)
        try:
            if os.path.getmtime(p) < cutoff:
                os.remove(p)
        except OSError:
            pass


def _load(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data.get("count"), int) and isinstance(data.get("worker"), bool):
            return data
    except (OSError, ValueError, AttributeError):
        pass
    return None


def bump(state_dir: str, session_id: str, payload: dict, read_first_text) -> tuple[int, int] | None:
    """Count one call. Returns (call number, budget) for a worker, None for anyone else.

    read_first_text is called at most once per key, and only when agent_id is absent.
    """
    if payload.get("agent_id") or not session_id:  # no id: no key to count under, so never count
        return None
    os.makedirs(state_dir, exist_ok=True)
    key = session_id
    path = os.path.join(state_dir, re.sub(r"[^\w.-]", "_", str(key)) + ".json")
    st = _load(path)
    if st is None:
        _prune(state_dir)
        text = read_first_text()
        st = {"worker": is_worker(payload, text), "budget": parse_budget(text), "count": 0}
        if not st["worker"]:
            _save(path, st)
    if not st["worker"]:
        return None
    st["count"] += 1
    _save(path, st)
    return st["count"], st["budget"]


def _save(path: str, st: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(st, f)
