"""Record a Claude Stop observation without blocking the reply."""
import json
import os
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "flowstate.hooks"


def main():
    from ..scripts.flowstate_core.resume import open_store
    from ..scripts.flowstate_core.store import store_dir
    from .conductor_id import T3_WORKER_PREFIX

    payload = json.load(sys.stdin)
    if payload.get("hook_event_name") != "Stop" or payload.get("stop_hook_active"):
        return
    scope = os.environ.get("CLAUDE_CONDUCTOR", "").strip()
    thread = os.environ.get("T3CODE_THREAD_ID", "").strip()
    if not scope and (not thread or thread.startswith(T3_WORKER_PREFIX)):
        return
    directory = store_dir(cwd=payload.get("cwd"))
    if (directory / "ledger.json").is_file():
        open_store(directory).observe_stop(scope, None if scope else f"t3:{thread}")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # A missing or unreadable ledger must never trap a session.
