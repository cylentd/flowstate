"""A rotation or launch that leaves a wake bound to the old thread says so (#2116)."""
import json
import sys

import pytest
from _fresh_helpers import FLOWSTATE
from datetime import datetime, timezone

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate import main  # noqa: E402
from flowstate_core import wake_binding  # noqa: E402
from flowstate_core.conductor_registry import ROOT_MARK  # noqa: E402


@pytest.fixture()
def store(tmp_path, monkeypatch):
    (tmp_path / "wake").mkdir()
    (tmp_path / "home" / ".flowstate").mkdir(parents=True)
    monkeypatch.setenv("FLOWSTATE_DIR", str(tmp_path))
    return tmp_path


def configure(store, config):
    (store / "home" / ".flowstate" / "config.json").write_text(json.dumps(config), encoding="utf-8")


def bind(store, key, thread):
    (store / "wake" / f"{key}.thread").write_text(thread + "\n", encoding="utf-8")


@pytest.mark.parametrize("key, token, expected_key", [
    ("demo", "t3:new", "demo"),
    (wake_binding.orchestrator_key("t3:mcp:new"), "t3:mcp:new", "orchestrator-mcp-new"),
])
def test_a_wake_bound_elsewhere_is_reported_with_the_key_to_rebind(store, key, token, expected_key):
    configure(store, {"looks_url": "https://example.test/looks/"})
    bind(store, expected_key, "old")

    lines = wake_binding.lines(key, token, store / "home")

    assert lines == [f"wake not bound: an answer on the page will not start a turn in {token}; rebind wake key "
                     f"{expected_key} from that thread (adapters/t3-wake.md)"]


def test_a_wake_bound_to_the_thread_prints_nothing(store):
    configure(store, {"looks_url": "https://example.test/looks/"})
    bind(store, "demo", "new")

    assert wake_binding.lines("demo", "t3:new", store / "home") == []


def test_a_machine_without_the_page_prints_nothing(store):
    configure(store, {})

    assert wake_binding.lines("demo", "t3:new", store / "home") == []


@pytest.mark.parametrize("argv, successor", [
    (("handoff", "--from", "t3:old", "--to", "t3:new", "--scope", "demo", "--note", "rotate"), "t3:new"),
    (("launch", "--by", "t3:orc", "--to", "t3:new", "--repo", "demo", "--replace", "--note", "brief"), "t3:new"),
    (("orchestrator", "--session", "t3:orc"), "t3:orc"),
])
def test_a_command_that_moves_a_lead_or_orchestrator_names_the_wake_to_rebind(store, monkeypatch, capsys, argv, successor):
    configure(store, {"looks_url": "https://example.test/looks/"})
    monkeypatch.setenv("HOME", str(store / "home"))
    monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)
    seen = datetime.now(timezone.utc).isoformat()
    ledger = {"coordinators": {"t3:orc": {"session": "t3:orc", "seen": seen, "root": ROOT_MARK}},
              "conductors": {"demo": {"session": "t3:old", "seen": seen, "path": str(store)}}, "items": []}
    (store / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")

    main(list(argv))

    out = capsys.readouterr()
    assert f"wake not bound: an answer on the page will not start a turn in {successor}" in out.out + out.err
