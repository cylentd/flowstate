"""Tests for capture_viewport and the desktop-first cap: the look page hides desktop captures by default.

Run: python -m pytest scripts/test_looks_viewport.py
"""
import json
import os
import sys
from datetime import datetime, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import looks_api  # noqa: E402
from looks_text import capture_viewport, keep_within_cap  # noqa: E402

NOW = datetime(2026, 11, 19, 12, 0, 0, tzinfo=timezone.utc)
PNG = b"\x89PNG\r\n\x1a\nfake"


@pytest.mark.parametrize("name, expected", [
    ("after-step1-walk-desktop.png", "desktop"),
    ("1500-drawer-open.png", "desktop"),
    ("390-long-name.png", "phone"),
    ("before-tutorial-landscape.png", "landscape"),
    ("cherry-close-round4.png", "phone"),
    ("IMG_0001.png", "phone"),
    ("1500-phone.png", "desktop"),
    ("WIDE.PNG", "desktop"),
    ("844-landscape.png", "landscape"),
    ("mobile_menu.jpg", "phone"),
])
def test_capture_viewport_reads_the_file_name(name, expected):
    assert capture_viewport(name) == expected


def test_keep_within_cap_drops_desktop_first_and_keeps_order():
    names = [f"{n:02d}-{kind}.png" for n in range(10) for kind in ("phone", "landscape", "desktop")]
    kept = keep_within_cap(names, 24)
    assert len(kept) == 24
    assert [n for n in names if capture_viewport(n) != "desktop"] == [n for n in kept if capture_viewport(n) != "desktop"]
    assert kept == [n for n in names if n in kept]


def test_keep_within_cap_truncates_when_too_many_remain():
    names = [f"{n:02d}-phone.png" for n in range(30)]
    assert keep_within_cap(names, 24) == names[:24]


@pytest.fixture()
def home(tmp_path, monkeypatch):
    (tmp_path / "Projects").mkdir()
    (tmp_path / "Github").mkdir()
    store = tmp_path / "store"
    store.mkdir()
    monkeypatch.setenv("AGENT_CONDUCTOR_DIR", str(store))
    monkeypatch.setattr(looks_api, "HOME_DIR", str(tmp_path))
    return tmp_path


def put_folder_item(home, names):
    folder = home / "caps"
    folder.mkdir()
    for name in names:
        (folder / name).write_bytes(PNG)
    item = {"id": 1, "repo": "demo-app", "title": "t", "state": "needs-david", "updated": "2026-11-19T10:00:00Z",
            "note": "", "question": "q", "answer": "", "captures": [str(folder)]}
    (home / "store" / "ledger.json").write_text(json.dumps({"items": [item], "conductors": {}}), encoding="utf-8")


def test_a_30_file_folder_keeps_all_20_phone_and_landscape_within_the_cap(home):
    names = [f"{n:02d}-{kind}.png" for n in range(10) for kind in ("phone", "landscape", "desktop")]
    put_folder_item(home, names)
    caps = looks_api.build_payload(NOW)["open"][0]["captures"]
    assert len(caps) == looks_api.CAPTURE_CAP
    assert sum(1 for c in caps if c["viewport"] != "desktop") == 20
    assert looks_api.image_for(1, 23, NOW).endswith(caps[23]["name"])


def test_a_capture_in_the_payload_carries_its_viewport(home):
    put_folder_item(home, ["390-a.png", "1500-b.png", "c-landscape.png"])
    caps = looks_api.build_payload(NOW)["open"][0]["captures"]
    assert [(c["name"], c["viewport"]) for c in caps] == [
        ("1500-b.png", "desktop"), ("390-a.png", "phone"), ("c-landscape.png", "landscape")]
