"""Captures that moved out of git into ~/.agent-land/captures/<project>/<repo-relative path>.

Run: python -m pytest scripts/test_looks_store.py
Screenshots are no longer committed (Owner, 2026-11-20), so once a worktree is removed its captures
live only in the store. A ledger path into a removed worktree must still find them there.
"""
import json
import os
import sys
from datetime import datetime, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import looks_api  # noqa: E402

NOW = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)
PNG = b"\x89PNG\r\n\x1a\nfake"


def item(item_id, **over):
    base = {"id": item_id, "repo": "demo-app", "title": f"t{item_id}", "state": "needs-david", "owner": "",
            "branch": "", "started": "2026-11-20T01:00:00Z", "updated": "2026-11-20T10:00:00Z", "note": "",
            "from": "", "pair": "", "question": f"q{item_id}", "answer": "", "answered_via": "", "answered_at": ""}
    base.update(over)
    return base


@pytest.fixture()
def home(tmp_path, monkeypatch):
    (tmp_path / "Projects" / "demo-app").mkdir(parents=True)
    (tmp_path / "Github").mkdir()
    (tmp_path / "ledger").mkdir()
    monkeypatch.setenv("AGENT_CONDUCTOR_DIR", str(tmp_path / "ledger"))
    monkeypatch.setattr(looks_api, "HOME_DIR", str(tmp_path))
    return tmp_path


def put(home, items):
    (home / "ledger" / "ledger.json").write_text(json.dumps({"items": items, "conductors": {}}), encoding="utf-8")


def store_pngs(home, rel, names):
    folder = home / ".agent-land" / "captures" / "demo-app" / rel
    folder.mkdir(parents=True)
    for n in names:
        (folder / n).write_bytes(PNG)


def names(home):
    return [c["name"] for c in looks_api.build_payload(NOW)["open"][0]["captures"]]


@pytest.mark.parametrize("gone", [
    ".t3/worktrees/demo-app/t3-0b725d70/docs/testing/ui/first-steps",
    "Projects/demo-app/.claude/worktrees/valley-x/docs/testing/ui/first-steps",
    "Projects/demo-app/docs/testing/ui/first-steps",
])
def test_a_declared_capture_in_a_removed_worktree_is_found_in_the_store(home, gone):
    store_pngs(home, "docs/testing/ui/first-steps", ["390-walk.png"])
    put(home, [item(1, captures=[str(home / gone)])])
    assert names(home) == ["390-walk.png"]


def test_a_note_path_with_no_worktree_left_is_found_in_the_store(home):
    store_pngs(home, "docs/testing/ui/holo", ["phone.png"])
    put(home, [item(1, note="Worktree t3-17715580 (removed). See docs/testing/ui/holo.")])
    assert names(home) == ["phone.png"]


def test_a_live_worktree_capture_wins_over_the_store(home):
    wt = home / ".t3" / "worktrees" / "demo-app" / "t3-aaaaaaaa" / "docs" / "testing" / "ui" / "c"
    wt.mkdir(parents=True)
    (wt / "live.png").write_bytes(PNG)
    store_pngs(home, "docs/testing/ui/c", ["old.png"])
    put(home, [item(1, captures=[str(wt)])])
    assert names(home) == ["live.png"]


def test_a_store_path_given_directly_works(home):
    store_pngs(home, "docs/testing/ui/d", ["a.png"])
    put(home, [item(1, captures=[str(home / ".agent-land" / "captures" / "demo-app" / "docs" / "testing" / "ui" / "d")])])
    assert names(home) == ["a.png"]


@pytest.mark.parametrize("rel", [
    "../../../outside/x.png",          # climbs out of the store
    "docs/../../secret.png",
    "D:/w/x.png",                      # a drive part would make os.path.join drop the store
    "docs//x.png",                     # an empty part
    "./x.png",
])
def test_store_rel_refuses_a_part_that_could_leave_the_store(rel):
    assert looks_api.store_rel(f"C:/Users/D/.t3/worktrees/demo-app/t3-00000000/{rel}", None) is None
    assert looks_api.store_rel(f"C:/Users/D/Projects/demo-app/{rel}", "C:/Users/D/Projects/demo-app") is None


@pytest.mark.parametrize("path, root, expected", [
    ("C:\\Users\\D\\.t3\\worktrees\\demo-app\\t3-0b725d70\\docs\\testing\\ui\\a", None, ["docs", "testing", "ui", "a"]),
    ("C:/Users/D/Projects/demo-app/.Claude/Worktrees/x/docs/a.png", None, ["docs", "a.png"]),   # Windows case
    ("c:/users/d/projects/demo-app/docs/a.png", "C:/Users/D/Projects/demo-app", ["docs", "a.png"]),
    ("C:/elsewhere/docs/a.png", "C:/Users/D/Projects/demo-app", None),
])
def test_store_rel_takes_the_part_after_a_worktree_or_the_repo_root(path, root, expected):
    assert looks_api.store_rel(path, root) == expected


def test_a_hostile_declared_path_with_a_real_file_at_its_target_is_not_served(home):
    # The raw path (~/.t3/worktrees/outside/x.png) does not exist, so the store mapping runs. Mapped
    # without the guard it climbs from the store to ~/.agent-land/outside/x.png, where a png really sits.
    target = home / ".agent-land" / "outside"
    target.mkdir(parents=True)
    (target / "x.png").write_bytes(PNG)
    gone = home / ".t3" / "worktrees" / "demo-app" / "t3-00000000"
    put(home, [item(1, captures=[str(gone) + "/../../outside/x.png"])])
    assert looks_api.build_payload(NOW)["open"][0]["captures"] == []
