"""Tests for loadgate admission: classes, ledger, admit (SPEC 3, 4, 5, 8).
Run: python -m pytest testsched/tests/test_lg_admit.py"""
import datetime
import json
import os
import pathlib
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from loadgate import admit, charge, classes, ledger, procs, state  # noqa: E402

NOW = 1_800_000_000.0
TODAY = datetime.date(2026, 10, 7)
CAP = {"cores": 14, "threads": 20, "ram_gb": 32.0, "commit_gb": 48.0,
       "gpu": {"name": "NVIDIA GeForce RTX 3060 Ti", "vram_gb": 8.0}}


@pytest.fixture(autouse=True)
def lg_home(monkeypatch):    # LOADGATE_HOME: conftest's per-test temp dir
    for name in ("LOADGATE", "TESTSCHED", "TW_SLOTS"):
        monkeypatch.delenv(name, raising=False)
    return state.home()


def cfg(**over):
    return classes.load_config(over)


def snap(**over):
    base = {"cpu_busy": 0.0, "ram_free_gb": 30.0, "commit_free_gb": 40.0, "vram_free_gb": 8.0, "gpu_util": 0,
            "gpu_busy": False, "comfy_busy": False, "use": {}, "browsers": []}
    return {**base, **over}


def held(cid, cls, cpu=0, ram=0.0, vram=0.0, gpu=0, pid=1, since=NOW):
    return {"id": cid, "class": cls, "pid": pid, "created": None, "label": cid, "since": since, "request": {},
            "cpu": cpu, "ram_gb": ram, "vram_gb": vram, "gpu": gpu}


def used(cores=0.0, rss=0.0, private=None):
    return {"pids": [1], "cores": cores, "rss_gb": rss, "private_gb": rss if private is None else private}


def waiter(wid, cls, waiting_on, since=NOW - 10, request=None):
    return {"id": wid, "class": cls, "pid": 1, "created": None, "label": wid, "since": since,
            "request": request or {}, "waiting_on": waiting_on}


def world(claims=(), waiters=(), s=None, config=None, now=NOW):
    config = config or cfg()
    return admit.World(cap=CAP, budget=classes.budget(CAP, config, TODAY), cfg=config, snap=s or snap(),
                       claims=list(claims), waiters=list(waiters), now=now)


def decide(cls, w, me=None, **req):
    return admit.decide(cls, classes.request(cls, w.budget, w.cfg, **req), w, me=me)


# ---- SPEC 4 class table ----
@pytest.mark.parametrize("name,rank,mode,priority", [
    ("land", 1, "floor", "normal"), ("render", 2, "block", None), ("dev", 3, "floor", "below_normal"),
    ("browser", 3, "try", None), ("study", 4, "block", "below_normal"), ("postland", 5, "block", "idle")])
def test_class_table_rank_mode_and_os_priority(name, rank, mode, priority):
    c = classes.CLASSES[name]
    assert (c["rank"], c["mode"], c["priority"]) == (rank, mode, priority)


@pytest.mark.parametrize("name,kw,want", [
    ("render", {}, {"cpu": 0, "ram_gb": 1.0, "vram_gb": 0.0, "gpu": 1}),
    ("browser", {}, {"cpu": 0, "ram_gb": 1.5, "vram_gb": 0.0, "gpu": 0}),
    ("study", {}, {"cpu": 4, "ram_gb": 4.0, "vram_gb": 0.0, "gpu": 0}),
    ("postland", {}, {"cpu": 2, "ram_gb": 0.0, "vram_gb": 0.0, "gpu": 0}),
    ("land", {}, {"cpu": 8, "ram_gb": 0.0, "vram_gb": 0.0, "gpu": 0, "ram_per_worker": 0.6}),
    ("dev", {}, {"cpu": 8, "ram_gb": 0.0, "vram_gb": 0.0, "gpu": 0, "ram_per_worker": 0.6}),
    ("dev", {"browser_workers": True}, {"cpu": 8, "ram_gb": 0.0, "vram_gb": 0.0, "gpu": 0, "ram_per_worker": 1.5}),
    ("study", {"cpu": 6, "ram_gb": 2}, {"cpu": 6, "ram_gb": 2.0, "vram_gb": 0.0, "gpu": 0}),
])
def test_class_starts_at_sizes(name, kw, want):
    c = cfg()
    assert classes.request(name, classes.budget(CAP, c, TODAY), c, **kw) == want


