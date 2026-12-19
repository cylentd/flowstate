"""#1849: lead-for and launch agree on liveness. A thread whose registration heartbeat is stale is
not live for lead-for, so launch --to the same thread must re-register it instead of refusing."""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
REPO_SCRIPTS = Path(__file__).resolve().parents[4] / "scripts"
for folder in (SCRIPTS, REPO_SCRIPTS):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import flowstate  # noqa: E402
from flowstate_core.conductor_registry import CONDUCTOR_STALE  # noqa: E402


def _run(monkeypatch, tmp_path, argv, thread="orch1"):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    monkeypatch.setenv("T3CODE_THREAD_ID", thread)
    return flowstate.main(argv)


def _launch(monkeypatch, tmp_path, to="t3:lead1"):
    return _run(monkeypatch, tmp_path, ["launch", "--by", "t3:orch1", "--to", to, "--repo", "app",
                                        "--path", str(tmp_path), "--note", "go"])


def _age_registration(tmp_path, scope="app"):
    ledger = next(tmp_path.rglob("ledger.json"))
    data = json.loads(ledger.read_text(encoding="utf-8"))
    old = datetime.now(timezone.utc) - timedelta(seconds=CONDUCTOR_STALE * 3)
    data["conductors"][scope]["seen"] = old.isoformat()
    ledger.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def stale_lead(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, ["orchestrator", "--session", "Orchestrator t3:orch1"]) == 0
    assert _launch(monkeypatch, tmp_path) == 0
    _age_registration(tmp_path)
    capsys.readouterr()
    return tmp_path


def test_stale_lead_is_not_live_for_lead_for(monkeypatch, stale_lead):
    assert _run(monkeypatch, stale_lead, ["lead-for", "--repo", "app"]) == 1


def test_launch_re_registers_the_stale_same_thread(monkeypatch, stale_lead, capsys):
    assert _launch(monkeypatch, stale_lead) == 0
    capsys.readouterr()
    assert _run(monkeypatch, stale_lead, ["lead-for", "--repo", "app"]) == 0
    assert capsys.readouterr().out.strip() == "t3:lead1"


def test_launch_still_refuses_a_live_registration_of_the_thread(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, ["orchestrator", "--session", "Orchestrator t3:orch1"]) == 0
    assert _launch(monkeypatch, tmp_path) == 0
    capsys.readouterr()
    assert _launch(monkeypatch, tmp_path) == 2
    assert "already a live registration" in capsys.readouterr().err


# --- #1991: staleness boundary and hijack guard -------------------------------------------------

from flowstate_core.conductor_registry import is_stale  # noqa: E402

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
MARGIN = 30  # seconds either side of the threshold; launch reads the real clock, so exact equality is unit-tested


@pytest.mark.parametrize("age,stale", [(CONDUCTOR_STALE - 1, False), (CONDUCTOR_STALE, False),
                                       (CONDUCTOR_STALE + 1, True)])
def test_is_stale_boundary(age, stale):
    seen = (NOW - timedelta(seconds=age)).isoformat()
    assert is_stale(seen, NOW) is stale


def _set_age(tmp_path, seconds, scope="app"):
    ledger = next(tmp_path.rglob("ledger.json"))
    data = json.loads(ledger.read_text(encoding="utf-8"))
    data["conductors"][scope]["seen"] = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()
    ledger.write_text(json.dumps(data), encoding="utf-8")


def _registered_session(tmp_path, scope="app"):
    ledger = next(tmp_path.rglob("ledger.json"))
    return json.loads(ledger.read_text(encoding="utf-8"))["conductors"][scope]["session"]


@pytest.fixture
def live_lead(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, ["orchestrator", "--session", "Orchestrator t3:orch1"]) == 0
    assert _launch(monkeypatch, tmp_path) == 0
    capsys.readouterr()
    return tmp_path


def test_launch_refuses_same_thread_just_inside_the_threshold(monkeypatch, live_lead, capsys):
    _set_age(live_lead, CONDUCTOR_STALE - MARGIN)
    assert _launch(monkeypatch, live_lead) == 2
    assert "already a live registration" in capsys.readouterr().err


def test_launch_re_registers_same_thread_just_past_the_threshold(monkeypatch, live_lead):
    _set_age(live_lead, CONDUCTOR_STALE + MARGIN)
    assert _launch(monkeypatch, live_lead) == 0


def test_launch_refuses_another_thread_taking_a_live_scope(monkeypatch, live_lead, capsys):
    assert _launch(monkeypatch, live_lead, to="t3:lead2") == 2
    assert "has a live registration" in capsys.readouterr().err
    assert _registered_session(live_lead) == "t3:lead1"


def test_launch_refuses_another_thread_just_inside_the_threshold(monkeypatch, live_lead):
    _set_age(live_lead, CONDUCTOR_STALE - MARGIN)
    assert _launch(monkeypatch, live_lead, to="t3:lead2") == 2
    assert _registered_session(live_lead) == "t3:lead1"


def test_launch_replaces_a_stale_scope_only_with_the_named_thread(monkeypatch, live_lead):
    _set_age(live_lead, CONDUCTOR_STALE + MARGIN)
    assert _launch(monkeypatch, live_lead, to="t3:lead2") == 0
    assert _registered_session(live_lead) == "t3:lead2"


# --- #1992: a thread may hold several scope keys ------------------------------------------------

def test_launch_onto_a_second_scope_keeps_the_stale_first_key(monkeypatch, stale_lead):
    other = stale_lead / "other"
    other.mkdir()
    argv = ["launch", "--by", "t3:orch1", "--to", "t3:lead1", "--repo", "other", "--path", str(other),
            "--note", "go"]
    assert _run(monkeypatch, stale_lead, argv) == 0
    assert _registered_session(stale_lead, "app") == "t3:lead1"
    assert _registered_session(stale_lead, "other") == "t3:lead1"
