import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

CLI = Path(__file__).resolve().parent / "flowstate.py"
sys.path.insert(0, str(CLI.parent))
from flowstate_core.aliases import move_store_files  # noqa: E402
from flowstate_core.conductor_registry import Fail  # noqa: E402
OLD, NEW = "agent-config", "flowstate"


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "store"
    path.mkdir()
    return path


@pytest.fixture
def run(tmp_path, store):
    env = dict(os.environ, HOME=str(tmp_path), USERPROFILE=str(tmp_path), FLOWSTATE_DIR=str(store))
    for key in ("AGENT_CONDUCTOR_DIR", "PYTHONPATH", "T3CODE_THREAD_ID"):
        env.pop(key, None)

    def call(*args, ok=True):
        result = subprocess.run([sys.executable, str(CLI), *args], cwd=tmp_path, env=env,
                                capture_output=True, text=True, encoding="utf-8")
        assert (result.returncode == 0) == ok, result.stderr
        return result

    return call


@pytest.fixture
def seeded(run, store):
    run("add", "--repo", OLD, "--title", "one")
    run("add", "--repo", "other", "--title", "two", "--from", OLD)
    run("hello", "--repo", OLD, "--session", "lead t3:abc", "--path", "C:/old")
    (store / "wake").mkdir()
    (store / "wake" / f"{OLD}.url").write_text("u", encoding="utf-8")
    (store / "wake" / f"{OLD}.thread").write_text("t", encoding="utf-8")
    (store / "inbox" / OLD).mkdir(parents=True)
    (store / "inbox" / OLD / "a.png").write_text("img", encoding="utf-8")


def ledger_hash(store):
    return hashlib.sha256((store / "ledger.json").read_bytes()).hexdigest()


def rekey(run, *extra, src=OLD, dst=NEW, ok=True):
    return run("rekey", "--from", src, "--to", dst, *extra, ok=ok)


def test_brief_by_old_and_new_key_lists_same_ids(run, seeded):
    rekey(run, "--path", "C:/new")
    assert run("brief", "--repo", OLD).stdout == run("brief", "--repo", NEW).stdout
    assert "#1 [queued] one" in run("brief", "--repo", OLD).stdout


def test_list_by_old_key_returns_items_rewritten_to_new_key(run, seeded):
    rekey(run)
    rows = json.loads(run("list", "--repo", OLD, "--json").stdout)
    assert [(r["id"], r["repo"]) for r in rows] == [(1, NEW)]
    assert json.loads(run("list", "--json").stdout)[1]["from"] == NEW


def test_hello_with_old_key_writes_under_new_key(run, seeded):
    rekey(run)
    run("hello", "--repo", OLD, "--session", "lead t3:abc")
    rows = json.loads(run("who", "--json").stdout)
    assert [r["repo"] for r in rows] == [NEW]


def test_add_with_old_key_stores_new_key(run, seeded):
    rekey(run)
    run("add", "--repo", OLD, "--title", "three")
    assert [r["repo"] for r in json.loads(run("list", "--repo", NEW, "--json").stdout)] == [NEW, NEW]


def test_dry_run_prints_counts_and_leaves_ledger_unchanged(run, store, seeded):
    before = ledger_hash(store)
    out = rekey(run, "--dry-run").stdout
    assert ledger_hash(store) == before
    assert (store / "wake" / f"{OLD}.url").exists()
    assert out.splitlines() == ["items 2", "conductors 1", "wake 2", "inbox 1"]


def test_rekey_moves_wake_task_id_to_new_key(run, store, seeded):
    previous = store / "wake" / f"{OLD}.task"
    previous.write_text("scheduled-task:example", encoding="utf-8")
    rekey(run)
    assert (store / "wake" / f"{NEW}.task").read_text(encoding="utf-8") == "scheduled-task:example"
    assert not previous.exists()


def test_rekey_moves_wake_inbox_and_path(run, store, seeded):
    rekey(run, "--path", "C:/new")
    assert (store / "wake" / f"{NEW}.url").read_text(encoding="utf-8") == "u"
    assert (store / "wake" / f"{NEW}.thread").exists()
    assert (store / "inbox" / NEW / "a.png").exists()
    assert not (store / "inbox" / OLD).exists()
    assert json.loads(run("who", "--json").stdout)[0]["path"] == "C:/new"


def test_reverse_rekey_restores_original_ledger(run, store, seeded):
    before = json.loads((store / "ledger.json").read_text(encoding="utf-8"))
    rekey(run, "--path", "C:/new")
    rekey(run, "--path", "C:/old", src=NEW, dst=OLD)
    after = json.loads((store / "ledger.json").read_text(encoding="utf-8"))
    assert {k: after[k] for k in ("items", "conductors")} == {k: before[k] for k in ("items", "conductors")}
    assert after.get("aliases", {}) == {}
    assert (store / "wake" / f"{OLD}.url").exists()
    assert (store / "inbox" / OLD / "a.png").exists()


def test_skip_empty_leaves_ledger_unchanged_when_source_key_is_unused(run, store, seeded):
    rekey(run)
    before = ledger_hash(store)
    out = rekey(run, "--skip-empty").stdout
    assert ledger_hash(store) == before
    assert out.splitlines() == ["items 0", "conductors 0", "wake 0", "inbox 0"]


def test_skip_empty_still_rekeys_a_used_source_key(run, store, seeded):
    out = rekey(run, "--skip-empty").stdout
    assert out.splitlines() == ["items 2", "conductors 1", "wake 2", "inbox 1"]
    assert [r["repo"] for r in json.loads(run("list", "--repo", NEW, "--json").stdout)] == [NEW]


