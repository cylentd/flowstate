"""Who is a worker agent? One answer for every hook that treats workers differently.

Two kinds of worker:
- A T3 delegated task: its first user message starts "Act as the " and mentions "sub-agent"
  (Owner, 2026-11-29: the brief-prefix check stays the detector).
- A native subagent: the hook payload carries `agent_id` (Claude Code adds it for Agent-tool children).

is_worker is the T3 kind only, because tool_budget skips native subagents (their type caps maxTurns).
is_any_worker is both kinds, for rules that apply to every worker (shell_rules).
may_not_delegate is both kinds, and also reads a brief below the line in which T3 names its sender
(the dispatch gates).
"""
import json
import os
import re

# 20: the first user message is within the first lines of a transcript; never read further.
TRANSCRIPT_LINES = 20
MODEL_SCAN_LINES = 100  # first non-sidechain assistant message appears near the top of the transcript
SYNTHETIC_MODEL = "<synthetic>"
BRIEF_PREFIX = "Act as the "
BRIEF_MARK = "sub-agent"
# How T3 opens every delegated task, below the line in which it may name the sender.
SENT_BRIEF = re.compile(r"\[T3 Code: [^\r\n]*\]\s+Act as the \S+ sub-agent for this task\.")


def is_native_subagent(payload: dict) -> bool:
    return bool(payload.get("agent_id"))


def is_worker(payload: dict, first_text: str | None) -> bool:
    """T3 delegated task only. Native subagents are False: tool_budget leaves them to maxTurns."""
    if is_native_subagent(payload):
        return False
    t = first_text or ""
    return t.startswith(BRIEF_PREFIX) and BRIEF_MARK in t


def is_any_worker(payload: dict, read_first_text) -> bool:
    """Native subagent or T3 worker. read_first_text runs only when agent_id is absent."""
    if is_native_subagent(payload):
        return True
    return is_worker(payload, read_first_text())


def may_not_delegate(payload: dict, read_first_text) -> bool:
    """Any worker, including one from another machine: it has an ordinary thread id, and T3 names the sender above
    its brief. There the whole opening must match, because a launched Lead's brief may mention sub-agents."""
    if is_native_subagent(payload):
        return True
    text = read_first_text() or ""
    return is_worker(payload, text) or bool(SENT_BRIEF.match(text))


def first_user_text(path: str | None) -> str | None:
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            for _ in range(TRANSCRIPT_LINES):
                line = f.readline()
                if not line:
                    return None
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("type") != "user":
                    continue
                content = (rec.get("message") or {}).get("content")
                if isinstance(content, str):
                    return content
                if isinstance(content, list):
                    return "\n".join(b.get("text", "") for b in content if isinstance(b, dict))
                return None
    except OSError:
        return None
    return None


def caller_models(payload: dict) -> set[str]:
    """Models of whoever made this call. A subagent's hook input names its parent's transcript; its own
    turns are sidechain rows in <session>/subagents/agent-<agent_id>.jsonl (#2127)."""
    path = payload.get("transcript_path")
    if not is_native_subagent(payload):
        return assistant_models(path)
    if not path:
        return set()
    own = os.path.join(os.path.splitext(path)[0], "subagents", f"agent-{payload['agent_id']}.jsonl")
    return assistant_models(own, sidechains=True)


def assistant_models(path: str | None, sidechains: bool = False) -> set[str]:
    """Every model id on assistant rows, the whole transcript (`/model` can switch). Sidechain rows
    count only with sidechains, for a subagent's own transcript.
    "<synthetic>" marks a message the CLI wrote itself, not a model. Fails closed: empty when the file
    is unreadable or any row leaves open which model ran (#2124)."""
    models: set[str] = set()
    if not path:
        return set()
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    models.update(_row_models(json.loads(line), sidechains))
    except (OSError, ValueError):  # ValueError covers bad JSON, bad UTF-8 and an ambiguous row
        return set()
    return models - {SYNTHETIC_MODEL}


def _row_models(rec, sidechains: bool) -> set[str]:
    """The model this row puts on record, empty for a row that is not an assistant turn that counts."""
    if not isinstance(rec, dict) or not isinstance(rec.get("type"), str):
        raise ValueError("row with no type")
    if rec["type"] != "assistant":
        return set()
    sidechain = rec.get("isSidechain", False)
    if not isinstance(sidechain, bool):
        raise ValueError("isSidechain is not true or false")
    if sidechain and not sidechains:
        return set()
    message = rec.get("message")
    model = message.get("model") if isinstance(message, dict) else None
    if not isinstance(model, str) or not model:
        raise ValueError("assistant row with no model")
    return {model}


def first_assistant_model(path: str | None) -> str | None:
    """Model id from the first non-sidechain assistant message in a Claude transcript, or None."""
    if not path:
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for _ in range(MODEL_SCAN_LINES):
                line = f.readline()
                if not line:
                    return None
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("type") != "assistant" or rec.get("isSidechain"):
                    continue
                model = (rec.get("message") or {}).get("model")
                if isinstance(model, str) and model.strip():
                    return model.strip()
    except OSError:
        return None
    return None
