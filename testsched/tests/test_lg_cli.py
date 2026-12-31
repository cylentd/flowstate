"""Tests for the lg.py CLI: claim, release, status (SPEC 5, 7).
Run: python -m pytest testsched/tests/test_lg_cli.py"""
import datetime
import json
import os
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import lg  # noqa: E402
from loadgate import ledger, state  # noqa: E402

TODAY = datetime.date(2026, 10, 7)
CAP = {"cores": 14, "threads": 20, "ram_gb": 32.0, "commit_gb": 48.0,
       "gpu": {"name": "NVIDIA GeForce RTX 3060 Ti", "vram_gb": 8.0}}


class FakeReaders:
    """A machine with 30 GB of free RAM and no other load; override per test."""

    def __init__(self, ram_free=30.0, sleeper=time.sleep):
        self.ram_free, self._sleep = ram_free, sleeper

    def procs(self):
        return []

    def cpu_busy(self, window):
        return 0.0

    def memory(self):
        return {"ram_free_gb": self.ram_free, "commit_free_gb": 40.0}

    def gpu(self):
        return {"name": "x", "vram_gb": 8.0, "vram_used_gb": 0.0, "util": 0}

    def comfy(self):
        return False

    def sessions(self):
        return {}

    def sleep(self, s):
        self._sleep(s)


@pytest.fixture(autouse=True)
def lg_home(tmp_path, monkeypatch):
    monkeypatch.setenv("LOADGATE_HOME", str(tmp_path / "lg"))
    for k in ("LOADGATE", "TESTSCHED", "TW_SLOTS"):
        monkeypatch.delenv(k, raising=False)
    return state.home()


def cli(argv, ram_free=30.0):
    return lg.main(argv, readers=FakeReaders(ram_free), cap=CAP, today=TODAY)


@pytest.fixture
def sleeper():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    yield p
    p.kill()
    p.wait()


# ---- claim ----

def test_claim_try_granted_prints_json_and_exits_0(capsys):
    code = cli(["claim", "--class", "browser", "--try", "--label", "b1"])
    out = json.loads(capsys.readouterr().out)
    assert (code, out["granted"]["ram_gb"], out["id"] is not None) == (0, 1.5, True)


def test_claim_try_granted_survives_the_cli_exit(capsys):
    cli(["claim", "--class", "browser", "--try"])
    cid = json.loads(capsys.readouterr().out)["id"]
    assert [c["id"] for c in ledger.claims()] == [cid]


def test_claim_try_when_full_exits_75(capsys):
    code = cli(["claim", "--class", "browser", "--try"], ram_free=8.5)    # 0.5 GB above the 8 GB reserve
    assert (code, ledger.claims()) == (75, [])


def test_claim_wait_with_timeout_1_exits_75_after_one_second():
    t0 = time.monotonic()
    code = cli(["claim", "--class", "study", "--wait", "--timeout", "1"], ram_free=6.0)
    elapsed = time.monotonic() - t0
    assert code == 75 and 0.9 <= elapsed < 30    # upper bound only catches a wait that ignored --timeout


def test_claim_pid_holds_for_that_process_and_is_reaped_when_it_dies(capsys, sleeper):
    cli(["claim", "--class", "browser", "--try", "--pid", str(sleeper.pid)])
    cid = json.loads(capsys.readouterr().out)["id"]
    held = [c["pid"] for c in ledger.claims()]
    sleeper.kill()
    sleeper.wait()
    cli(["status", "--json"])
    assert (held, cid.endswith(f"-{sleeper.pid}"), ledger.claims()) == ([sleeper.pid], True, [])


def test_claim_defaults_to_the_callers_parent_pid(capsys):
    cli(["claim", "--class", "browser", "--try"])
    capsys.readouterr()
    assert [c["pid"] for c in ledger.claims()] == [os.getppid()]


# ---- release ----

def test_release_removes_the_claim(capsys):
    cli(["claim", "--class", "browser", "--try"])
    cid = json.loads(capsys.readouterr().out)["id"]
    code = cli(["release", cid])
    assert (code, ledger.claims()) == (0, [])


def test_release_while_a_waiter_reads_the_claim_file_still_frees_it(capsys):
    # Windows refuses to delete a file another process has open; a --pid claim then outlived its release.
    cli(["claim", "--class", "browser", "--try"])
    cid = json.loads(capsys.readouterr().out)["id"]
    with open(ledger.path("claim", cid), encoding="utf-8"):
        code = cli(["release", cid])
    assert (code, ledger.claims()) == (0, [])


def test_release_of_an_unknown_id_exits_1():
    assert cli(["release", "no-such-id"]) == 1


# ---- status ----

def test_status_json_prints_the_spec_shape(capsys):
    code = cli(["status", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert {"asof", "capacity", "budget", "live", "unmanaged", "claims", "waiting", "free", "fits"} <= set(out)


def test_status_fits_exits_0_when_the_request_fits(capsys):
    code = cli(["status", "--json", "--fits", "study", "--cpu", "4", "--ram", "4"])
    assert (code, json.loads(capsys.readouterr().out)["fits"]) == (0, {"ok": True, "waiting_on": []})


def test_status_fits_exits_75_naming_ram_when_ram_is_short(capsys):
    code = cli(["status", "--json", "--fits", "study", "--cpu", "4", "--ram", "4"], ram_free=6.0)
    fits = json.loads(capsys.readouterr().out)["fits"]
    assert (code, fits["ok"], "ram" in fits["waiting_on"]) == (75, False, True)


class Idle3060(FakeReaders):
    """The live repro: an idle RTX 3060 Ti 8 GB with 1.35 GB used by the desktop."""

    def gpu(self):
        return {"name": "NVIDIA GeForce RTX 3060 Ti", "vram_gb": 8.0, "vram_used_gb": 1.35, "util": 0}


def test_status_fits_a_default_render_on_an_idle_8_gb_card_with_1_35_gb_used(capsys):
    code = lg.main(["status", "--json", "--fits", "render"], readers=Idle3060(), cap=CAP, today=TODAY)
    assert (code, json.loads(capsys.readouterr().out)["fits"]) == (0, {"ok": True, "waiting_on": []})


def test_status_without_json_prints_the_waiting_reason(capsys):
    cli(["status", "--fits", "study", "--cpu", "4", "--ram", "4"], ram_free=6.0)
    assert "waiting on ram" in capsys.readouterr().out


def test_loadgate_off_grants_a_claim_without_recording_it(capsys, monkeypatch):
    monkeypatch.setenv("LOADGATE", "off")
    code = cli(["claim", "--class", "browser", "--try"], ram_free=0.0)
    assert (code, ledger.claims()) == (0, [])
