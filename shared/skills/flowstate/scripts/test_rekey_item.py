"""`rekey --item N` moves one item to a key that already has items, so a legacy path-key item can be cleaned up."""
import importlib
import json
import sys
from pathlib import Path

import pytest

# Hook tests may hold `flowstate` as a namespace package, or import it as one later.
# Load scripts/flowstate.py under that name and keep the skill's subpackages on it.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import flowstate  # noqa: E402

if flowstate.__file__ is None:
    importlib.reload(flowstate)
flowstate.__path__ = [str(Path(__file__).resolve().parents[1])]
from test_taste_gate import env, run  # noqa: F401  (fixtures)

LEGACY = "C:/legacy/beta"


@pytest.fixture
def legacy(run, tmp_path):
    """Items 2 (legacy path key) and 3 (live key beta)."""
    for _ in range(2):
        assert run("add", "--repo", "beta", "--title", "Plan").returncode == 0
    path = tmp_path / "store" / "ledger.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["items"][1]["repo"] = LEGACY
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def ledger(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_item_moves_to_a_key_that_already_has_items(run, legacy):
    result = run("rekey", "--from", LEGACY, "--to", "beta", "--item", "2")

    assert result.returncode == 0, result.stderr
    assert [i["repo"] for i in ledger(legacy)["items"]] == ["alpha", "beta", "beta"]


def test_item_leaves_no_alias_and_no_other_item_changes(run, legacy):
    run("rekey", "--from", LEGACY, "--to", "beta", "--item", "2")

    assert "aliases" not in ledger(legacy)


def test_item_must_belong_to_the_from_key(run, legacy):
    result = run("rekey", "--from", "alpha", "--to", "beta", "--item", "2")

    assert result.returncode == 2 and "not under" in result.stderr
    assert ledger(legacy)["items"][1]["repo"] == LEGACY


def test_unknown_item_is_refused(run, legacy):
    result = run("rekey", "--from", LEGACY, "--to", "beta", "--item", "99")

    assert result.returncode == 2 and "no item with id 99" in result.stderr


def test_item_still_refuses_a_path_as_the_new_key(run, legacy):
    result = run("rekey", "--from", LEGACY, "--to", "C:/x", "--item", "2")

    assert result.returncode == 2 and "looks like a path" in result.stderr


def test_item_dry_run_changes_nothing(run, legacy):
    result = run("rekey", "--from", LEGACY, "--to", "beta", "--item", "2", "--dry-run")

    assert result.returncode == 0 and ledger(legacy)["items"][1]["repo"] == LEGACY


@pytest.fixture
def renewable_coordinator(monkeypatch, legacy):
    data = ledger(legacy)
    data["coordinators"] = {"t3:coord": {"seen": "2026-12-11T11:00:00Z"}}
    legacy.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("FLOWSTATE_DIR", str(legacy.parent))
    monkeypatch.setenv("T3CODE_THREAD_ID", "coord")
    monkeypatch.setattr(flowstate, "now", lambda: "2026-12-11T13:00:00Z")


def test_item_dry_run_never_takes_the_lock(monkeypatch, renewable_coordinator):
    def forbidden_lock():
        pytest.fail("dry run tried to take the ledger lock")

    monkeypatch.setattr(flowstate, "locked", forbidden_lock)
    assert flowstate.main(["rekey", "--from", LEGACY, "--to", "beta", "--item", "2", "--dry-run"]) == 0


@pytest.mark.parametrize("options", [("--path", "C:/new"), ("--skip-empty",)])
def test_item_rejects_key_wide_options(run, legacy, options):
    result = run("rekey", "--from", LEGACY, "--to", "beta", "--item", "2", *options)

    assert result.returncode == 2
    assert f"{options[0]} cannot be used with --item" in result.stderr
    assert ledger(legacy)["items"][1]["repo"] == LEGACY


@pytest.fixture
def terminal_run(run, env):
    env.pop("T3CODE_THREAD_ID", None)  # The user's terminal registers the fixture Lead.
    return run


def test_item_rekey_preserves_conductor_wake_and_inbox(terminal_run, legacy):
    assert terminal_run("hello", "--repo", "beta", "--session", "lead t3:beta", "--path", "C:/beta").returncode == 0
    conductor = ledger(legacy)["conductors"]
    records = {"wake/beta.task": b"wake task", "inbox/beta/reply.txt": b"inbox reply"}
    for name, payload in records.items():
        path = legacy.parent / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)

    result = terminal_run("rekey", "--from", "beta", "--to", "alpha", "--item", "3")

    assert result.returncode == 0, result.stderr
    assert ledger(legacy)["items"][2]["repo"] == "alpha"
    assert ledger(legacy)["conductors"] == conductor
    assert {p.relative_to(legacy.parent).as_posix(): p.read_bytes() for p in legacy.parent.rglob("*")
            if p.is_file() and p != legacy} == records
