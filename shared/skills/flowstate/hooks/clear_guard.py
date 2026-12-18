"""Claude Code Stop hook: block a reply that says /clear plus a reply phrase unless the
phrase is saved in an open conductor-ledger item.

Input fields (Stop hook): stop_hook_active, last_assistant_message, transcript_path; the
last reply is read from the transcript when last_assistant_message is absent.
Never traps a session: stop_hook_active, a crash or an unreadable ledger exit 0 silently.
"""
import json
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "flowstate.hooks"

from .clear_check import check  # noqa: E402
from .conductor_id import load_ledger  # noqa: E402

# Mirrors CLOSED in scripts/conductor-ledger.py (that file has a hyphen, so it cannot be imported).
CLOSED = ("landed", "dropped")


def open_item_texts() -> list[str]:
    data = load_ledger()
    return [f"{i.get('title', '')} {i.get('note', '')}" for i in data.get("items", [])
            if i.get("state") not in CLOSED]


def last_reply_from_transcript(path: str) -> str:
    last = ""
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("type") != "assistant" or r.get("isSidechain"):
                continue
            parts = (r.get("message") or {}).get("content") or []
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and p.get("type") == "text")
            if text:
                last = text
    return last


def main() -> None:
    payload = json.load(sys.stdin)
    if payload.get("stop_hook_active"):
        return
    reply = payload.get("last_assistant_message")
    if reply is None:
        reply = last_reply_from_transcript(payload.get("transcript_path") or "")
    if "/clear" not in reply:
        return
    reason = check(reply, open_item_texts())
    if reason:
        print(json.dumps({"decision": "block", "reason": reason}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
