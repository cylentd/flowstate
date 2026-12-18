"""Summarize where a Claude session's context grew, from its transcript JSONL.

Usage: python scripts/context_growth.py <worktree-name-fragment | path.jsonl>

Prints at most SUMMARY_LINES lines, so a transcript never enters the caller's
context. A fragment such as "lead-flowstate-89" finds the newest transcript under
~/.claude/projects whose folder name contains it.
"""
import json
import sys
from pathlib import Path

SUMMARY_LINES = 20  # the Lead brief: never read a transcript, only a short summary
TOP_SOURCES = 3  # growth sources named in the summary
TOP_JUMPS = 12  # biggest single-turn jumps listed; 1 header + 3 sources + 1 label + 12 = 17
BYTES_PER_TOKEN = 4  # rough ratio for English and code
PROJECTS_DIR = Path.home() / ".claude" / "projects"


def _size(content):
    if isinstance(content, str):
        return len(content.encode("utf-8"))
    return len(json.dumps(content).encode("utf-8"))


def _rows(path):
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                yield json.loads(line)
            except ValueError:
                continue


def _blocks(row):
    content = (row.get("message") or {}).get("content")
    return content if isinstance(content, list) else []


def _tokens(usage):
    keys = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    return sum(usage.get(k) or 0 for k in keys)


def _added(row, names):
    """(source, bytes) pairs a user row adds to the context."""
    out = []
    content = (row.get("message") or {}).get("content")
    if isinstance(content, str):
        return [("user-text", _size(content))]
    for b in _blocks(row):
        if b.get("type") == "tool_result":
            out.append((names.get(b.get("tool_use_id"), "unknown-tool"), _size(b.get("content"))))
        elif b.get("type") == "text":
            out.append(("user-text", _size(b.get("text"))))
    return out


def turns(path):
    """One dict per assistant request: tokens, bytes added since the last one, top source."""
    result, names, pending, current = [], {}, {}, None
    for row in _rows(path):
        kind = row.get("type")
        if kind == "assistant":
            req = row.get("requestId")
            usage = (row.get("message") or {}).get("usage") or {}
            if current is None or current["req"] != req:
                top = max(pending.items(), key=lambda kv: kv[1], default=("", 0))
                current = {"req": req, "tokens": 0, "added": sum(pending.values()), "top": top}
                result.append(current)
                pending = {}
            current["tokens"] = _tokens(usage) or current["tokens"]
            for b in _blocks(row):
                if b.get("type") == "tool_use":
                    names[b.get("id")] = b.get("name")
        elif kind == "user":
            for name, size in _added(row, names):
                pending[name] = pending.get(name, 0) + size
    return result


def totals_by_source(path):
    """[(source, bytes)] across the session, largest first."""
    names, totals = {}, {}
    for row in _rows(path):
        if row.get("type") == "assistant":
            for b in _blocks(row):
                if b.get("type") == "tool_use":
                    names[b.get("id")] = b.get("name")
        elif row.get("type") == "user":
            for name, size in _added(row, names):
                totals[name] = totals.get(name, 0) + size
    return sorted(totals.items(), key=lambda kv: kv[1], reverse=True)


def summary(path):
    ts = turns(path)
    if not ts:
        return "no assistant turns"
    lines = [f"{len(ts)} turns; context {ts[0]['tokens']} -> {ts[-1]['tokens']} tokens"]
    for name, size in totals_by_source(path)[:TOP_SOURCES]:
        lines.append(f"source {name}: {size} B (~{size // BYTES_PER_TOKEN} tok)")
    lines.append("biggest jumps (turn: tokens, +delta, top source):")
    jumps = sorted(range(1, len(ts)), key=lambda i: ts[i]["tokens"] - ts[i - 1]["tokens"], reverse=True)
    for i in jumps[:TOP_JUMPS]:
        delta = ts[i]["tokens"] - ts[i - 1]["tokens"]
        name, size = ts[i]["top"]
        lines.append(f"  t{i}: {ts[i]['tokens']}, +{delta}, {name} {size} B")
    return "\n".join(lines[:SUMMARY_LINES])


def find_transcript(fragment, root=PROJECTS_DIR):
    found = [f for d in Path(root).glob(f"*{fragment}*") if d.is_dir() for f in d.glob("*.jsonl")]
    if not found:
        raise FileNotFoundError(f"no transcript under {root} matching {fragment!r}")
    return max(found, key=lambda f: f.stat().st_mtime)


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    arg = argv[1]
    path = Path(arg) if arg.endswith(".jsonl") else find_transcript(arg)
    print(summary(path))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
