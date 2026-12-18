"""Claude Code SessionStart hook: after /clear in a T3 Code thread, print one pointer line.

T3 keeps the whole thread after a clear (verified 2026-11-19: t3_thread_read returned every
pre-clear message), so the new context only needs to know where to look. The agent reads
the thread only when Owner says to continue. Prints nothing on startup, resume or compact,
outside T3, or in a delegate_task worker. Never fails a session start: always exits 0.
"""
import json
import os
import sys

# T3 Code gives a delegate_task worker a thread id with this prefix (same as conductor-context.py).
T3_WORKER_PREFIX = "thread:delegated-task:"
READ_LIMIT = 10  # messages to fetch
READ_CHARS = 400  # characters per message


def pointer(thread: str) -> str:
    return (
        f"Context was cleared. Earlier messages in this T3 thread are still stored: "
        f't3_thread_read({{threadId:"{thread}", limit:{READ_LIMIT}, maxCharsPerItem:{READ_CHARS}}}). '
        "Read them only if Owner says to continue or asks what you were doing; "
        "on a new task, ignore this line."
    )


def main() -> None:
    try:
        source = json.loads(sys.stdin.read() or "{}").get("source")
    except ValueError:
        return
    thread = (os.environ.get("T3CODE_THREAD_ID") or "").strip()
    if source != "clear" or not thread or thread.startswith(T3_WORKER_PREFIX):
        return
    print(pointer(thread))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
