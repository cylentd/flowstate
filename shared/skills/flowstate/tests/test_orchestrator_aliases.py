"""Backwards-compatibility tests for the Orchestrator / Coordinator rename (#1645)."""
import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
REPO_SCRIPTS = Path(__file__).resolve().parents[4] / "scripts"
for folder in (SCRIPTS, REPO_SCRIPTS):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import coordinator_idle_wake  # noqa: E402
import flowstate  # noqa: E402
import po_observe  # noqa: E402
from flowstate_core import answer_notify, write_guard  # noqa: E402


def _run(monkeypatch, tmp_path, argv, thread="orch1"):
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    monkeypatch.setenv("T3CODE_THREAD_ID", thread)
    return flowstate.main(argv)


def test_orchestrator_and_coordinator_cli_aliases(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, ["orchestrator", "--session", "Orchestrator t3:orch1"]) == 0
    assert _run(monkeypatch, tmp_path, [
        "launch", "--by", "t3:orch1", "--to", "t3:lead1", "--repo", "app", "--path", str(tmp_path), "--note", "go",
    ]) == 0
    capsys.readouterr()
    assert _run(monkeypatch, tmp_path, ["orchestrator-for", "--repo", "app"]) == 0
    assert capsys.readouterr().out.strip() == "orchestrator: t3:orch1"
    assert _run(monkeypatch, tmp_path, ["coordinator-for", "--repo", "app"]) == 0
    assert capsys.readouterr().out.strip() == "coordinator: t3:orch1"


def test_orchestrator_report_and_reports_aliases(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, ["orchestrator", "--session", "Orchestrator t3:orch1"]) == 0
    assert _run(monkeypatch, tmp_path, [
        "launch", "--by", "t3:orch1", "--to", "t3:lead1", "--repo", "app", "--path", str(tmp_path), "--note", "go",
    ]) == 0
    assert _run(monkeypatch, tmp_path, ["add", "--repo", "app", "--title", "demo"], thread="lead1") == 0
    assert _run(monkeypatch, tmp_path, ["orchestrator-report", "1", "--text", "checkpoint"], thread="lead1") == 0
    capsys.readouterr()
    assert _run(monkeypatch, tmp_path, ["orchestrator-reports"], thread="orch1") == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 1 and rows[0]["text"] == "checkpoint"


def test_rotate_orchestrator_alias_prepares_checkpoint(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, ["orchestrator", "--session", "Orchestrator t3:orch1"]) == 0
    capsys.readouterr()
    assert _run(monkeypatch, tmp_path, ["rotate-orchestrator", "prepare", "--summary", "handoff"]) == 0
    row = json.loads(capsys.readouterr().out)
    assert row["status"] == "prepared" and row["old"] == "t3:orch1"


def test_answer_via_orchestrator_skips_self_notify():
    item = {"id": 7, "repo": "app", "title": "q", "answer": "yes", "answered_via": "orchestrator"}
    assert answer_notify.notify_coordinator({"conductors": {}, "coordinators": {}}, item) is None
    assert "orchestrator" in flowstate.VIA and "coordinator" in flowstate.VIA


def test_write_guard_allows_orchestrator_read_commands():
    env = {"T3CODE_THREAD_ID": "thread:delegated-task:w1"}
    assert write_guard.refusal("orchestrator-for", env) is None
    assert write_guard.refusal("orchestrator-reports", env) is None
    assert write_guard.refusal("coordinator-for", env) is None
    assert write_guard.refusal("coordinator-reports", env) is None


@pytest.mark.parametrize("marker,expected", [
    ("Flowstate role: Orchestrator", "po"),
    ("Flowstate role: Coordinator", "po"),
    ("Flowstate role: Lead", "worker"),
])
def test_po_observe_recognizes_both_orchestrator_and_coordinator(marker, expected):
    line = json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": marker}]}})
    assert po_observe.summarise_session([line], [])["role"] == expected


def test_idle_wake_config_accepts_orchestrator_and_coordinator_keys(tmp_path):
    cfg = tmp_path / ".flowstate" / "config.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"orchestrator_wake_url": "https://example.test/orch"}), encoding="utf-8")
    assert coordinator_idle_wake.configured_webhook(tmp_path) == "https://example.test/orch"
    cfg.write_text(json.dumps({"coordinator_wake_url": "https://example.test/coord"}), encoding="utf-8")
    assert coordinator_idle_wake.configured_webhook(tmp_path) == "https://example.test/coord"
