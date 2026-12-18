"""What a claim is charged against the RAM budget (SPEC 4.2, 2026-10-08).

A claim declares a request, but its process tree often uses far less. Charging the request for the whole run
starved every other job: on 2026-10-08 a `study` claim declared 4.0 GB while its tree used 1.6 GB private and
0.3 GB working set, and `lg.py status` showed 0.28 GB free with 11.9 GB physically free. So once a claim has
warmed up, it is charged its measured peak plus a margin, never more than the request."""

GB = 1024 ** 3

# A job loads models and data before it settles; its first minutes say little about its peak. 5 min covers
# the 2026-10-08 study's load phase; until then the declared request stands.
WARMUP_S = 300.0
# Headroom above the measured peak for growth between samples. 1.0 GB is about 60% of the 1.6 GB private peak
# measured on 2026-10-08, so a tree can grow by half again before the charge is wrong.
MARGIN_GB = 1.0
# A claim is never charged less than this, however small its tree measures: a job that has just started a
# phase can double in seconds. 1.5 GB is the browser class's request (SPEC 4), the smallest a claim asks for
# that holds a whole program; it also exceeds MARGIN_GB, so it binds when a tree measures under 0.5 GB.
FLOOR_GB = 1.5
_EPS = 1e-9


def measured_now(use):
    """The tree's larger of RSS and private GB right now, or None when the tree could not be measured.
    Private covers memory that is committed but paged out; RSS covers shared pages private omits."""
    if not use or not use.get("pids"):
        return None
    return max(use.get("rss_gb") or 0.0, use.get("private_gb") or 0.0)


def peak(rec, use):
    """The highest measured GB seen for this claim: the stored peak or the reading now. None when never measured."""
    seen = [v for v in (rec.get("peak_gb"), measured_now(use)) if v is not None]
    return max(seen) if seen else None


def ram(rec, use, now):
    """GB of the RAM budget this claim is charged at `now`: its request until the warmup passes or while
    unmeasured, then max(peak + margin, floor) capped at the request."""
    declared = float(rec.get("ram_gb") or 0)
    top = peak(rec, use)
    if declared <= 0 or top is None or now - rec.get("since", now) < WARMUP_S:
        return declared
    return min(declared, max(top + MARGIN_GB, FLOOR_GB))


def note_peak(rec, use):
    """The claim record with peak_gb raised to the reading now, or None when nothing changed."""
    top, stored = measured_now(use), rec.get("peak_gb")
    if top is None or (stored is not None and top <= stored + _EPS):
        return None
    return {**rec, "peak_gb": round(top, 4)}