def test_unknown_class_is_refused():
    with pytest.raises(ValueError, match="unknown class 'gpu'"):
        classes.request("gpu", classes.budget(CAP, cfg(), TODAY), cfg())


# ---- SPEC 3 budgets ----
def test_budgets_start_at_the_spec_values():
    assert classes.budget(CAP, cfg(), TODAY) == {"cpu": 8, "ram_gb": 24.0, "ram_reserve_gb": 8.0, "vram_gb": 8.0,
                                                 "vram_floor_gb": 0.5, "commit_floor_gb": 2.0, "gpu_slots": 1}


def test_budget_without_a_gpu_has_no_vram():
    b = classes.budget({**CAP, "gpu": None}, cfg(), TODAY)
    assert b["vram_gb"] is None and b["gpu_slots"] == 1


@pytest.mark.parametrize("day,want", [(7, 8), (8, 6), (9, 8), (10, 10), (11, 14), (12, 6), (14, 10), (15, 8),
                                      (30, 8)])
def test_cpu_budget_rotates_6_8_10_14_for_a_week_then_holds_at_8(day, want):
    c = cfg(rotation={"start": "2026-10-08", "values": [6, 8, 10, 14]})
    assert classes.budget(CAP, c, datetime.date(2026, 10, day))["cpu"] == want


def test_rotation_end_date_is_config():
    c = cfg(rotation={"start": "2026-10-08", "end": "2026-10-10", "values": [6, 8, 10, 14]})
    assert [classes.budget(CAP, c, datetime.date(2026, 10, d))["cpu"] for d in (8, 9, 10)] == [6, 8, 8]


def test_config_json_overrides_the_defaults(lg_home):
    (lg_home / "config.json").write_text(json.dumps({"cpu": 12, "ram_reserve_gb": 6,
                                                     "classes": {"study": {"cpu": 3}}}), encoding="utf-8")
    c = classes.load_config()
    b = classes.budget(CAP, c, TODAY)
    assert (b["cpu"], b["ram_gb"]) == (12, 26.0)
    assert classes.request("study", b, c) == {"cpu": 3, "ram_gb": 4.0, "vram_gb": 0.0, "gpu": 0}


def test_an_unreadable_config_json_means_defaults(lg_home):
    (lg_home / "config.json").write_text("{broken", encoding="utf-8")
    assert classes.budget(CAP, classes.load_config(), TODAY)["cpu"] == 8


# ---- SPEC 4.1 ledger check ----
def test_ledger_refuses_past_the_cpu_budget_while_live_cpu_is_free():
    d = decide("study", world([held("a", "study", cpu=6)]))
    assert (d["ok"], d["waiting_on"]) == (False, ["cpu"])


def test_ledger_refuses_past_the_ram_budget():
    d = decide("study", world([held("a", "render", ram=21.0)], s=snap(use={"a": used(rss=21.0)}), ))
    assert d["waiting_on"] == ["ram"]


# ---- SPEC 4.1 live check, per resource ----
def test_unmanaged_ram_refuses_a_claim_the_ledger_allows():
    # Nothing claimed (ledger 0 + 4 <= 24), but unmanaged use left 10 GB available: 10 - 8 reserve < 4.
    d = decide("study", world(s=snap(ram_free_gb=10.0)))
    assert (d["ok"], d["waiting_on"]) == (False, ["ram"])


@pytest.mark.parametrize("want,ok", [(2.0, True), (2.5, False)])
def test_a_claims_used_ram_is_not_counted_twice(want, ok):
    # Claim of 8 GB whose tree uses 6: available 12 already excludes the 6, so only 2 is subtracted.
    w = world([held("a", "study", ram=8.0)], s=snap(ram_free_gb=12.0, use={"a": used(rss=6.0)}))
    assert decide("browser", w, ram_gb=want)["ok"] is ok


def test_an_unmeasured_claim_counts_whole():
    w = world([held("a", "study", ram=8.0)], s=snap(ram_free_gb=12.0))
    assert decide("browser", w, ram_gb=0.5)["waiting_on"] == ["ram"]


