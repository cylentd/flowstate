"""Admission (SPEC 4.1) and the claim and status API (SPEC 5).

A claim is admitted when, for every resource it asks for, the ledger check (sum of claims + request <=
budget) and the live check (live free - unused part of live claims - request >= floor) both pass, and no
waiter that ranks ahead of it is waiting for a resource it also needs."""
import atexit
import contextlib
import dataclasses
import math
import os
import sys
import time

from . import capacity, charge, classes, ledger, live, procs, state

POLL_S = 2.0
WAIT_TIMEOUT_S = 3600.0    # SPEC 5: a wait with no timeout gives up after an hour and returns None
ORDER = ("ram", "cpu", "commit", "vram", "gpu")    # the order fits.waiting_on names resources in
_EPS = 1e-9


@dataclasses.dataclass
class World:
    """Everything one admission decision reads."""
    cap: dict
    budget: dict
    cfg: dict
    snap: dict
    claims: list
    waiters: list
    now: float


def needs(req):
    """The resources a request uses. RAM also uses commit."""
    out = {r for r, k in (("cpu", "cpu"), ("ram", "ram_gb"), ("vram", "vram_gb"), ("gpu", "gpu"))
           if (req.get(k) or 0) > 0}
    if "ram" in out or req.get("ram_per_worker"):
        out |= {"ram", "commit"}
    return out


def vram_used(cap, snap):
    """VRAM used on the card now (GB), or None when the card or its reading is missing."""
    gpu = cap.get("gpu")
    if not gpu or snap.get("vram_free_gb") is None:
        return None
    return gpu["vram_gb"] - snap["vram_free_gb"]


def _unused(w):
    """Reserved-but-unused per resource, summed over live claims. An unmeasured claim counts whole.
    Per-process VRAM is unreadable, so a claim's VRAM use is the card's rise since its claim-time baseline
    (vram_base_gb); a claim without a baseline counts whole."""
    out = {"cpu": 0.0, "ram": 0.0, "commit": 0.0, "vram": 0.0}
    vram_now = vram_used(w.cap, w.snap)
    for c in w.claims:
        c_use = w.snap.get("use", {}).get(c["id"])
        use = c_use or {"cores": 0.0, "rss_gb": 0.0, "private_gb": 0.0}
        vram, base = float(c.get("vram_gb") or 0), c.get("vram_base_gb")
        out["cpu"] += max(0.0, (c.get("cpu") or 0) - use["cores"])
        held_gb = charge.ram(c, c_use, w.now)    # SPEC 4.2: the measured charge, the request until warmed up
        out["ram"] += max(0.0, held_gb - use["rss_gb"])
        out["commit"] += max(0.0, held_gb - use["private_gb"])
        rise = 0.0 if base is None or vram_now is None else max(0.0, vram_now - base)
        out["vram"] += max(0.0, vram - rise)
    return out


def _charged_total(w):
    """GB of the RAM budget the live claims hold: their charges (SPEC 4.2), not their requests."""
    return sum(charge.ram(c, w.snap.get("use", {}).get(c["id"]), w.now) for c in w.claims)


def _note_peaks(w):
    """Raise each claim's stored peak to what its tree measures now. Call under state.lock()."""
    for i, c in enumerate(w.claims):
        noted = charge.note_peak(c, w.snap.get("use", {}).get(c["id"]))
        if noted:
            w.claims[i] = ledger.add_claim(noted)


def _low(*values):
    known = [v for v in values if v is not None]
    return min(known) if known else math.inf


