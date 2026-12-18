"""Token usage per Claude Code session in one project dir, since a cutoff date.

usage: python usage_by_session.py <project-dir> <YYYY-MM-DD> [--warn M]
Counts each assistant message id once. Includes subagent files in <session>/subagents.
Prints the 15 heaviest sessions, and a WARN line for each over --warn weighted millions.
Exit code 1 when any session is over the line, so a scheduled job can alert on it.
"""
import glob
import json
import os
import sys
from collections import defaultdict

# Weights relative to one input token, from the API price ratios (cache read 0.1x,
# cache write 1.25x, output 5x; claude-models-2026-10.md).
W_CACHE_READ = 0.1
W_CACHE_WRITE = 1.25
W_OUTPUT = 5
# One conductor session at 67.6M (2026-11-12 to 11-19) was 22% of the week; 30M flags a
# session at about a tenth of a typical week's total.
DEFAULT_WARN_M = 30.0
TOP_ROWS = 15
FIRST_PROMPT_CHARS = 90


def scan(path, seen, since):
    tot = defaultdict(int)
    first = ""
    for line in open(path, encoding="utf-8", errors="replace"):
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if not first and o.get("type") == "user":
            c = o.get("message", {}).get("content")
            if isinstance(c, list):
                c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
            first = (c or "")[:FIRST_PROMPT_CHARS].replace("\n", " ")
        m = o.get("message", {})
        u = m.get("usage") if isinstance(m, dict) else None
        if not u or o.get("timestamp", "") < since:
            continue
        key = m.get("id") or o.get("uuid")
        if key in seen:
            continue
        seen.add(key)
        tot["out"] += u.get("output_tokens", 0)
        tot["in"] += u.get("input_tokens", 0)
        tot["cread"] += u.get("cache_read_input_tokens", 0)
        tot["cwrite"] += u.get("cache_creation_input_tokens", 0)
        tot["msgs"] += 1
    return tot, first


def weight(t):
    return (t["in"] + W_CACHE_WRITE * t["cwrite"] + W_CACHE_READ * t["cread"]
            + W_OUTPUT * t["out"])


def session_rows(proj, since):
    """[(main totals, subagent totals, first prompt, session id)], heaviest first."""
    rows = []
    for f in glob.glob(os.path.join(proj, "*.jsonl")):
        sid = os.path.basename(f)[:-6]
        seen = set()
        tot, first = scan(f, seen, since)
        sub = defaultdict(int)
        for sf in glob.glob(os.path.join(proj, sid, "**", "*.jsonl"), recursive=True):
            st, _ = scan(sf, seen, since)
            for k, v in st.items():
                sub[k] += v
        if tot["msgs"] or sub["msgs"]:
            rows.append((tot, sub, first, sid))
    rows.sort(key=lambda r: -(weight(r[0]) + weight(r[1])))
    return rows


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    warn = DEFAULT_WARN_M
    if "--warn" in argv:
        warn = float(argv[argv.index("--warn") + 1])
        args = [a for a in args if a != argv[argv.index("--warn") + 1]]
    proj, since = args[0], args[1]
    rows = session_rows(proj, since)
    print("weighted(M) main/sub | main msgs, cread(M), cwrite(M), out(k) | session | first prompt")
    over = []
    for tot, sub, first, sid in rows[:TOP_ROWS]:
        total = (weight(tot) + weight(sub)) / 1e6
        print(f"{weight(tot)/1e6:7.1f} {weight(sub)/1e6:7.1f} | {tot['msgs']:5d} "
              f"{tot['cread']/1e6:7.1f} {tot['cwrite']/1e6:6.1f} {tot['out']/1e3:6.0f} "
              f"| {sid[:8]} | {first}")
        if total > warn:
            over.append((sid[:8], total))
    print("total weighted(M):", round(sum(weight(r[0]) + weight(r[1]) for r in rows) / 1e6, 1))
    for sid, total in over:
        print(f"WARN session {sid} used {total:.1f}M weighted, over {warn:.0f}M: /clear it")
    return 1 if over else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
