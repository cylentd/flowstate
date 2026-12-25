"""The primary machine's routing setting, compared with and copied to a worker host (#2139, #2126)."""
import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("routing_sync_cli", SCRIPTS / "flowstate.py")
flowstate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(flowstate)



def plans_file(taper):
    """A routing.json with a complete plans policy."""
    return json.dumps({"modes": {"plans": {"taper_percent": taper, "taper_jobs": [], "jobs": {}, "plans": {}}}}) + "\n"


PRIMARY, STALE, LATER = plans_file(15), plans_file(40), plans_file(25)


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
    assert (host / "routing.json.previous.1").read_text(encoding="utf-8") == STALE
    assert json.loads((host / "config.json").read_text(encoding="utf-8")) == dict(
        worker_routing_mode="plans", looks_url="x")


def test_copy_of_a_shared_default_sets_the_stale_file_aside(use, capsys):
    source = export(use, capsys, routing=None)
    host = use("worker")
    setting(host, "plans", STALE)
    assert flowstate.main(["routing-copy", source]) == 0
    assert not (host / "routing.json").exists()
    assert (host / "routing.json.previous.1").read_text(encoding="utf-8") == STALE


def test_a_second_copy_keeps_both_earlier_files(use, capsys):
    first = export(use, capsys)
    host = use("worker")
    setting(host, "plans", STALE)
    flowstate.main(["routing-copy", first])
    second = export(use, capsys, routing=LATER)
    use("worker")
    assert flowstate.main(["routing-copy", second]) == 0
    kept = [(host / f"routing.json.previous.{n}").read_text(encoding="utf-8") for n in (1, 2)]
    assert kept == [STALE, PRIMARY]


def ago(**span):
    return (datetime.now(timezone.utc) - timedelta(**span)).isoformat()


def stamped(path, exported):
    """Rewrite the export's time; None drops it."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    data.pop("exported", None)
    Path(path).write_text(json.dumps(data | ({"exported": exported} if exported else {})), encoding="utf-8")


@pytest.mark.parametrize("command", ["routing-diff", "routing-copy"])
@pytest.mark.parametrize("exported", [ago(hours=1, minutes=1), None, "yesterday", "2026-12-25T00:00:00"],
                         ids=["too-old", "none", "not-a-time", "no-zone"])
def test_an_old_or_unstamped_export_is_refused(use, capsys, command, exported):
    source = export(use, capsys)
    stamped(source, exported)
    host = use("worker")
    setting(host, "normal", STALE)
    assert flowstate.main([command, source]) == 2
    assert "run routing-export on the primary again" in capsys.readouterr().err
    assert (host / "routing.json").read_text(encoding="utf-8") == STALE


def test_an_export_under_an_hour_old_is_copied(use, capsys):
    source = export(use, capsys)
    stamped(source, ago(minutes=59))
    use("worker")
    assert flowstate.main(["routing-copy", source]) == 0


@pytest.mark.parametrize("routing", ['{"require_receipt": 1}', '{"require_receipt": 1.0}'])
def test_a_value_of_another_type_is_a_difference_and_is_replaced(use, capsys, routing):
    primary = '{"require_receipt": true}'
    source = export(use, capsys, routing=primary)
    host = use("worker")
    setting(host, "plans", routing)
    assert flowstate.main(["routing-diff", source]) == 1
    assert flowstate.main(["routing-copy", source]) == 0
    assert (host / "routing.json").read_text(encoding="utf-8") == primary


def test_another_key_order_is_a_difference(use, capsys):
    """Dispatch takes the first matching plan, so order can change the route."""
    source = export(use, capsys, routing='{"plans": {"a": 1, "b": 2}}')
    setting(use("worker"), "plans", '{"plans": {"b": 2, "a": 1}}')
    assert flowstate.main(["routing-diff", source]) == 1


@pytest.mark.parametrize("routing", [PRIMARY, None], ids=["file", "shared-default"])
def test_a_copy_that_cannot_save_the_mode_keeps_the_host_file(use, capsys, monkeypatch, routing):
    source = export(use, capsys, routing=routing)
    host = use("worker")
    setting(host, "budget", STALE)

    def refuse(mode):  # the real refusal is a locked config.json, which takes ten seconds to give up
        raise flowstate.Fail("cannot write Flowstate config", 1)
    monkeypatch.setattr(sys.modules["flowstate_core.routing_sync"], "set_mode", refuse)
    assert flowstate.main(["routing-copy", source]) == 1
    assert (host / "routing.json").read_text(encoding="utf-8") == STALE


def test_a_link_to_a_missing_file_is_not_the_shared_default(use, capsys, tmp_path):
    source = export(use, capsys, routing=None)
    host = use("worker")
    setting(host, "plans", None)
    (host / "routing.json").symlink_to(tmp_path / "gone.json")
    assert flowstate.main(["routing-diff", source]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_a_null_file_is_not_the_shared_default(use, capsys):
    source = export(use, capsys, routing=None)
    host = use("worker")
    setting(host, "plans", "null")
    assert flowstate.main(["routing-diff", source]) == 1
    assert flowstate.main(["routing-copy", source]) == 0
    assert not (host / "routing.json").exists()


@pytest.mark.parametrize("content", [
    "not json",
    '{"version": 1, "exported": "NOW", "worker_routing_mode": "fast", "routing_json": null}',
    '{"version": 1, "exported": "NOW", "worker_routing_mode": "plans", "routing_json": "[1]"}',
])
def test_copy_refuses_a_bad_export_and_writes_nothing(use, capsys, tmp_path, content):
    host = use("worker")
    setting(host, "normal", STALE)
    (tmp_path / "bad.json").write_text(content.replace("NOW", ago()), encoding="utf-8")
    assert flowstate.main(["routing-copy", str(tmp_path / "bad.json")]) == 2
    assert "is not a routing export" in capsys.readouterr().err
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
