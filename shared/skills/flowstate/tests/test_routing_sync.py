"""The primary machine's routing setting, compared with and copied to a worker host (#2139, #2126)."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("routing_sync_cli", SCRIPTS / "flowstate.py")
flowstate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(flowstate)

PRIMARY = '{"modes": {"plans": {"taper_percent": 15}}}\n'
STALE = '{"modes": {"plans": {"taper_percent": 40}}}\n'


@pytest.fixture
def use(tmp_path, monkeypatch):
    """use(name) switches to that machine's home and returns its .flowstate folder."""
    monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)

    def switch(name):
        for key, folder in (("HOME", name), ("USERPROFILE", name), ("FLOWSTATE_DIR", "store")):
            monkeypatch.setenv(key, str(tmp_path / folder))
        (tmp_path / name / ".flowstate").mkdir(parents=True, exist_ok=True)
        return tmp_path / name / ".flowstate"
    return switch


def setting(folder, mode, routing):
    (folder / "config.json").write_text(json.dumps(dict(worker_routing_mode=mode, looks_url="x")), encoding="utf-8")
    if routing is not None:
        (folder / "routing.json").write_text(routing, encoding="utf-8")


def export(use, capsys, mode="plans", routing=PRIMARY):
    folder = use("primary")
    setting(folder, mode, routing)
    capsys.readouterr()
    assert flowstate.main(["routing-export"]) == 0
    path = folder / "export.json"
    path.write_text(capsys.readouterr().out, encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("mode, routing, line", [
    ("normal", PRIMARY, "worker_routing_mode differs"),
    ("plans", STALE, "routing.json differs"),
    ("plans", None, "routing.json differs"),
])
def test_diff_names_what_differs_and_writes_nothing(use, capsys, mode, routing, line):
    source = export(use, capsys)
    host = use("worker")
    setting(host, mode, routing)
    before = {path.name: path.read_bytes() for path in host.iterdir()}
    assert flowstate.main(["routing-diff", source]) == 1
    assert line in capsys.readouterr().out
    assert {path.name: path.read_bytes() for path in host.iterdir()} == before


def test_diff_ignores_formatting(use, capsys):
    source = export(use, capsys)
    setting(use("worker"), "plans", json.dumps(json.loads(PRIMARY), indent=4))
    assert flowstate.main(["routing-diff", source]) == 0


def test_copy_makes_the_host_match_and_keeps_its_other_config(use, capsys):
    source = export(use, capsys)
    host = use("worker")
    setting(host, "normal", STALE)
    assert flowstate.main(["routing-copy", source]) == 0
    assert (host / "routing.json").read_text(encoding="utf-8") == PRIMARY
    assert (host / "routing.json.previous").read_text(encoding="utf-8") == STALE
    assert json.loads((host / "config.json").read_text(encoding="utf-8")) == dict(
        worker_routing_mode="plans", looks_url="x")


def test_copy_of_a_shared_default_sets_the_stale_file_aside(use, capsys):
    source = export(use, capsys, routing=None)
    host = use("worker")
    setting(host, "plans", STALE)
    assert flowstate.main(["routing-copy", source]) == 0
    assert not (host / "routing.json").exists()
    assert (host / "routing.json.previous").read_text(encoding="utf-8") == STALE


@pytest.mark.parametrize("content", [
    "not json",
    '{"version": 1, "worker_routing_mode": "fast", "routing_json": null}',
    '{"version": 1, "worker_routing_mode": "plans", "routing_json": "[1]"}',
])
def test_copy_refuses_a_bad_export_and_writes_nothing(use, tmp_path, content):
    host = use("worker")
    setting(host, "normal", STALE)
    (tmp_path / "bad.json").write_text(content, encoding="utf-8")
    assert flowstate.main(["routing-copy", str(tmp_path / "bad.json")]) == 2
    assert (host / "routing.json").read_text(encoding="utf-8") == STALE


def test_delegated_worker_may_compare_but_not_copy(use, capsys, monkeypatch):
    source = export(use, capsys)
    host = use("worker")
    setting(host, "normal", STALE)
    monkeypatch.setenv("T3CODE_THREAD_ID", "thread:delegated-task:1")
    monkeypatch.delenv("FLOWSTATE_DIR")
    assert flowstate.main(["routing-diff", source]) == 1
    assert flowstate.main(["routing-copy", source]) != 0
    assert (host / "routing.json").read_text(encoding="utf-8") == STALE
