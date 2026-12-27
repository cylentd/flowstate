"""Who is a conductor: shared by fresh-start-guard.py and conductor-read-cap.py.

A session is a conductor when env CLAUDE_CONDUCTOR names a repo, or when it is a T3 Code
thread the conductor ledger lists (its session holding t3:<thread id>); T3 cannot set env
vars per thread, so the conductor skill registers the thread in the ledger instead.
"""
import json
import os

from ..scripts.flowstate_core import ledger_compact
from ..scripts.flowstate_core.aliases import canon
from ..scripts.flowstate_core.conductor_registry import is_coordinator, is_stale
from ..scripts.flowstate_core.store import Fail, store_dir

# T3 Code gives a delegate_task worker a thread id with this prefix; a top-level thread
# gets a plain UUID (probe 2026-10-29). A worker is never a conductor.
T3_WORKER_PREFIX = "thread:delegated-task:"


def can_be_conductor_env():
    """Fast env check before touching disk: workers and plain sessions have neither env key."""
    if os.environ.get("CLAUDE_CONDUCTOR", "").strip():
        return True
    thread = os.environ.get("T3CODE_THREAD_ID", "").strip()
    return bool(thread) and not thread.startswith(T3_WORKER_PREFIX)


def load_ledger():
    return json.loads((store_dir() / "ledger.json").read_text(encoding="utf-8"))


def load_index():
    return ledger_compact.load_index(store_dir() / "ledger.json")


def read_ledger():
    try:
        return load_ledger()
    except (Fail, OSError, ValueError):
        return {}


def read_index():
    try:
        return load_index()
    except (Fail, OSError, ValueError):
        return {}


def retired_notice(data):
    thread = os.environ.get('T3CODE_THREAD_ID', '').strip()
    if not thread or thread.startswith(T3_WORKER_PREFIX):
        return None
    token = f't3:{thread}'
    old = data.get('settled', {}).get(token) or {}
    live_coordinator = is_coordinator(data, token) and not is_stale(data['coordinators'][token].get('seen'))
    if not old.get('scope') or live_coordinator or t3_conductor(data):
        return None
    scope = canon(data, old['scope'])
    owner = (data.get('conductors', {}).get(scope) or {}).get('session') or 'not registered'
    return (f'Retired Lead for {scope}; current owner: {owner}. Forward worker completions and late briefs or questions: '
            'resolve the task scope and verify its current owner with who --json --all before sending. '
            'Ignore queued wakes and do no other work. Leave settlement to the verified successor.')


def conductor_repo(data):
    """The repo this session conducts, or None."""
    repo = os.environ.get("CLAUDE_CONDUCTOR", "").strip()
    if repo:
        return canon(data, repo)  # an old key (CLAUDE_CONDUCTOR set before a rekey) names the same scope
    found = t3_conductor(data)
    return found[0] if found else None


def is_t3_ea(data):
    """Recognize the EA separately from a Lead's repo key, including while its heartbeat is stale."""
    thread = os.environ.get("T3CODE_THREAD_ID", "").strip()
    return (bool(thread) and not thread.startswith(T3_WORKER_PREFIX)
            and f"t3:{thread}" in (data.get("executives") or {}))


def t3_conductor(data):
    """The ledger's (repo, session) for this top-level T3 thread, or None."""
    thread = os.environ.get("T3CODE_THREAD_ID", "").strip()
    if not thread or thread.startswith(T3_WORKER_PREFIX):
        return None
    token = f"t3:{thread}"
    for name, c in (data.get("conductors") or {}).items():
        session = str((c or {}).get("session", ""))
        if token in session.split():
            return name, session
    return None
