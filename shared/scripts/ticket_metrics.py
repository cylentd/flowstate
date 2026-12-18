"""Efficiency metrics for a time window: Lead floor, context per call, tokens per landed item.

Usage: python ticket_metrics.py [--since ISO] [--until ISO] [--projects DIR] [--ledger FILE]
Window default: the last 24 h. The start is inclusive and the end is exclusive.
Prints at most 15 lines.

- floor: context tokens (input + cache write + cache read) on call 1 of each Lead session
  whose call 1 falls in the window, median and n. Forks have no cold-start call.
- mean ctx/call: context tokens over every Lead main-thread call in the window. A file under
  a `subagents/` folder is never a Lead session.
- tokens per landed item: all Claude session usage in the window (subagent files included,
  each assistant message id counted once across all files, all-zero records skipped) divided by ledger items that went `landed` in the
  same window, raw and price-weighted. The ledger keeps no landed timestamp, so the item's
  `updated` time stands in for it (a landed item's last update is the landing).
"""
import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

DEFAULT_WINDOW_HOURS = 24
SECONDS_PER_HOUR = 3600
TOKENS_PER_MTOK = 1_000_000
MAX_LINES = 15
# Prompt marker of a Lead main session. usage_since.py GROUPS labels a /flowstate session a
# Coordinator, so it is not a Lead here.
LEAD_MARKERS = ("<command-name>/lead",)
# A Flowstate ticket wake is a Lead session started by a wake prompt, not by the /lead command.
WAKE_PREFIX = "ticket-wake "
SUBAGENT_DIR = "subagents"  # Claude Code keeps a session's subagent transcripts under this folder
KILO = 1000
LEAD_PROMPT_CHARS = 200  # the command tag sits at the start of the first prompt
FLOWSTATE_CLI = Path.home() / ".claude" / "skills" / "flowstate" / "scripts" / "flowstate.py"
# USD per million tokens, prompts up to 100K (claude-models-2026-10.md, verified 2026-10-07;
# docs/reference in ~/.claude). Cache read 0.1x input, 5-minute cache write 1.25x input,
# 1-hour cache write 2x input (Anthropic prompt-caching price list; the 0.1x and 1.25x ratios
# match usage_by_session.py). Output prices are the table's output column.
_RATE_READ = 0.1
_RATE_WRITE = 1.25
_RATE_WRITE_1H = 2.0


def _family(inp, out):
    return {"input": inp, "output": out, "cache_read": inp * _RATE_READ,
            "cache_write": inp * _RATE_WRITE, "cache_write_1h": inp * _RATE_WRITE_1H}


PRICE_PER_MTOK = {"fable": _family(10.0, 50.0), "opus": _family(4.0, 20.0),
                  "sonnet": _family(2.0, 10.0), "haiku": _family(0.10, 0.50)}
# A model id matching no family is priced as Opus. Fable is dearer, so an unknown id that is
# really Fable is under-priced.
FALLBACK_FAMILY = "opus"


def parse_ts(s):
    """ISO date or datetime (Z allowed) to an aware UTC datetime; None when unparsable."""
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_window(since, until):
    """(start, end) UTC datetimes; default is the last 24 h ending now."""
    end = parse_ts(until) if until else datetime.now(timezone.utc)
    start = parse_ts(since) if since else end - timedelta(hours=DEFAULT_WINDOW_HOURS)
    return start, end


def family_of(model):
    m = (model or "").lower()
    return next((f for f in PRICE_PER_MTOK if f in m), FALLBACK_FAMILY)


def _first_user_text(rec):
    c = (rec.get("message") or {}).get("content")
    if isinstance(c, list):
        c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
    return c if isinstance(c, str) else ""


def _is_empty(usage):
    return not any(usage.get(k) or 0 for k in
                   ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
                    "output_tokens"))


def read_calls(path, seen):
    """Return the first prompt, fork status, first main call and unique usage calls.

    `seen` holds message ids already counted; it is shared across files because a resumed or
    forked session copies its parent's history. Records with all-zero usage are not calls.
    Capture the first main call before deduplication so a fork read before its parent cannot
    steal the parent's floor sample.
    """
    first, calls = "", []
    is_fork, first_main = False, None
    for line in path.open(encoding="utf-8", errors="replace"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        provenance = r.get("forkedFrom")
        if isinstance(provenance, dict) and provenance.get("sessionId"):
            is_fork = True
        if not first and r.get("type") == "user" and not r.get("isMeta"):
            first = _first_user_text(r).strip()
        m = r.get("message") or {}
        usage = m.get("usage")
        mid = m.get("id")
        if r.get("type") != "assistant" or not usage or _is_empty(usage):
            continue
        ts = parse_ts(r.get("timestamp", ""))
        is_main = not r.get("isSidechain")
        if is_main and first_main is None:
            first_main = (ts, mid, ctx_of(usage))
        if mid in seen:
            continue
        if mid is not None:
            seen.add(mid)
        calls.append((ts, is_main, usage, m.get("model", "")))
    return first, is_fork, first_main, calls


def ctx_of(usage):
    return sum(usage.get(k) or 0 for k in
               ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))