def available(w, cls=None):
    """{resource: amount a new claim may take}: the smaller of ledger and live room, floors applied.
    A live reading that is missing leaves that resource ledger-only. A render (cls) may use the part of the
    RAM reserve above its own smaller reserve, so a render is not starved by land runs that fill the box."""
    s, b, tot, un = w.snap, w.budget, ledger.totals(w.claims), _unused(w)
    tot["ram_gb"] = _charged_total(w)
    reserve = b["ram_reserve_gb"]
    if cls == "render":
        reserve = min(reserve, w.cfg.get("render_ram_reserve_gb", classes.DEFAULTS["render_ram_reserve_gb"]))
    cpu_live = None if s.get("cpu_busy") is None else w.cap["cores"] - s["cpu_busy"] - un["cpu"]
    ram_live = None if s.get("ram_free_gb") is None else s["ram_free_gb"] - reserve - un["ram"]
    commit_live = None if s.get("commit_free_gb") is None else s["commit_free_gb"] - un["commit"] - b[
        "commit_floor_gb"]
    vram_ledger = None if b["vram_gb"] is None else b["vram_gb"] - tot["vram_gb"]
    vram_live = None if s.get("vram_free_gb") is None else s["vram_free_gb"] - un["vram"] - b["vram_floor_gb"]
    gpu_taken = bool(s.get("comfy_busy")) or (bool(s.get("gpu_busy")) and tot["gpu"] == 0)
    return {"cpu": _low(b["cpu"] - tot["cpu"], cpu_live), "ram": _low(b["ram_gb"] - tot["ram_gb"], ram_live),
            "commit": _low(commit_live), "vram": _low(vram_ledger, vram_live),
            "gpu": _low(b["gpu_slots"] - tot["gpu"], 0 if gpu_taken else None)}


def short(req, avail):
    """Resources the request does not fit in, in ORDER."""
    amount = {"cpu": req.get("cpu", 0), "ram": req.get("ram_gb", 0), "commit": req.get("ram_gb", 0),
              "vram": req.get("vram_gb", 0), "gpu": req.get("gpu", 0)}
    return [r for r in ORDER if amount[r] > 0 and amount[r] > avail[r] + _EPS]


def blockers(cls, req, w, me=None):
    """Resources this request needs that a waiter ranking ahead of it is waiting for. A waiter ranks ahead
    when its class (aged) is higher, or equal and it arrived first."""
    since = me["since"] if me else w.now
    key = (classes.rank(cls, since, w.now, w.cfg), since, me["id"] if me else "~")
    mine, out = needs(req), set()
    for wt in w.waiters:
        if me and wt["id"] == me["id"]:
            continue
        theirs = (classes.rank(wt["class"], wt["since"], w.now, w.cfg), wt["since"], wt["id"])
        if theirs < key:
            out |= mine & set(wt.get("waiting_on") or needs(wt.get("request") or {}))
    return out


