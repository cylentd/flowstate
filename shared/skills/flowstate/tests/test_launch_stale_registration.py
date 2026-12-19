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