def cost_usd(usage, model):
    p = PRICE_PER_MTOK[family_of(model)]
    written = usage.get("cache_creation_input_tokens") or 0
    one_hour = min(written, (usage.get("cache_creation") or {}).get(
        "ephemeral_1h_input_tokens") or 0)
    return (p["input"] * (usage.get("input_tokens") or 0)
            + p["cache_write"] * (written - one_hour)
            + p["cache_write_1h"] * one_hour
            + p["cache_read"] * (usage.get("cache_read_input_tokens") or 0)
            + p["output"] * (usage.get("output_tokens") or 0)) / TOKENS_PER_MTOK


def landed_in_window(items, start, end):
    out = []
    for it in items:
        ts = parse_ts(it.get("updated", ""))
        if it.get("state") == "landed" and ts and start <= ts < end:
            out.append(it)
    return out


def compute(projects, items, start, end):
    """Metrics dict for the window; `projects` is the transcript root directory."""
    floors, wake_floors, lead_ctx = [], [], []
    raw = usd = calls_all = 0
    seen, floor_ids = set(), set()
    projects = Path(projects)
    for path in sorted(projects.rglob("*.jsonl")):
        first, is_fork, first_main, calls = read_calls(path, seen)
        session_dirs = path.relative_to(projects).parts[1:-1]
        top_level = SUBAGENT_DIR not in session_dirs
        is_lead = top_level and any(mk in first[:LEAD_PROMPT_CHARS] for mk in LEAD_MARKERS)
        is_wake = top_level and first.startswith(WAKE_PREFIX)
        if (is_lead or is_wake) and not is_fork and first_main is not None:
            ts, mid, context = first_main
            if mid not in floor_ids and ts and start <= ts < end:
                (floors if is_lead else wake_floors).append(context)
                if mid is not None:
                    floor_ids.add(mid)
        for ts, is_main, usage, model in calls:
            if ts is None or not start <= ts < end:
                continue
            calls_all += 1
            raw += ctx_of(usage) + (usage.get("output_tokens") or 0)
            usd += cost_usd(usage, model)
            if is_lead and is_main:
                lead_ctx.append(ctx_of(usage))
    landed = len(landed_in_window(items, start, end))
    return {"floor_median": median(floors) if floors else None, "floor_n": len(floors),
            "wake_floor_median": median(wake_floors) if wake_floors else None,
            "wake_floor_n": len(wake_floors), "calls": len(lead_ctx), "mean_ctx": sum(lead_ctx) / len(lead_ctx) if lead_ctx else None,
            "all_calls": calls_all, "raw_tokens": raw, "usd": usd, "landed": landed,
            "raw_per_item": raw / landed if landed else None,
            "usd_per_item": usd / landed if landed else None}


def load_ledger_items(path=None):
    """Ledger items from a JSON file, or from `flowstate.py list --json` when no file."""
    if path:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data["items"] if isinstance(data, dict) else data
    out = subprocess.run([sys.executable, str(FLOWSTATE_CLI), "list", "--json"],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def _k(v):
    return "n/a" if v is None else f"{v / KILO:.1f}k"


def _m(v):
    return "n/a" if v is None else f"{v / TOKENS_PER_MTOK:.2f}M"


def render(m, start, end):
    usd_item = "n/a" if m["usd_per_item"] is None else f"${m['usd_per_item']:.2f}"
    return [
        f"window {start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M} UTC",
        f"floor (ctx call 1, Lead): median {_k(m['floor_median'])}, n={m['floor_n']}",
        f"floor (ticket wake): median {_k(m['wake_floor_median'])}, n={m['wake_floor_n']}",
        f"mean ctx per Lead call: {_k(m['mean_ctx'])} ({m['calls']} calls)",
        f"all sessions: {m['all_calls']} calls, {_m(m['raw_tokens'])} raw tokens, "
        f"${m['usd']:.2f} price-weighted",
        f"landed items in window: {m['landed']}",
        f"tokens per landed item: raw {_m(m['raw_per_item'])}, price-weighted {usd_item}",
    ]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--since")
    ap.add_argument("--until")
    ap.add_argument("--projects", default=str(Path.home() / ".claude" / "projects"))
    ap.add_argument("--ledger", help="ledger JSON file; default is flowstate.py list --json")
    a = ap.parse_args(argv)
    start, end = parse_window(a.since, a.until)
    m = compute(a.projects, load_ledger_items(a.ledger), start, end)
    print("\n".join(render(m, start, end)[:MAX_LINES]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