@pytest.mark.parametrize("want,ok", [(3, True), (4, False)])
def test_a_claims_used_cores_are_not_counted_twice(want, ok):
    # 14 cores, 10 busy (3 of them the claim's tree): free 4, minus the claim's 1 unused core = 3.
    w = world([held("a", "study", cpu=4)], s=snap(cpu_busy=10.0, use={"a": used(cores=3.0)}))
    assert decide("study", w, cpu=want, ram_gb=0)["ok"] is ok


def test_busy_cores_refuse_cpu_the_ledger_allows():
    assert decide("study", world(s=snap(cpu_busy=12.0)))["waiting_on"] == ["cpu"]


@pytest.mark.parametrize("want,ok", [(3.0, True), (3.5, False)])
def test_the_2_gb_commit_floor_refuses(want, ok):
    d = decide("browser", world(s=snap(commit_free_gb=5.0)), ram_gb=want)
    assert (d["ok"], d["waiting_on"]) == (ok, [] if ok else ["commit"])


def test_commit_subtracts_only_a_claims_unused_private_bytes():
    # claim 4 GB, private 1 GB: 3 unused; 8 free - 3 unused - 2 floor leaves 3 to request.
    w = world([held("a", "study", ram=4.0)], s=snap(commit_free_gb=8.0, use={"a": used(rss=4.0, private=1.0)}))
    assert decide("browser", w, ram_gb=3.0)["ok"] is True
    assert decide("browser", w, ram_gb=3.5)["waiting_on"] == ["commit"]


@pytest.mark.parametrize("vram_free,ok", [(7.6, True), (7.4, False)])
def test_vram_keeps_a_half_gb_floor(vram_free, ok):
    d = decide("render", world(s=snap(vram_free_gb=vram_free)), vram_gb=7.0)
    assert (d["ok"], d["waiting_on"]) == (ok, [] if ok else ["vram"])


def test_a_vram_claim_counts_whole_because_per_process_use_is_unreadable():
    w = world([held("a", "render", vram=2.0)], s=snap(vram_free_gb=6.0, use={"a": used()}))
    assert decide("browser", w, ram_gb=0, vram_gb=3.0)["ok"] is True
    assert decide("browser", w, ram_gb=0, vram_gb=4.0)["waiting_on"] == ["vram"]


@pytest.mark.parametrize("want,ok", [(2.5, True), (3.0, False)])
def test_a_vram_claims_used_part_since_its_baseline_is_not_counted_twice(want, ok):
    # 8 GB card. Claim of 4 GB taken at 1 GB used; now 4 GB used, so the claim uses 3 and 1 is unused.
    # 4 free - 1 unused - 0.5 floor = 2.5 for a new request.
    w = world([{**held("a", "render", vram=4.0), "vram_base_gb": 1.0}], s=snap(vram_free_gb=4.0))
    d = decide("browser", w, ram_gb=0, vram_gb=want)
    assert (d["ok"], d["waiting_on"]) == (ok, [] if ok else ["vram"])


def test_a_vram_claim_records_the_vram_used_at_claim_time(lg_home):
    gpu = {"name": "NVIDIA GeForce RTX 3060 Ti", "vram_gb": 8.0, "vram_used_gb": 1.35, "util": 0}
    admit.claim("browser", ram_gb=0, vram_gb=2.0, **env(Fake(gpu=gpu)))
    assert ledger.claims()[0]["vram_base_gb"] == pytest.approx(1.35)


@pytest.mark.parametrize("claims,s,ok", [
    ([], snap(), True),
    ([held("r", "render", gpu=1, vram=0.5, ram=0.5)], snap(), False),
    ([], snap(comfy_busy=True), False),
    ([], snap(gpu_busy=True), False),
], ids=["free", "render-claim", "comfy-queue", "gpu-util"])
def test_the_gpu_slot(claims, s, ok):
    d = decide("render", world(claims, s=s), ram_gb=1, vram_gb=1)
    assert (d["ok"], d["waiting_on"]) == (ok, [] if ok else ["gpu"])


def test_a_default_render_claim_fits_the_live_box_while_comfyui_holds_its_ram_and_models():
    # 2026-10-07 live: 13 GB of 32 available (ComfyUI's RAM counted used), 1.35 GB of models cached, GPU idle.
    gpu = {"name": "NVIDIA GeForce RTX 3060 Ti", "vram_gb": 8.0, "vram_used_gb": 1.35, "util": 0}
    s = admit.status("render", **env(Fake(ram_free=13.0, commit_free=20.0, gpu=gpu)))
    assert s["fits"] == {"ok": True, "waiting_on": []}


