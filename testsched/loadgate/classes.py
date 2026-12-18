"""Classes and budgets (SPEC 3, 4): the class table, config.json, the CPU rotation, default claim sizes."""
import copy
import datetime

from . import state

# SPEC 4 class table. rank: 1 is highest. mode: floor never waits, block waits, try is refused when full.
CLASSES = {
    "land": {"rank": 1, "mode": "floor", "priority": "normal"},
    "render": {"rank": 2, "mode": "block", "priority": None},
    "dev": {"rank": 3, "mode": "floor", "priority": "below_normal"},
    "browser": {"rank": 3, "mode": "try", "priority": None},
    "study": {"rank": 4, "mode": "block", "priority": "below_normal"},
    "postland": {"rank": 5, "mode": "block", "priority": "idle"},
}
FLOOR_MIN_CPU = 2

# SPEC 3 "starts at" values. config.json overrides any key; "classes" merges per class.
DEFAULTS = {
    "cpu": 8,
    "rotation": None,    # {"start": "YYYY-MM-DD", "end": "YYYY-MM-DD" (default start + 7 days), "values": [...]}
    "ram_reserve_gb": None,    # None: ram_reserve_frac of total RAM
    "ram_reserve_frac": 0.25,
    "render_ram_reserve_gb": 4.0,    # a render may dip into the RAM reserve down to this (Owner, 2026-11-29)  # magic-ok: named config default, source in the comment
    "commit_floor_gb": 2.0,
    "vram_floor_gb": 0.5,
    "gpu_slots": 1,
    "age_up_s": 7200,    # a waiter older than this ranks one class higher (Owner, 2026-10-07)
    "classes": {
        "land": {"ram_per_worker": 0.6, "ram_per_browser_worker": 1.5},
        "dev": {"ram_per_worker": 0.6, "ram_per_browser_worker": 1.5},
        # The GPU slot gates a render. The render runs inside ComfyUI, a separate process whose RAM and cached
        # models already count as used, so the claim is only the client's own RAM (story.py: ~1 GB). An 8 GB
        # claim counted ComfyUI twice and needed 16 GB available; a 7 GB VRAM claim never fit this 8 GB card.
        # An explicit vram_gb or ram_gb is still checked.
        "render": {"gpu": 1, "vram_gb": 0.0, "ram_gb": 1.0},
        "browser": {"ram_gb": 1.5},
        "study": {"cpu": 4, "ram_gb": 4.0},
        "postland": {"cpu_divisor": 4},
    },
}
ROTATION_DAYS = 7


def load_config(overrides=None):
    """DEFAULTS merged with ~/.loadgate/config.json (or `overrides` instead of the file, for tests).
    An unreadable file counts as absent."""
    cfg = copy.deepcopy(DEFAULTS)
    extra = overrides if overrides is not None else state.read_json(state.home_path() / "config.json")
    if not isinstance(extra, dict):
        return cfg
    for key, value in extra.items():
        if key == "classes" and isinstance(value, dict):
            for name, sizes in value.items():
                cfg["classes"].setdefault(name, {}).update(sizes or {})
        else:
            cfg[key] = value
    return cfg


def _date(text):
    return datetime.date.fromisoformat(str(text))


def cpu_budget(cfg, today):
    """The CPU worker budget on `today`: the rotation's value while it runs, else cfg["cpu"]."""
    rot = cfg.get("rotation")
    if not rot or not rot.get("values") or not rot.get("start"):
        return int(cfg["cpu"])
    start = _date(rot["start"])
    end = _date(rot["end"]) if rot.get("end") else start + datetime.timedelta(days=ROTATION_DAYS)
    if start <= today < end:
        return int(rot["values"][(today - start).days % len(rot["values"])])
    return int(cfg["cpu"])


def budget(cap, cfg, today=None):
    """Budgets from capacity and config. vram_gb is None when no GPU was read (VRAM is then ledger-only)."""
    today = today or datetime.date.today()
    reserve = cfg.get("ram_reserve_gb")
    if reserve is None:
        reserve = cap["ram_gb"] * cfg["ram_reserve_frac"]
    gpu = cap.get("gpu")
    return {"cpu": cpu_budget(cfg, today), "ram_gb": cap["ram_gb"] - reserve, "ram_reserve_gb": reserve,
            "vram_gb": gpu["vram_gb"] if gpu else None, "vram_floor_gb": cfg["vram_floor_gb"],
            "commit_floor_gb": cfg["commit_floor_gb"], "gpu_slots": int(cfg["gpu_slots"])}


def check(name):
    if name not in CLASSES:
        raise ValueError(f"unknown class {name!r}; one of {', '.join(CLASSES)}")
    return CLASSES[name]


def rank(name, since, now, cfg):
    """The class's rank, one higher (smaller) for a waiter older than age_up_s. Never above 1."""
    r = check(name)["rank"]
    return max(1, r - 1) if now - since > cfg["age_up_s"] else r


def request(name, bud, cfg, cpu=None, ram_gb=None, vram_gb=None, gpu=None, ram_per_worker=None,
            browser_workers=False):
    """The full request for a claim: the class's starting sizes, any given value winning.
    Floor classes (land, dev) want the CPU budget and carry ram_per_worker instead of a RAM total."""
    mode = check(name)["mode"]
    sizes = cfg["classes"].get(name, {})
    want = {"cpu": sizes.get("cpu", 0), "ram_gb": sizes.get("ram_gb", 0.0),
            "vram_gb": sizes.get("vram_gb", 0.0), "gpu": sizes.get("gpu", 0)}
    if mode == "floor":
        want["cpu"] = bud["cpu"]
        per = sizes["ram_per_browser_worker" if browser_workers else "ram_per_worker"]
        want["ram_per_worker"] = float(per if ram_per_worker is None else ram_per_worker)
    if name == "postland":
        want["cpu"] = bud["cpu"] // sizes.get("cpu_divisor", 4)
    for key, value in (("cpu", cpu), ("ram_gb", ram_gb), ("vram_gb", vram_gb), ("gpu", gpu)):
        if value is not None:
            want[key] = value
    return {"cpu": int(want["cpu"]), "ram_gb": float(want["ram_gb"]), "vram_gb": float(want["vram_gb"]),
            "gpu": int(want["gpu"]), **({"ram_per_worker": want["ram_per_worker"]} if mode == "floor" else {})}
