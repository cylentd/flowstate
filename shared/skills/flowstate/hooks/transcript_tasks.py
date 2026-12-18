"""Open background tasks of one thread, read from its Claude Code transcript (#1494).

Format read (verified 2026-12-10 against a real Lead transcript, one JSON object per line):
- Launch: an assistant record whose message.content holds a tool_use block. A tracked launch is the
  mcp__t3-code__delegate_task tool, or any tool whose input has run_in_background true (Bash,
  PowerShell, Agent). A t3_background_wait tool_use is tracked until its own tool_result arrives.
- Launch result: a user record with a tool_result block (tool_use_id = the launch id). A delegate
  result is JSON text holding "taskId". A background command result reads "Command running in
  background with ID: <id>". An is_error result means nothing started.
- Completion of a background command or agent: a user record whose string content is a
  <task-notification> naming <tool-use-id> (the launch id), or a TaskStop of its task_id.
- Completion of a delegate: a record whose text reads "Delegated task <taskId> (...) [completed]:"
  (also failed, cancelled, interrupted), or a task_cancel call naming the taskId.
Anything unreadable or unrecognized returns None: the caller must then fail open.
"""
import json
import re

DELEGATE_TOOL = "delegate_task"
WAIT_TOOL = "t3_background_wait"
STOP_TOOLS = ("TaskStop", "task_cancel")
DELEGATE_DONE = re.compile(
    r"Delegated task (\S+) .*?\[(?:completed|failed|cancelled|canceled|interrupted|stopped)\]", re.DOTALL)
NOTIFIED = re.compile(r"<tool-use-id>([^<\s]+)</tool-use-id>")
BG_ID = re.compile(r"background with ID:\s*(\S+?)\.?\s")
QUEUE_TYPE = "queue-operation"
RECORD_TYPES = ("assistant", "user", QUEUE_TYPE)
# Records that prove the file is a Claude Code transcript (queue records alone do not).
TRANSCRIPT_TYPES = ("assistant", "user")


def blocks_of(record: dict) -> list:
    if record.get("type") == QUEUE_TYPE:  # a queued notification: the text sits at the top level
        return [{"type": "text", "text": record.get("content")}] if record.get("operation") == "enqueue" else []
    content = (record.get("message") or {}).get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content or [] if isinstance(b, dict)]


def text_of(block: dict) -> str:
    inner = block.get("content") if block.get("type") == "tool_result" else block.get("text")
    if isinstance(inner, list):
        inner = " ".join(str(p.get("text", "")) for p in inner if isinstance(p, dict))
    return inner if isinstance(inner, str) else ""


def is_launch(block: dict) -> bool:
    if block.get("type") != "tool_use":
        return False
    name, given = str(block.get("name", "")), block.get("input") or {}
    return name.endswith(DELEGATE_TOOL) or name.endswith(WAIT_TOOL) or bool(given.get("run_in_background"))


def open_tasks(path: str) -> set[str] | None:
    """Launch ids (tool_use ids) still waiting for a completion; None when the transcript cannot be read."""
    launches: dict[str, str] = {}   # tool_use id -> launch kind
    handles: dict[str, str] = {}    # task id (delegate taskId or background id) -> tool_use id
    done: set[str] = set()
    seen = 0
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(record, dict) or record.get("type") not in RECORD_TYPES:
                    continue
                seen += record.get("type") in TRANSCRIPT_TYPES
                for block in blocks_of(record):
                    read_block(block, launches, handles, done)
                    for hit in DELEGATE_DONE.finditer(text_of(block)):
                        done.add(handles.get(hit.group(1), hit.group(1)))
                    for hit in NOTIFIED.finditer(text_of(block)):
                        done.add(hit.group(1))
    except OSError:
        return None
    if not seen:
        return None
    return {i for i in launches if i not in done}


def read_block(block: dict, launches: dict, handles: dict, done: set) -> None:
    kind = block.get("type")
    if kind == "tool_use" and is_launch(block):
        launches[block.get("id")] = str(block.get("name"))
    elif kind == "tool_use" and str(block.get("name", "")).endswith(STOP_TOOLS):
        given = block.get("input") or {}
        stopped = str(given.get("task_id") or given.get("taskId") or "")
        done.add(handles.get(stopped, stopped))
    elif kind == "tool_result":
        launch = block.get("tool_use_id")
        if launch not in launches:
            return
        body = text_of(block)
        if block.get("is_error"):
            done.add(launch)  # the launch failed: nothing will ever notify
        elif str(launches[launch]).endswith(WAIT_TOOL):
            done.add(launch)  # the wait returned
        elif BG_ID.search(body + " "):
            handles[BG_ID.search(body + " ").group(1)] = launch
        else:
            try:
                handles[str(json.loads(body)["taskId"])] = launch
            except (ValueError, KeyError, TypeError):
                pass
