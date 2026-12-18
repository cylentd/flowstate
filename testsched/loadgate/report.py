"""lg.py report (SPEC 3): one table per budget from runs.jsonl, with the value it would pick.

The CPU table finds the knee: the largest budget before wall s per test stops falling (by 5%) or timeouts
rise. The claim-size table gives each class's p90 peak RSS and VRAM once it has 10 runs."""
import json
import math
import re
import time

from . import state

MIN_N = 10
FALL = 0.95    # a bigger budget must cut wall s per test to under 95% of the last to count
_UNITS = {"d": 86400, "h": 3600, "m": 60}


def seconds(text):
    """'7d' -> 604800. Days, hours or minutes."""
    m = re.fullmatch(r"(\d+)([dhm])", str(text).strip())
    if not m:
        raise ValueError(f"bad --since {text!r}: use 7d, 12h or 30m")
    return int(m.group(1)) * _UNITS[m.group(2)]


def read_runs(path=None, since=None, now=None):
    """Run records from runs.jsonl (and its rotated .1), newest `since` window only. Bad lines are skipped."""
    path = path or state.home() / "runs.jsonl"
    cutoff = None if since is None else (time.time() if now is None else now) - seconds(since)
    out = []
    for p in (path.with_name(path.name + ".1"), path):
        try:
            lines = p.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for ln in lines:
            try:
                rec = json.loads(ln)
            except ValueError:
                continue
            if isinstance(rec, dict) and (cutoff is None or rec.get("ts", 0) >= cutoff):
                out.append(rec)
    return out


def p90(values):
    """Nearest-rank 90th percentile; None for no values."""
    v = sorted(x for x in values if x is not None)
    return v[max(0, math.ceil(0.9 * len(v)) - 1)] if v else None


def _by_budget(rows):
    groups = {}
    for r in rows:
        if r.get("tests") and r.get("budget_cpu") is not None:
            groups.setdefault(int(r["budget_cpu"]), []).append(r)
    out = {}
    for b, rs in sorted(groups.items()):
        tests = sum(r["tests"] for r in rs)
        out[b] = {"n": len(rs), "wall": sum(r.get("wall_s", 0) for r in rs) / tests,
                  "cpu": sum(r.get("cpu_s", 0) for r in rs) / tests,
                  "timeouts": sum(r.get("timeouts") or 0 for r in rs), "rate": sum(r.get("timeouts") or 0 for r in rs) / tests}
    return out


def knee(rows):
    """The CPU budget to pick, or None without test runs."""
    stats = _by_budget(rows)
    best = None
    for b, s in stats.items():
        if best is not None and not (s["wall"] < stats[best]["wall"] * FALL and s["rate"] <= stats[best]["rate"]):
            break
        best = b
    return best


def _cpu_table(rows):
    stats = _by_budget(rows)
    if not stats:
        return ["CPU workers: no test runs with a budget and a test count yet"]
    out = ["CPU workers (knee: largest budget before wall s/test stops falling or timeouts rise)",
           f"{'budget':>6} {'n':>4} {'wall s/test':>12} {'cpu s/test':>11} {'timeouts':>9}"]
    out += [f"{b:>6} {s['n']:>4} {s['wall']:>12.3f} {s['cpu']:>11.3f} {s['timeouts']:>9}" for b, s in stats.items()]
    return out + [f"knee: {knee(rows)}"]


def _size_table(rows):
    by_class = {}
    for r in rows:
        by_class.setdefault(r.get("class", "?"), []).append(r)
    out = [f"Claim size per class (p90 once n >= {MIN_N})",
           f"{'class':<9} {'n':>4} {'rss GB p90':>11} {'vram GB p90':>12} {'would set':>10}"]
    for cls, rs in sorted(by_class.items()):
        rss, vram = p90([r.get("peak_rss_gb") for r in rs]), p90([r.get("peak_vram_delta_gb") for r in rs])
        pick = f"{rss:.1f} GB" if len(rs) >= MIN_N and rss is not None else f"n<{MIN_N}"
        out.append(f"{cls:<9} {len(rs):>4} {_f(rss):>11} {_f(vram):>12} {pick:>10}")
    return out


def _f(x):
    return "-" if x is None else f"{x:.2f}"


def table(since="7d", path=None, now=None):
    """The report text."""
    rows = read_runs(path, since, now)
    if not rows:
        return f"no runs in the last {since} ({(path or state.home() / 'runs.jsonl')})"
    return "\n".join([f"{len(rows)} runs, last {since}", ""] + _cpu_table(rows) + [""] + _size_table(rows))