def floor_grant(cls, req, avail, w):
    """Floor mode: CPU = min(wanted, max(free, 2)); land also gets max(that, budget // (land holders + 1)).
    RAM per worker can lower the count, never below 1."""
    wanted = req["cpu"]
    free = max(0, math.floor(avail["cpu"] + _EPS)) if avail["cpu"] != math.inf else wanted
    cpu = min(wanted, max(free, classes.FLOOR_MIN_CPU))
    if cls == "land":
        holders = sum(1 for c in w.claims if c.get("class") == "land")
        cpu = min(wanted, max(cpu, w.budget["cpu"] // (holders + 1)))
    per = req.get("ram_per_worker") or 0
    if per > 0:
        room = min(avail["ram"], avail["commit"])
        if room != math.inf:
            cpu = max(1, min(cpu, math.floor(room / per + _EPS)))
    return {"cpu": cpu, "ram_gb": round(cpu * per, 6), "vram_gb": 0.0, "gpu": 0}


def _plain(req):
    return {k: req.get(k, 0) for k in ("cpu", "ram_gb", "vram_gb", "gpu")}


def decide(cls, req, w, me=None):
    """{ok, granted, waiting_on} for one request in world `w`. `me` is the caller's own waiter record."""
    mode = classes.check(cls)["mode"]
    avail = available(w, cls)
    if mode == "floor":
        return {"ok": True, "granted": floor_grant(cls, req, avail, w), "waiting_on": []}
    want = _plain(req)
    if cls == "postland":
        free = max(0, math.floor(avail["cpu"] + _EPS)) if avail["cpu"] != math.inf else want["cpu"]
        want["cpu"] = min(want["cpu"], free) if free >= classes.FLOOR_MIN_CPU else want["cpu"]
    missing = set(short(want, avail)) | blockers(cls, want, w, me)
    waiting_on = [r for r in ORDER if r in missing]
    zero = {"cpu": 0, "ram_gb": 0.0, "vram_gb": 0.0, "gpu": 0}
    return {"ok": not waiting_on, "granted": zero if waiting_on else want, "waiting_on": waiting_on}


# ---- the API ----

class Claim:
    """A held claim. release() is idempotent and also runs at exit."""

    def __init__(self, rec, path=None):
        self.rec, self.id, self._path = rec, rec.get("id"), path
        self.granted = _plain(rec)
        self.released = path is None
        if not self.released:
            atexit.register(self.release)

    def release(self):
        if self.released:
            return
        self.released = True
        with contextlib.suppress(OSError):
            ledger.release_claim(self.id, self._path)
        with contextlib.suppress(Exception):
            atexit.unregister(self.release)
        state.event("release", id=self.id, cls=self.rec.get("class"))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()


@dataclasses.dataclass
class _Env:
    cap: dict
    cfg: dict
    budget: dict
    readers: object
    now: object


def _env(cap=None, cfg=None, readers=None, today=None, now=None):
    cap = cap or capacity.read()
    cfg = cfg or classes.load_config()
    return _Env(cap, cfg, classes.budget(cap, cfg, today), readers or live.Readers(), now or time.time)


def _world(e, snap):
    """Reap, then read the ledger. Call under state.lock()."""
    t = e.now()
    ledger.reap(t)
    w = World(e.cap, e.budget, e.cfg, snap, ledger.claims(), ledger.waiters(), t)
    _note_peaks(w)
    return w


def _record(cls, req, pid, label, t, **extra):
    return {"id": ledger.new_id(pid, t), "pid": pid, "created": procs.created(pid), "class": cls,
            "label": label, "since": t, "request": req, **extra}


def _admit_once(cls, req, e, me, pid, label):
    """One locked pass: (Claim or None, waiting_on)."""
    snap = live.snapshot(ledger.claims(), e.readers)
    with state.lock():
        w = _world(e, snap)
        d = decide(cls, req, w, me)
        if d["ok"]:
            rec = ledger.add_claim({**_record(cls, req, pid, label, w.now), **d["granted"],
                                    "vram_base_gb": vram_used(w.cap, snap)})
            if me:
                ledger.remove_waiter(me["id"])
            state.event("claim", id=rec["id"], cls=cls, label=label, **d["granted"])
            return Claim(rec, ledger.path("claim", rec["id"])), []
        return None, d["waiting_on"]


def _say_waiting(cls, label, waiting_on, said):
    """One stderr line when a wait starts and each time its reason changes. Returns what was said."""
    if waiting_on != said:
        who = f"{cls} {label}".strip()
        print(f"loadgate: {who} waiting on {', '.join(waiting_on) or 'a higher waiter'}", file=sys.stderr,
              flush=True)
    return waiting_on


def claim(cls, cpu=None, ram_gb=None, vram_gb=None, gpu=None, ram_per_worker=None, browser_workers=False,
          wait=None, timeout=None, label="", pid=None, cap=None, cfg=None, readers=None, today=None, now=None):
    """Claim resources for `pid` (default: this process). Floor classes are always granted; block classes
    wait (polling every 2 s) unless wait=False; try classes never wait. A wait gives up after `timeout` s,
    WAIT_TIMEOUT_S (3600) when None. Returns a Claim, or None when refused or timed out (never raises for
    either). A wait prints "loadgate: <class> <label> waiting on <resources>" to stderr when it starts and
    when the reason changes. With LOADGATE=off, every request is granted and nothing is recorded."""
    e = _env(cap, cfg, readers, today, now)
    req = classes.request(cls, e.budget, e.cfg, cpu=cpu, ram_gb=ram_gb, vram_gb=vram_gb, gpu=gpu,
                          ram_per_worker=ram_per_worker, browser_workers=browser_workers)
    if not state.enabled():
        return Claim({**req, "id": None, "class": cls, "label": label})
    mode = classes.CLASSES[cls]["mode"]
    wait = (mode == "block") if wait is None else (wait and mode == "block")
    pid = pid or os.getpid()
    deadline = e.now() + (WAIT_TIMEOUT_S if timeout is None else timeout)
    me, said = None, None
    try:
        while True:
            got, waiting_on = _admit_once(cls, req, e, me, pid, label)
            if got:
                me = None
                return got
            if not wait or e.now() >= deadline:
                state.event("refuse", cls=cls, label=label, waiting_on=waiting_on, timed_out=bool(wait))
                return None
            said = _say_waiting(cls, label, waiting_on, said)
            me = me or _record(cls, req, pid, label, e.now())
            me["waiting_on"] = waiting_on
            ledger.add_waiter(me)
            e.readers.sleep(POLL_S)
    finally:
        if me:
            ledger.remove_waiter(me["id"])


def _r(x):
    return None if x is None or x == math.inf else round(x, 2)


def _shape(w, e, fits):
    s, cap, b, use = w.snap, w.cap, w.budget, w.snap.get("use", {})
    gpu = cap.get("gpu")
    claimed_cores = sum(u["cores"] for u in use.values())
    claimed_rss = sum(u["rss_gb"] for u in use.values())
    ram_used = None if s.get("ram_free_gb") is None else cap["ram_gb"] - s["ram_free_gb"]
    gpu_held = ledger.totals(w.claims)["gpu"] > 0
    avail = available(w)
    return {
        "asof": w.now,
        "capacity": {"cores": cap["cores"], "threads": cap["threads"], "ram_gb": cap["ram_gb"],
                     "commit_gb": cap["commit_gb"], "gpu": {"name": gpu["name"], "vram_gb": gpu["vram_gb"]} if gpu
                     else None},
        "budget": {"cpu": b["cpu"], "ram_gb": b["ram_gb"], "vram_gb": b["vram_gb"], "gpu_slots": b["gpu_slots"]},
        "live": {k: s.get(k) for k in ("cpu_busy", "ram_free_gb", "commit_free_gb", "vram_free_gb", "gpu_util",
                                       "comfy_busy")},
        "unmanaged": {"cpu": _r(None if s.get("cpu_busy") is None else max(0.0, s["cpu_busy"] - claimed_cores)),
                      "ram_gb": _r(None if ram_used is None else max(0.0, ram_used - claimed_rss)),
                      "gpu_busy": bool(s.get("comfy_busy")) or (bool(s.get("gpu_busy")) and not gpu_held),
                      "browsers": s.get("browsers", [])},
        "claims": [{"id": c["id"], "class": c["class"], "pid": c["pid"], "label": c.get("label", ""),
                    **_plain(c), "since": c["since"], "measured_gb": _r(charge.peak(c, use.get(c["id"]))),
                    "charged_gb": _r(charge.ram(c, use.get(c["id"]), w.now))} for c in w.claims],
        "waiting": [{"class": x["class"], "label": x.get("label", ""), "request": x.get("request", {}),
                     "waited_s": int(w.now - x["since"])} for x in w.waiters],
        "free": {"cpu": _r(avail["cpu"]), "ram_gb": _r(avail["ram"]), "commit_gb": _r(avail["commit"]),
                 "vram_gb": _r(avail["vram"]), "gpu_slot": _r(avail["gpu"])},
        "fits": fits,
    }


def status(cls=None, cap=None, cfg=None, readers=None, today=None, now=None, **req):
    """The SPEC 5 status shape. With a class, `fits` says whether that request would be admitted now and
    what it would wait on; without one, `fits` is None."""
    e = _env(cap, cfg, readers, today, now)
    snap = live.snapshot(ledger.claims(), e.readers)
    with state.lock():
        w = _world(e, snap)
    return _shape(w, e, None if cls is None else _fits(cls, classes.request(cls, e.budget, e.cfg, **req), w))


def _fits(cls, req, w):
    """Would this request be admitted now? A floor class is never refused, so for it: do all the workers
    it wants fit (cpu, and ram_per_worker each)?"""
    if classes.CLASSES[cls]["mode"] == "floor":
        full = {**_plain(req), "ram_gb": req["cpu"] * (req.get("ram_per_worker") or 0)}
        waiting_on = short(full, available(w))
    else:
        waiting_on = decide(cls, req, w)["waiting_on"]
    return {"ok": not waiting_on, "waiting_on": waiting_on}


def fits(cls, **kw):
    """True when status(cls, **kw) says the request fits now."""
    return status(cls, **kw)["fits"]["ok"]