def test_skip_empty_rekeys_a_source_referenced_only_by_an_alias(run, store):
    ledger = store / "ledger.json"
    ledger.write_text(json.dumps({"items": [], "conductors": {}, "aliases": {"legacy": OLD}}),
                      encoding="utf-8")
    rekey(run, "--skip-empty")
    assert json.loads(ledger.read_text(encoding="utf-8"))["aliases"] == {"legacy": NEW, OLD: NEW}


def test_skip_empty_rekeys_a_source_referenced_only_by_a_settled_registration(run, store):
    ledger = store / "ledger.json"
    ledger.write_text(json.dumps({"settled": {"t3:x": {"scope": OLD}}}), encoding="utf-8")
    rekey(run, "--skip-empty")
    assert json.loads(ledger.read_text(encoding="utf-8"))["settled"]["t3:x"]["scope"] == NEW


def test_skip_empty_rekeys_a_source_with_only_landed_and_dropped_items(run, store):
    # Guard against _counts filtering items by state.
    run("add", "--repo", OLD, "--title", "landed item")
    run("add", "--repo", OLD, "--title", "dropped item")
    ledger = store / "ledger.json"
    data = json.loads(ledger.read_text(encoding="utf-8"))
    data["items"][0]["state"] = "landed"
    data["items"][1]["state"] = "dropped"
    ledger.write_text(json.dumps(data), encoding="utf-8")
    rekey(run, "--skip-empty")
    items = json.loads(ledger.read_text(encoding="utf-8"))["items"]
    assert [(item["repo"], item["state"]) for item in items] == [(NEW, "landed"), (NEW, "dropped")]


def test_dry_run_on_a_missing_store_creates_nothing(run, store):
    shutil.rmtree(store)
    out = rekey(run, "--dry-run").stdout
    assert out.splitlines() == ["items 0", "conductors 0", "wake 0", "inbox 0"]
    assert not store.exists()


def test_dry_run_on_an_existing_store_adds_no_lock_and_changes_no_file(run, store, seeded):
    before = sorted((str(p.relative_to(store)), p.stat().st_mtime_ns) for p in store.rglob("*"))
    rekey(run, "--dry-run")
    assert sorted((str(p.relative_to(store)), p.stat().st_mtime_ns) for p in store.rglob("*")) == before


def test_rekey_moves_settled_scope_and_reverse_restores_it(run, store, seeded):
    ledger = json.loads((store / "ledger.json").read_text(encoding="utf-8"))
    ledger["settled"] = {"t3:gone": {"session": "t3:gone", "scope": OLD}}
    (store / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    rekey(run)
    assert json.loads((store / "ledger.json").read_text(encoding="utf-8"))["settled"]["t3:gone"]["scope"] == NEW
    rekey(run, src=NEW, dst=OLD)
    assert json.loads((store / "ledger.json").read_text(encoding="utf-8"))["settled"]["t3:gone"]["scope"] == OLD


def test_rerun_finishes_file_moves_left_after_the_ledger_was_saved(run, store, seeded):
    rekey(run)
    (store / "wake" / f"{NEW}.url").rename(store / "wake" / f"{OLD}.url")  # a move that never happened
    (store / "inbox" / NEW).rename(store / "inbox" / OLD)
    assert rekey(run).stdout.splitlines() == ["items 0", "conductors 0", "wake 1", "inbox 1"]
    assert (store / "wake" / f"{NEW}.url").read_text(encoding="utf-8") == "u"
    assert (store / "inbox" / NEW / "a.png").exists()
    assert not (store / "wake" / f"{OLD}.url").exists()


def test_failed_file_move_is_reported_after_the_ledger_is_saved(store):
    (store / "wake").mkdir()
    (store / "wake" / f"{OLD}.url").write_text("u", encoding="utf-8")
    (store / "wake" / f"{NEW}.url").write_text("blocker", encoding="utf-8")
    with pytest.raises(Fail, match="re-run the same rekey command"):
        move_store_files(store, OLD, NEW)
    assert (store / "wake" / f"{OLD}.url").read_text(encoding="utf-8") == "u"


def test_rekey_refuses_when_new_key_has_items(run, seeded):
    run("add", "--repo", NEW, "--title", "mine")
    result = rekey(run, ok=False)
    assert f"{NEW} already has" in result.stderr


def test_session_start_hook_resolves_old_env_key_to_new_key(tmp_path, store):
    entry = {"session": "s", "seen": "2026-11-26T00:00:00Z", "path": str(tmp_path / "proj")}
    ledger = {"items": [], "aliases": {OLD: NEW}, "conductors": {NEW: entry}}
    (store / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    env = dict(os.environ, FLOWSTATE_DIR=str(store), CLAUDE_CONDUCTOR=OLD,
               CONDUCTOR_LEDGER_CMD=str(tmp_path / "none.py"), CONDUCTOR_GITHUB_DIR=str(tmp_path / "gh"))
    env.pop("CLAUDE_CONDUCTOR_PATH", None)
    hook = CLI.parents[1] / "hooks" / "conductor_context.py"
    out = subprocess.run([sys.executable, str(hook)], input="{}", capture_output=True, text=True,
                         encoding="utf-8", env=env, cwd=tmp_path).stdout
    assert f"You are the {NEW} conductor" in out
    assert f"Repo path: {tmp_path / 'proj'}" in out
