#!/usr/bin/env python3
"""Claude Code statusLine script (2026-09-12).

Reads the statusLine JSON payload from stdin and prints two rows:

  model | dir  branch* ^2 v1 | $1.23 · 1h30m · +120/-30
  ctx ████░░░░░░    5h ███░░░░░░░ 2h10m    7d █░░░░░░░░░ 4d6h

Row 1, info:
  1. model display name (+ agent / session name / vim mode when present)
  2. folder, then the git branch as its own coloured segment: `*` = uncommitted changes,
     ^N / vN = commits ahead / behind the upstream, "(worktree name)" when in a linked worktree
  3. session cost, wall-clock duration, lines added/removed
Row 2, meters: context used, 5-hour and 7-day rate limits, each a 10-cell bar coloured
green/yellow/red, with time until reset. A row wraps further only if the terminal is too narrow.
Every segment is optional: anything missing from the payload is skipped, nothing crashes.

Colors are dim ANSI codes (the statusLine is rendered dim by the terminal already).
"""
import json
import os
import re
import subprocess
import sys
import time

RESET = "\033[0m"
DIM = "\033[2m"
BRANCH = "\033[2;36m"   # dim cyan
WARN = "\033[2;33m"     # dim yellow
BAD = "\033[2;31m"      # dim red
GOOD = "\033[2;32m"     # dim green


def color(pct):
    """Dim ANSI color escalating with percentage used."""
    if pct is None:
        return DIM
    if pct >= 80:
        return BAD
    if pct >= 50:
        return WARN
    return GOOD


def git_state(cwd):
    """One git call: branch, dirty flag, ahead/behind. Returns dict or None."""
    try:
        r = subprocess.run(
            ["git", "--no-optional-locks", "status", "--porcelain=v1", "-b"],
            cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=2,
        )
        if r.returncode != 0:
            return None
        lines = r.stdout.splitlines()
        if not lines or not lines[0].startswith("## "):
            return None
        head = lines[0][3:]
        # "## main...origin/main [ahead 2, behind 1]" | "## HEAD (no branch)" | "## No commits yet on main"
        ahead = behind = 0
        if " [" in head and head.endswith("]"):
            head, flags = head[:-1].split(" [", 1)
            for f in flags.split(", "):
                if f.startswith("ahead "):
                    ahead = int(f[6:])
                elif f.startswith("behind "):
                    behind = int(f[7:])
        branch = head.split("...")[0]
        if branch.startswith("No commits yet on "):
            branch = head[len("No commits yet on "):]
        elif branch.startswith("HEAD"):
            branch = "detached"
        dirty = any(l and not l.startswith("## ") for l in lines[1:])
        return dict(branch=branch, dirty=dirty, ahead=ahead, behind=behind)
    except Exception:
        return None


def bar(pct, cells=10):
    n = max(0, min(cells, int(round(pct / 100 * cells))))
    return "█" * n + "░" * (cells - n)


def meter(label, pct, reset_epoch=None):
    """Dim label, coloured bar, dim time until reset: `5h ███░░░░░░░ 2h10m`."""
    s = f"{DIM}{label}{RESET} {color(pct)}{bar(pct)}{RESET}"
    left = until(reset_epoch) if reset_epoch is not None else None
    if left:
        s += f" {DIM}{left}{RESET}"
    return s


def dur(ms):
    s = int(ms / 1000)
    h, m = divmod(s // 60, 60)
    return f"{h}h{m:02d}m" if h else f"{m}m"


def until(epoch):
    """Time until a unix timestamp, e.g. 2h10m; None if past/invalid."""
    try:
        left = int(epoch) - int(time.time())
    except Exception:
        return None
    if left <= 0:
        return None
    h, m = divmod(left // 60, 60)
    if h >= 24:
        return f"{h // 24}d{h % 24}h"
    return f"{h}h{m:02d}m" if h else f"{m}m"


def main():
    # Windows consoles default to cp1252, which can't encode the glyphs below.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        data = json.load(sys.stdin)
    except Exception:
        data = {}

    parts = []

    # 1. model (+ agent, session name, vim mode)
    model = (data.get("model") or {}).get("display_name") or "Claude"
    tags = []
    if (data.get("agent") or {}).get("name"):
        tags.append(f"agent:{data['agent']['name']}")
    if data.get("session_name"):
        tags.append(data["session_name"])
    if (data.get("vim") or {}).get("mode"):
        tags.append(data["vim"]["mode"])
    parts.append(f"{DIM}{model}" + (f" · {' · '.join(tags)}" if tags else "") + RESET)

    # 2. folder + branch
    ws = data.get("workspace") or {}
    cwd = ws.get("current_dir") or data.get("cwd") or os.getcwd()
    seg = f"{DIM}\U0001F4C1 {os.path.basename(os.path.normpath(cwd)) or cwd}{RESET}"
    g = git_state(cwd)
    if g:
        b = f"⎇ {g['branch']}" + ("*" if g["dirty"] else "")
        if g["ahead"]:
            b += f" ^{g['ahead']}"
        if g["behind"]:
            b += f" v{g['behind']}"
        seg += f"  {BRANCH}{b}{RESET}"
    wt = (data.get("worktree") or {}).get("name") or ws.get("git_worktree")
    if wt:
        seg += f" {DIM}({wt}){RESET}"
    parts.append(seg)

    # 3. cost · duration · lines
    cost = data.get("cost") or {}
    bits = []
    if cost.get("total_cost_usd") is not None:
        bits.append(f"${cost['total_cost_usd']:.2f}")
    if cost.get("total_duration_ms"):
        bits.append(dur(cost["total_duration_ms"]))
    add, rem = cost.get("total_lines_added"), cost.get("total_lines_removed")
    if add or rem:
        bits.append(f"+{add or 0}/-{rem or 0}")
    if bits:
        parts.append(f"{DIM}{' · '.join(bits)}{RESET}")

    # Row 2: meters (context, 5h, 7d)
    meters = []
    used = (data.get("context_window") or {}).get("used_percentage")
    if used is not None:
        meters.append(meter("ctx", used))
    rl = data.get("rate_limits") or {}
    for key, label in (("five_hour", "5h"), ("seven_day", "7d")):
        lim = rl.get(key) or {}
        if lim.get("used_percentage") is not None:
            meters.append(meter(label, lim["used_percentage"], lim.get("resets_at")))

    # Claude Code sets COLUMNS to the usable width before running the script; each printed
    # line is one status-bar row. A row that doesn't fit wraps onto extra rows.
    try:
        width = int(os.environ.get("COLUMNS") or 0)
    except ValueError:
        width = 0
    if width <= 0:
        width = 120
    width -= 2   # the bar's own padding
    for r in pack(parts, f"{DIM} | {RESET}", 3, width) + pack(meters, "    ", 4, width):
        print(r)


def pack(segments, sep, sep_w, width):
    """Join segments with sep, starting a new row whenever the next one would overflow width."""
    rows, row, row_w = [], [], 0
    for s in segments:
        w = visible_len(s)
        extra = w if not row else w + sep_w
        if row and row_w + extra > width:
            rows.append(row)
            row, row_w = [s], w
        else:
            row.append(s)
            row_w += extra
    if row:
        rows.append(row)
    return [sep.join(r) for r in rows]


ANSI = re.compile(r"\x1b\[[0-9;]*m")


def visible_len(s):
    """Printed width: strip ANSI codes; the folder emoji and branch glyph are double-width in most terminals."""
    t = ANSI.sub("", s)
    return len(t) + t.count("\U0001F4C1") + t.count("⎇")


if __name__ == "__main__":
    main()