def test_render_may_use_the_ram_reserve_that_other_classes_must_leave():
    # 32 GB box, 8 GB reserve. 7 GB free is 1 GB under the reserve: a study waits, a render still fits
    # because it may dip to the 4 GB render reserve (Owner, 2026-11-29: render waited 900+ s behind land runs).
    s = snap(ram_free_gb=7.0)
    assert decide("study", world(s=s))["waiting_on"] == ["ram"]
    assert decide("render", world(s=s))["ok"] is True


def test_render_still_waits_below_its_own_reserve():
    assert decide("render", world(s=snap(ram_free_gb=4.5)))["waiting_on"] == ["ram"]


def test_the_render_ram_reserve_is_config():
    c = cfg(render_ram_reserve_gb=8.0)
    assert decide("render", world(s=snap(ram_free_gb=7.0), config=c))["waiting_on"] == ["ram"]


def test_without_nvidia_smi_vram_is_ledger_only():
    w = admit.World(cap={**CAP, "gpu": None}, budget=classes.budget({**CAP, "gpu": None}, cfg(), TODAY),
                    cfg=cfg(), snap=snap(vram_free_gb=None), claims=[], waiters=[], now=NOW)
    assert decide("render", w)["ok"] is True


# ---- SPEC 4 floor mode ----
@pytest.mark.parametrize("holders,want", [(1, 4), (2, 2), (3, 2)])
def test_land_gets_a_fair_share_of_the_budget(holders, want):
    claims = [held(f"l{i}", "land", cpu=8 // holders) for i in range(holders)]
    d = decide("land", world(claims, s=snap(cpu_busy=14.0)))
    assert (d["ok"], d["granted"]["cpu"]) == (True, want)


@pytest.mark.parametrize("busy,want", [(14.0, 2), (9.0, 5), (0.0, 8)])
def test_dev_gets_what_is_free_and_at_least_2(busy, want):
    d = decide("dev", world(s=snap(cpu_busy=busy)))
    assert (d["ok"], d["granted"]["cpu"]) == (True, want)


def test_dev_gets_no_fair_share_beside_a_land():
    d = decide("dev", world([held("l", "land", cpu=8)], s=snap(cpu_busy=14.0)))
    assert d["granted"]["cpu"] == 2


def test_floor_mode_is_capped_by_what_is_wanted():
    assert decide("dev", world(), cpu=1)["granted"]["cpu"] == 1


@pytest.mark.parametrize("ram_free,want", [(9.3, 2), (8.1, 1), (4.0, 1)])
def test_a_run_short_on_ram_gets_fewer_workers_never_fewer_than_1(ram_free, want):
    d = decide("dev", world(s=snap(ram_free_gb=ram_free)))
    assert d["granted"]["cpu"] == want
    assert d["granted"]["ram_gb"] == pytest.approx(want * 0.6)


def test_floor_mode_never_waits_behind_a_higher_waiter():
    d = decide("dev", world(waiters=[waiter("w", "land", ["cpu"])], s=snap(cpu_busy=14.0)))
    assert d["ok"] is True


# ---- SPEC 4 postland ----
@pytest.mark.parametrize("busy,ok,cpu", [(13.0, False, 0), (12.0, True, 2), (11.0, True, 3), (0.0, True, 4)])
def test_postland_blocks_until_2_cores_are_free(busy, ok, cpu):
    c = cfg(cpu=16)
    d = decide("postland", world(s=snap(cpu_busy=busy), config=c))
    assert d["ok"] is ok
    assert d["granted"]["cpu"] == cpu


# ---- SPEC 4.1 waiters ----
def test_a_higher_class_waiter_blocks_a_lower_one_needing_the_same_resource():
    w = world(waiters=[waiter("r", "render", ["ram"])])
    assert decide("study", w)["waiting_on"] == ["ram"]


def test_a_higher_class_waiter_does_not_block_one_needing_another_resource():
    w = world(waiters=[waiter("r", "render", ["ram"])])
    assert decide("postland", w)["ok"] is True


def test_a_lower_class_waiter_never_blocks_a_higher_one():
    w = world(waiters=[waiter("s", "study", ["ram", "cpu"])])
    assert decide("render", w)["ok"] is True


def test_equal_classes_go_by_arrival():
    early = waiter("a", "study", ["cpu"], since=NOW - 20, request={"cpu": 4, "ram_gb": 4})
    late = waiter("b", "study", ["cpu"], since=NOW - 10, request={"cpu": 4, "ram_gb": 4})
    w = world(waiters=[early, late])
    assert decide("study", w, me=late)["waiting_on"] == ["cpu"]
    assert decide("study", w, me=early)["ok"] is True


@pytest.mark.parametrize("age,blocked", [(7201, True), (3600, False)])
def test_a_waiter_older_than_2_hours_moves_up_one_class(age, blocked):
    # postland (5) aged past 2 h ranks as 4, equal to study, and arrived first.
    w = world(waiters=[waiter("p", "postland", ["cpu"], since=NOW - age)])
    assert (decide("study", w)["waiting_on"] == ["cpu"]) is blocked


# ---- ledger and reaping (SPEC 8) ----
def dead_pid():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


def test_dead_claimants_and_waiters_are_reaped():
    me, gone = os.getpid(), dead_pid()
    created = procs.created(me)
    ledger.add_claim({"id": "live", "pid": me, "created": created, "since": NOW, "class": "dev"})
    ledger.add_claim({"id": "dead", "pid": gone, "created": None, "since": NOW, "class": "dev"})
    ledger.add_claim({"id": "reused", "pid": me, "created": created - 3600, "since": NOW, "class": "dev"})
    ledger.add_claim({"id": "old", "pid": me, "created": created, "since": NOW - 12 * 3600 - 1, "class": "dev"})
    ledger.add_waiter({"id": "w-live", "pid": me, "created": created, "since": NOW, "class": "study"})
    ledger.add_waiter({"id": "w-dead", "pid": gone, "created": None, "since": NOW, "class": "study"})
    ledger.reap(now=NOW)
    assert [c["id"] for c in ledger.claims()] == ["live"]
    assert [w["id"] for w in ledger.waiters()] == ["w-live"]


def test_an_unreadable_claim_file_counts_as_absent(lg_home):
    (lg_home / "claims").mkdir()
    (lg_home / "claims" / "00000000000000000001-1.claim").write_text("{bad", encoding="utf-8")
    assert ledger.claims() == []


def test_new_ids_sort_by_time_and_carry_the_pid():
    a, b = ledger.new_id(42, NOW), ledger.new_id(42, NOW + 1)
    assert a < b and a.endswith("-42") and len(a.split("-")[0]) == 20


def test_totals_sum_the_granted_amounts():
    t = ledger.totals([held("a", "dev", cpu=2, ram=1.2), held("b", "render", ram=8, vram=7, gpu=1)])
    assert t == {"cpu": 2, "ram_gb": pytest.approx(9.2), "vram_gb": 7.0, "gpu": 1}


# ---- claim(), release (SPEC 5) ----
class Fake:
    """Live readers with fixed answers; sleep runs a hook so a test can change the world between polls."""

    def __init__(self, busy=0.0, ram_free=30.0, commit_free=40.0, gpu=None, comfy=False, on_sleep=None):
        self.busy, self.ram_free, self.commit_free = busy, ram_free, commit_free
        self.gpu_reading, self.comfy_state, self.on_sleep, self.slept = gpu, comfy, on_sleep, []

    # six fixed-answer readers, one line each
    def procs(self): return []    # noqa: E704
    def cpu_busy(self, window): return self.busy    # noqa: E704
    def memory(self): return {"ram_free_gb": self.ram_free, "commit_free_gb": self.commit_free}    # noqa: E704
    def gpu(self): return self.gpu_reading    # noqa: E704
    def comfy(self): return self.comfy_state    # noqa: E704
    def sessions(self): return {}    # noqa: E704

    def sleep(self, s):
        self.slept.append(s)
        if len(self.slept) > 1000:
            raise RuntimeError("still waiting after 1000 polls")
        if self.on_sleep:
            self.on_sleep()


def env(readers, **kw):
    return {"cap": CAP, "cfg": cfg(), "readers": readers, "today": TODAY, **kw}


def test_a_granted_claim_is_recorded_and_released(lg_home):
    c = admit.claim("study", label="sim", **env(Fake()))
    rec = json.loads(next((lg_home / "claims").glob("*.claim")).read_text(encoding="utf-8"))
    assert (rec["class"], rec["pid"], rec["cpu"], rec["ram_gb"], rec["label"]) == ("study", os.getpid(), 4, 4.0,
                                                                                    "sim")
    assert c.granted == {"cpu": 4, "ram_gb": 4.0, "vram_gb": 0.0, "gpu": 0}
    c.release()
    assert list((lg_home / "claims").glob("*.claim")) == []


def test_a_release_while_a_waiter_reads_the_claim_file_still_frees_it(lg_home):
    # Windows refuses to delete a file another process has open; waiters poll the claims every 2 s.
    # A swallowed delete left the claim live while its pid ran, so its own next claim waited forever.
    c = admit.claim("study", **env(Fake()))
    with open(ledger.path("claim", c.id), encoding="utf-8"):
        c.release()
    assert ledger.claims() == []
    assert admit.claim("study", wait=False, **env(Fake())) is not None


def test_reap_deletes_a_released_claim_file_and_its_marker_once_nothing_reads_them(lg_home):
    c = admit.claim("study", **env(Fake()))
    def left():
        return sorted(p.suffix for p in lg_home.rglob("*") if p.is_file() and p.suffix in (".claim", ".released"))
    with open(ledger.path("claim", c.id), encoding="utf-8"):
        c.release()
        ledger.reap(c.rec["since"])    # the claim's own clock: not old enough for the 12 h age reap
        while_held = left()
    ledger.reap(c.rec["since"])
    assert (while_held, left()) == ([".claim", ".released"], [])


def test_a_claim_is_a_context_manager(lg_home):
    with admit.claim("browser", **env(Fake())) as c:
        assert c.id and len(ledger.claims()) == 1
    assert ledger.claims() == []


def test_a_try_class_is_refused_when_full_and_leaves_no_waiter(lg_home):
    assert admit.claim("browser", **env(Fake(ram_free=9.0))) is None
    assert ledger.claims() == [] and ledger.waiters() == []


def test_render_is_refused_by_3_busy_gpu_samples_with_no_claim():
    gpu = {"name": "RTX", "vram_gb": 8.0, "vram_used_gb": 0.5, "util": 90}
    fake = Fake(gpu=gpu)
    assert admit.claim("render", wait=False, **env(fake)) is None
    assert fake.slept == [1.0, 1.0]


def test_a_blocking_claim_waits_polling_every_2_s_then_is_admitted(lg_home):
    me = os.getpid()
    ledger.add_claim({**held("blocker", "study", cpu=6), "pid": me, "created": procs.created(me)})
    seen_waiting = []

    def free_it():
        seen_waiting.append([w["waiting_on"] for w in ledger.waiters()])
        ledger.remove_claim("blocker")

    fake = Fake(on_sleep=free_it)
    c = admit.claim("study", **env(fake))
    assert c is not None and c.granted["cpu"] == 4
    assert fake.slept == [2.0] and seen_waiting == [[["cpu"]]]
    assert ledger.waiters() == []


def test_a_blocking_claim_times_out_and_removes_its_waiter(lg_home):
    me = os.getpid()
    ledger.add_claim({**held("blocker", "study", cpu=6), "pid": me, "created": procs.created(me)})
    clock = [NOW]
    fake = Fake(on_sleep=lambda: clock.__setitem__(0, clock[0] + 2))
    assert admit.claim("study", timeout=5, now=lambda: clock[0], **env(fake)) is None
    assert len(fake.slept) == 3 and ledger.waiters() == []


def test_a_wait_with_no_timeout_gives_up_after_the_3600_s_default_and_returns_none(lg_home):
    ledger.add_claim({**held("blocker", "study", cpu=6), "pid": os.getpid(), "created": procs.created(os.getpid())})
    clock = [NOW]
    fake = Fake(on_sleep=lambda: clock.__setitem__(0, clock[0] + 600))
    assert admit.claim("study", wait=True, timeout=None, now=lambda: clock[0], **env(fake)) is None
    assert (len(fake.slept), clock[0] - NOW, ledger.waiters()) == (6, 3600, [])


def test_a_wait_prints_a_waiting_line_first_and_when_the_reason_changes(lg_home, capsys):
    ledger.add_claim({**held("blocker", "study", cpu=6), "pid": os.getpid(), "created": procs.created(os.getpid())})
    fake = Fake()    # sleep 1: cpu freed but RAM short; sleep 2: still RAM; sleep 3: fits
    fake.on_sleep = lambda: (ledger.remove_claim("blocker"), setattr(fake, "ram_free", (9.0, 9.0, 30.0)[len(fake.slept) - 1]))
    assert admit.claim("study", label="sim", **env(fake)) is not None
    assert capsys.readouterr().err.splitlines() == ["loadgate: study sim waiting on cpu",
                                                    "loadgate: study sim waiting on ram"]


def test_loadgate_off_grants_everything_and_records_nothing(monkeypatch):
    monkeypatch.setenv("LOADGATE", "off")
    c = admit.claim("study", **env(Fake(ram_free=0.0)))
    assert c.granted == {"cpu": 4, "ram_gb": 4.0, "vram_gb": 0.0, "gpu": 0}
    assert ledger.claims() == []
    c.release()


# ---- status (SPEC 5 shape) ----
def test_status_matches_the_spec_shape_and_names_what_it_waits_on(lg_home):
    me = os.getpid()
    ledger.add_claim({**held("r", "render", ram=8.0, vram=7.0, gpu=1), "pid": me, "created": procs.created(me)})
    ledger.add_waiter({**waiter("w", "study", ["cpu"], since=NOW - 30), "pid": me, "created": procs.created(me),
                       "request": {"cpu": 4, "ram_gb": 4.0}})
    gpu = {"name": "RTX", "vram_gb": 8.0, "vram_used_gb": 7.5, "util": 95}
    s = admit.status("study", cpu=4, ram_gb=4, now=lambda: NOW, **env(Fake(busy=3.0, ram_free=11.0, gpu=gpu)))
    assert set(s) == {"asof", "capacity", "budget", "live", "unmanaged", "claims", "waiting", "free", "fits"}
    assert set(s["capacity"]) == {"cores", "threads", "ram_gb", "commit_gb", "gpu"}
    assert s["capacity"]["gpu"] == {"name": "NVIDIA GeForce RTX 3060 Ti", "vram_gb": 8.0}
    assert s["budget"] == {"cpu": 8, "ram_gb": 24.0, "vram_gb": 8.0, "gpu_slots": 1}
    assert set(s["live"]) == {"cpu_busy", "ram_free_gb", "commit_free_gb", "vram_free_gb", "gpu_util", "comfy_busy"}
    assert s["unmanaged"] == {"cpu": 3.0, "ram_gb": 21.0, "gpu_busy": False, "browsers": []}
    assert s["claims"] == [{"id": "r", "class": "render", "pid": me, "label": "r", "cpu": 0, "ram_gb": 8.0,
                            "vram_gb": 7.0, "gpu": 1, "since": NOW, "measured_gb": None, "charged_gb": 8.0}]
    assert s["waiting"] == [{"class": "study", "label": "w", "request": {"cpu": 4, "ram_gb": 4.0}, "waited_s": 30}]
    # vram: 0.5 free now - the whole 7 GB claim - 0.5 floor (SPEC 4.1: per-process VRAM is unreadable)
    assert s["free"] == {"cpu": 8, "ram_gb": -5.0, "commit_gb": 30.0, "vram_gb": -7.0, "gpu_slot": 0}
    assert s["fits"] == {"ok": False, "waiting_on": ["ram", "cpu"]}


@pytest.mark.parametrize("busy,ram_free,want", [(0.0, 30.0, {"ok": True, "waiting_on": []}),
                                                (12.0, 30.0, {"ok": False, "waiting_on": ["cpu"]}),
                                                (0.0, 9.0, {"ok": False, "waiting_on": ["ram"]})])
def test_status_fits_for_a_floor_class_asks_whether_all_wanted_workers_fit(busy, ram_free, want):
    # dev --cpu 4 at 0.6 GB per worker: 4 free cores and 2.4 GB above the reserve.
    s = admit.status("dev", cpu=4, **env(Fake(busy=busy, ram_free=ram_free)))
    assert s["fits"] == want


REAL_HOME = pathlib.Path.home() / ".loadgate"


def test_resolving_home_to_the_real_loadgate_fails_the_test(monkeypatch):
    monkeypatch.setenv("LOADGATE_HOME", str(REAL_HOME))
    with pytest.raises(AssertionError, match="real ~/.loadgate"):
        state.home()


def test_an_exit_time_release_after_the_tests_env_is_undone_misses_the_real_loadgate(monkeypatch):
    monkeypatch.undo()    # what an unreleased Claim's atexit release sees once every test's env is restored
    assert pathlib.Path(os.environ.get("LOADGATE_HOME") or REAL_HOME).resolve() != REAL_HOME.resolve()


def test_status_without_a_class_has_no_fits_and_fits_answers_a_bool():
    assert admit.status(**env(Fake()))["fits"] is None
    assert admit.fits("study", **env(Fake())) is True
    assert admit.fits("study", **env(Fake(ram_free=9.0))) is False


# ---- SPEC 4.2 measured charge (2026-10-08) ----
OLD = NOW - charge.WARMUP_S - 60    # a claim past its warmup
GB_FREE = 11.9    # the 2026-10-08 study claim: declared 4.0, tree 0.3 working set / 1.6 private, 11.9 GB free


def measured_world(since=OLD, extra=None, **use):
    rec = {**held("a", "study", ram=4.0, since=since), **(extra or {})}
    return world([rec], s=snap(ram_free_gb=GB_FREE, use={"a": used(**use)}))


def test_a_warmed_up_claim_is_charged_its_measured_peak_plus_the_margin_not_its_request():
    # Reserve 8 GB. Peak is the larger of working set 0.3 and private 1.6. Charge 1.6 + margin; unused = charge - 0.3.
    free = admit.available(measured_world(rss=0.3, private=1.6))["ram"]
    assert free == pytest.approx(GB_FREE - 8.0 - (1.6 + charge.MARGIN_GB - 0.3))
    assert free > 1.0    # the 4 GB request left 0.2


def test_a_claim_keeps_its_declared_request_until_the_warmup_passes():
    free = admit.available(measured_world(since=NOW - charge.WARMUP_S + 60, rss=0.3, private=1.6))["ram"]
    assert free == pytest.approx(GB_FREE - 8.0 - (4.0 - 0.3))


def test_the_charge_never_exceeds_the_request():
    free = admit.available(measured_world(rss=0.3, private=6.0))["ram"]
    assert free == pytest.approx(GB_FREE - 8.0 - (4.0 - 0.3))


def test_the_charge_never_drops_below_the_floor():
    free = admit.available(measured_world(rss=0.01, private=0.02))["ram"]
    assert free == pytest.approx(GB_FREE - 8.0 - (charge.FLOOR_GB - 0.01))


def test_a_stored_peak_holds_the_charge_after_the_tree_shrinks():
    free = admit.available(measured_world(extra={"peak_gb": 2.0}, rss=0.3, private=0.5))["ram"]
    assert free == pytest.approx(GB_FREE - 8.0 - (2.0 + charge.MARGIN_GB - 0.3))


def test_an_unmeasured_claim_is_charged_its_request_after_the_warmup():
    w = world([held("a", "study", ram=4.0, since=OLD)], s=snap(ram_free_gb=GB_FREE))
    assert admit.available(w)["ram"] == pytest.approx(GB_FREE - 8.0 - 4.0)


def test_the_ledger_check_sums_charges_not_requests():
    # Budget 24. A 20 GB claim measured at 2 GB is charged 2 + margin, so a 4 GB claim fits the ledger.
    w = world([held("a", "render", ram=20.0, since=OLD)], s=snap(ram_free_gb=30.0, use={"a": used(rss=2.0)}))
    assert admit.available(w)["ram"] == pytest.approx(24.0 - (2.0 + charge.MARGIN_GB))


def test_status_reports_each_claims_measured_and_charged_gb_and_remembers_the_peak(lg_home):
    me = os.getpid()
    ledger.add_claim({**held("a", "study", ram=4.0, since=OLD), "pid": me, "created": procs.created(me)})
    f = Fake()
    f.procs = lambda: [{"pid": me, "ppid": 0, "name": "x", "cmdline": "", "rss": int(0.3 * 1024 ** 3),
                        "private": int(1.6 * 1024 ** 3), "cpu_s": 0.0}]
    s = admit.status(now=lambda: NOW, **env(f))
    assert s["claims"][0]["measured_gb"] == pytest.approx(1.6, abs=0.01)
    assert s["claims"][0]["charged_gb"] == pytest.approx(1.6 + charge.MARGIN_GB, abs=0.01)
    assert ledger.claims()[0]["peak_gb"] == pytest.approx(1.6, abs=0.01)
