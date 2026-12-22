"""Fable grant and attempt CLI contracts with an owned ledger and clock."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from flowstate_core import attempt_receipts  # noqa: E402

SPEC = importlib.util.spec_from_file_location("fable_test_cli", Path(sys.path[0]) / "flowstate.py")
flowstate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(flowstate)

STAMP = "2026-12-16T19:00:00Z"
MODEL = "claude-fable-5-2"
TARGET = ("--provider", "claude", "--model", MODEL)
ATTEMPT = "design-fixture"
ITEM = "17"
REVISION = "00c0ffee" * 5


@pytest.fixture
def fixed_clock(monkeypatch):
    monkeypatch.setattr(flowstate, "now", lambda: STAMP)
    monkeypatch.setattr(attempt_receipts, "now", lambda: STAMP)


@pytest.fixture
def sandbox(tmp_path, monkeypatch, fixed_clock):
    for key in ("HOME", "USERPROFILE", "FLOWSTATE_DIR"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setenv("T3CODE_THREAD_ID", "fixture-orchestrator")
    monkeypatch.setattr(attempt_receipts, "snapshot", lambda checkout, scope: dict(
        repo=checkout, tree=checkout, revision=REVISION, scope=scope))
    write_ledger(tmp_path)
    return tmp_path


def write_ledger(folder, **overrides):
    data = dict(items=[dict(id=17, repo="flowstate"), dict(id=18, repo="flowstate")], conductors={},
                coordinators={"t3:fixture-orchestrator": dict(root="--david"[2:], seen=STAMP)})
    (folder / "ledger.json").write_text(json.dumps(dict(data, **overrides)), encoding="utf-8")


def grant(attempt=ATTEMPT, item=ITEM, target=TARGET):
    return flowstate.main(["fable-grant", item, attempt, *target])


def start(folder, mode="normal", *, item=None, task=ITEM, attempt=ATTEMPT, kind="design", target=TARGET, flags=()):
    config = folder / ".flowstate/config.json"
    config.parent.mkdir(exist_ok=True)
    config.write_text(json.dumps(dict(worker_routing_mode=mode)), encoding="utf-8")
    brief = folder / "brief.md"
    brief.write_text(f"Worker attempt: {attempt}\n## Impact & Test Plan\n"
                     "Look: <https://example.invalid/looks/flowstate>\n", encoding="utf-8")
    selection = ["--item", item] if item is not None else []
    return flowstate.main(["attempt-start", attempt, "--task", task, "--stage", kind, "--scope", "flowstate",
                           "--checkout", str(folder), "--isolated", "--brief", str(brief),
                           *target, *selection, *flags])


@pytest.mark.parametrize("mode", ["normal", "reserve", "budget"])
@pytest.mark.parametrize("kind", ["design", "build", "review", "other"])
def test_approval_flag_cannot_start_fable_without_grant(sandbox, capsys, mode, kind):
    assert start(sandbox, mode, kind=kind, flags=("--fable-approved",)) == 2
    assert "Fable grant" in capsys.readouterr().err


@pytest.mark.parametrize("mode", ["normal", "reserve", "budget"])
def test_registered_orchestrator_can_grant_an_exact_attempt(sandbox, mode):
    assert grant() == 0
    assert start(sandbox, mode, task="named-task", item=ITEM) == 0


@pytest.mark.parametrize("caller,overrides", [
    ("unknown", {}),
    ("", {}),
    ("thread:delegated-task:fixture", {
        "coordinators": {"t3:thread:delegated-task:fixture": dict(root="--david"[2:], seen=STAMP)}}),
    ("fixture-orchestrator", {"conductors": {"flowstate": {"session": "t3:fixture-orchestrator"}}}),
    ("fixture-orchestrator", {"settled": {"t3:fixture-orchestrator": {"thread_settled": STAMP}}}),
    ("fixture-orchestrator", {"coordinators": {
        "t3:fixture-orchestrator": dict(root="--david"[2:], seen="2026-12-01T19:00:00Z")}}),
])
def test_only_live_orchestrator_can_write_grant(sandbox, monkeypatch, caller, overrides):
    monkeypatch.setenv("T3CODE_THREAD_ID", caller)
    write_ledger(sandbox, **overrides)
    before = (sandbox / "ledger.json").read_bytes()

    assert grant() == 2
    assert (sandbox / "ledger.json").read_bytes() == before


@pytest.mark.parametrize("attempt,item,target", [
    ("attempt with spaces", ITEM, TARGET), (ATTEMPT, "19", TARGET),
    (ATTEMPT, ITEM, ("--provider", "codex", "--model", MODEL)),
    (ATTEMPT, ITEM, ("--provider", "claude", "--model", MODEL.upper())),
])
def test_invalid_grant_does_not_write(sandbox, attempt, item, target):
    before = (sandbox / "ledger.json").read_bytes()

    assert grant(attempt, item, target) == 2
    assert (sandbox / "ledger.json").read_bytes() == before


@pytest.mark.parametrize("kwargs", [
    {"task": "named-task"}, {"item": "18"}, {"attempt": "another-attempt"},
    {"target": ("--provider", "Claude", "--model", MODEL)},
    {"target": ("--provider", "claudeAgent", "--model", MODEL)},
    {"target": ("--provider", "claude", "--model", f" {MODEL}")},
    {"target": ("--provider", "claude", "--model", MODEL.upper())},
    {"target": ("--provider", "claude", "--model", "fable")},
    {"target": ("--provider", "claude", "--model", "claude-sonnet-5-5")},
])
def test_mismatched_start_leaves_grant_available(sandbox, kwargs):
    assert grant() == 0

    assert start(sandbox, **kwargs) == 2
    assert start(sandbox) == 0


def test_same_grant_cannot_be_reissued_after_use(sandbox):
    assert grant() == 0
    assert start(sandbox) == 0
    assert flowstate.main(["attempt-close", ATTEMPT, "failed"]) == 0

    assert grant() == 2


def test_normal_allows_fresh_grant_for_same_item_and_task(sandbox):
    assert grant() == 0
    assert start(sandbox) == 0
    assert flowstate.main(["attempt-close", ATTEMPT, "failed"]) == 0
    assert grant("fresh-attempt") == 0

    assert start(sandbox, attempt="fresh-attempt") == 0


def test_reserve_keeps_one_per_task_even_with_a_second_grant(sandbox, capsys):
    assert grant() == 0
    assert start(sandbox, "reserve") == 0
    assert flowstate.main(["attempt-close", ATTEMPT, "failed"]) == 0
    assert grant("fresh-attempt") == 0

    assert start(sandbox, "reserve", attempt="fresh-attempt") == 2
    assert "Fable attempt already recorded" in capsys.readouterr().err


def test_legacy_receipt_cannot_be_claimed(sandbox, capsys, monkeypatch):
    row = dict(provider="claude", model=MODEL, kind="design", worker_routing_mode="reserve",
               outcome="open", started=STAMP, fable_approved=True)
    write_ledger(sandbox, attempts={ATTEMPT: row})
    with monkeypatch.context() as terminal:
        terminal.delenv("T3CODE_THREAD_ID")
        assert flowstate.main(["routing-set", "reserve"]) == 0

    assert flowstate.main(["attempt-claim-fable", ATTEMPT]) == 2
    assert "Fable grant" in capsys.readouterr().err
