"""The claim ledger (SPEC 8): claims/<id>.claim, waiting/<id>.wait and released/<id>.released under the state
dir, and reaping.

A record is flat JSON: {id, pid, created, class, label, since, request, cpu, ram_gb, vram_gb, gpu}; a waiter
carries `waiting_on` instead of granted amounts. Callers hold state.lock() around read-reap-admit-write."""
import contextlib
import os

from . import procs, state

CLAIM_MAX_AGE_S = 12 * 3600
# A "released" marker stands in for a claim file Windows would not delete while another process read it
# (2026-12-30: a probe's own next claim waited behind its undeletable last one). reap() removes both later.
_KINDS = {"claim": ("claims", ".claim"), "wait": ("waiting", ".wait"), "released": ("released", ".released")}


def new_id(pid, now):
    """<ticks:D20>-<pid>: sorts by time, names its holder. Ticks are 100 ns units."""
    return f"{int(now * 10_000_000):020d}-{int(pid)}"


def path(kind, rid):
    folder, ext = _KINDS[kind]
    return state.home() / folder / f"{rid}{ext}"


def _read(kind):
    folder, ext = _KINDS[kind]
    d = state.home_path() / folder
    if not d.is_dir():
        return []
    out = []
    for f in d.glob(f"*{ext}"):
        rec = state.read_json(f)
        if isinstance(rec, dict) and rec.get("id") == f.stem:    # unreadable or foreign: absent
            out.append(rec)
    return sorted(out, key=lambda r: (r.get("since") or 0, r["id"]))


def _released_ids():
    folder, ext = _KINDS["released"]
    d = state.home_path() / folder
    return {f.stem for f in d.glob(f"*{ext}")} if d.is_dir() else set()


def claims():
    """Claims not yet released. A released claim whose file could not be deleted is absent here."""
    gone = _released_ids()
    return [c for c in _read("claim") if c["id"] not in gone]


def waiters():
    return _read("wait")


def add_claim(rec):
    state.atomic_write(path("claim", rec["id"]), rec)
    return rec


def add_waiter(rec):
    state.atomic_write(path("wait", rec["id"]), rec)
    return rec


def remove_claim(rid):
    with contextlib.suppress(OSError):
        os.remove(path("claim", rid))


def release_claim(rid, file=None):
    """Delete the claim file (`file`, else its ledger path); when Windows refuses (another process has it
    open), mark it released instead."""
    try:
        os.remove(file or path("claim", rid))
    except FileNotFoundError:
        pass  # swallow-ok: already gone is the goal
    except OSError:
        state.atomic_write(path("released", rid), {"id": rid})


def _reap_released():
    """Delete each released claim's leftover file, then each marker whose claim file is gone."""
    for rid in _released_ids():
        remove_claim(rid)
        if not path("claim", rid).exists():
            with contextlib.suppress(OSError):
                os.remove(path("released", rid))


def remove_waiter(rid):
    with contextlib.suppress(OSError):
        os.remove(path("wait", rid))


def _live(rec, alive):
    return alive(rec.get("pid", -1), rec.get("created"))


def _active_claim(rec, now, alive):
    return _live(rec, alive) and now - rec.get("since", now) <= CLAIM_MAX_AGE_S


def active(now, alive=procs.alive):
    """Live claims and waiters for a preview that cannot reap."""
    return ([c for c in claims() if _active_claim(c, now, alive)],
            [w for w in waiters() if _live(w, alive)])


def reap(now, alive=procs.alive):
    """Remove claims whose pid is gone, reused (create time differs) or older than 12 h, and waiters whose
    pid is gone. Returns (claim ids, waiter ids) removed."""
    gone_c = [c["id"] for c in claims() if not _active_claim(c, now, alive)]
    gone_w = [w["id"] for w in waiters() if not _live(w, alive)]
    for rid in gone_c:
        remove_claim(rid)
    for rid in gone_w:
        remove_waiter(rid)
    _reap_released()
    return gone_c, gone_w


def totals(recs):
    """Granted amounts summed over claims."""
    return {"cpu": sum(int(r.get("cpu") or 0) for r in recs),
            "ram_gb": sum(float(r.get("ram_gb") or 0) for r in recs),
            "vram_gb": sum(float(r.get("vram_gb") or 0) for r in recs),
            "gpu": sum(int(r.get("gpu") or 0) for r in recs)}
