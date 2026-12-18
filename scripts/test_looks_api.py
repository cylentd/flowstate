"""Tests for looks_api.py, the data side of http://localhost\x3a8000/flowstate/.

Run: python -m pytest scripts/test_looks_api.py
Every test uses a temp AGENT_CONDUCTOR_DIR, a temp HOME and temp folders; the real ledger is never read.
"""
import http.client
import json
import os
import sys
import threading
from datetime import datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import devserver  # noqa: E402
import looks_api  # noqa: E402

NOW = datetime(2026, 11, 19, 12, 0, 0, tzinfo=timezone.utc)
PNG = b"\x89PNG\r\n\x1a\nfake"


def stamp(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).isoformat(timespec="seconds").replace("+00:00", "Z")


def item(item_id, repo="demo-app", **over):
    base = {
        "id": item_id, "repo": repo, "title": f"t{item_id}", "state": "needs-david", "owner": "",
        "branch": "", "started": stamp(10), "updated": stamp(2), "note": "", "from": "", "pair": "",
        "question": f"q{item_id}", "answer": "", "answered_via": "", "answered_at": "",
    }
    base.update(over)
    return base


@pytest.fixture()
def home(tmp_path, monkeypatch):
    """A fake HOME with ~/Projects and ~/Github, and an empty ledger store."""
    (tmp_path / "Projects").mkdir()
    (tmp_path / "Github").mkdir()
    store = tmp_path / "store"
    store.mkdir()
    monkeypatch.setenv("AGENT_CONDUCTOR_DIR", str(store))
    monkeypatch.setattr(looks_api, "HOME_DIR", str(tmp_path))
    return tmp_path


def put(home, items, conductors=None):
    data = {"items": items, "conductors": conductors or {}}
    (home / "store" / "ledger.json").write_text(json.dumps(data), encoding="utf-8")


def make_pngs(folder, names):
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_bytes(PNG)


# --- options -----------------------------------------------------------------------------------


@pytest.mark.parametrize("question, expected", [
    ("Pick one. a) warm light b) cool light", [("a", "warm light"), ("b", "cool light")]),
    ("Which? a. one b. two", [("a", "one"), ("b", "two")]),
    ("Which? 1) red 2) blue 3) green", [("1", "red"), ("2", "blue"), ("3", "green")]),
    ("Ship it?", []),
    ("", []),
])
def test_options_are_parsed_out_of_the_question(question, expected):
    got = looks_api.parse_options(question)
    assert [(o["key"], o["text"]) for o in got] == expected


@pytest.mark.parametrize("question, expected", [
    ("Pick one. a) warm light b) cool light", "Pick one."),
    ("Land the trees? a) good, land all three b) redo the bark c) hold", "Land the trees?"),
    ("Which?\n1) red 2) blue", "Which?"),
    ("Ship it?", "Ship it?"),
    ("a) one b) two", ""),
])
def test_question_text_drops_the_parsed_option_run(home, question, expected):
    put(home, [item(1, question=question)])
    assert looks_api.build_payload(NOW)["open"][0]["question_text"] == expected


@pytest.mark.parametrize("title, note, expected", [
    ("Tree pass", "Tree pass\n9cf0da96 on 83a5c23d", "9cf0da96 on 83a5c23d"),
    ("Tree pass", "  Tree pass  \n\nnext line", "next line"),
    ("Tree pass", "Other first line\nTree pass", "Other first line\nTree pass"),
    ("Tree pass", "Tree pass", ""),
    ("Tree pass", "", ""),
])
def test_note_text_drops_a_first_line_equal_to_the_title(home, title, note, expected):
    put(home, [item(1, title=title, note=note)])
    assert looks_api.build_payload(NOW)["open"][0]["note_text"] == expected


# --- payload -----------------------------------------------------------------------------------


def test_open_lists_unanswered_needs_owner_items_oldest_first_and_closed_ones_stay_out(home):
    put(home, [
        item(1, updated=stamp(1)),
        item(2, updated=stamp(5)),
        item(3, state="running"),
        item(4, answer="yes", answered_via="page", answered_at=stamp(3), state="queued"),
    ])
    payload = looks_api.build_payload(NOW)
    assert [i["id"] for i in payload["open"]] == [2, 1]
    assert payload["open"][0]["age_hours"] == 5


def test_answered_keeps_the_last_24_hours_newest_first(home):
    put(home, [
        item(1, answer="a", answered_via="page", answered_at=stamp(20), state="queued"),
        item(2, answer="b", answered_via="terminal", answered_at=stamp(1), state="queued"),
        item(3, answer="c", answered_via="page", answered_at=stamp(30), state="queued"),
    ])
    payload = looks_api.build_payload(NOW)
    assert [i["id"] for i in payload["answered"]] == [2, 1]
    assert payload["answered"][0]["answer"] == "b"
    assert payload["answered"][0]["answered_via"] == "terminal"


def test_the_item_carries_its_fields_and_a_question_falls_back_to_the_title(home):
    put(home, [item(1, question="", title="pick a look", note="n")])
    out = looks_api.build_payload(NOW)["open"][0]
    assert (out["id"], out["repo"], out["title"], out["question"], out["note"]) == (1, "demo-app", "pick a look", "pick a look", "n")
    assert looks_api.build_payload(NOW)["generated"] == "2026-11-19T12:00:00Z"


# --- captures ----------------------------------------------------------------------------------


def test_a_folder_capture_expands_to_sorted_images_only(home):
    folder = home / "caps"
    make_pngs(folder, ["b.png", "a.jpg", "c.webp", "d.JPEG"])
    (folder / "notes.txt").write_text("x", encoding="utf-8")
    put(home, [item(7, captures=[str(folder)])])
    caps = looks_api.build_payload(NOW)["open"][0]["captures"]
    assert [c["name"] for c in caps] == ["a.jpg", "b.png", "c.webp", "d.JPEG"]
    assert caps[0]["url"] == "/__looks/img?id=7&n=0"
    assert caps[3]["url"] == "/__looks/img?id=7&n=3"


def test_a_folder_is_capped_at_24_images(home):
    folder = home / "many"
    make_pngs(folder, [f"{n:02d}.png" for n in range(30)])
    put(home, [item(1, captures=[str(folder)])])
    assert len(looks_api.build_payload(NOW)["open"][0]["captures"]) == 24


def test_a_missing_capture_path_is_skipped_without_error(home):
    real = home / "r.png"
    real.write_bytes(PNG)
    put(home, [item(1, captures=[str(home / "gone"), str(real)])])
    caps = looks_api.build_payload(NOW)["open"][0]["captures"]
    assert [c["name"] for c in caps] == ["r.png"]


def test_an_item_with_no_captures_field_finds_a_ui_folder_in_its_note(home):
    root = home / "Projects" / "demo-app"
    make_pngs(root / "docs" / "testing" / "ui" / "arrival-look", ["one.png"])
    put(home, [item(1, note="see docs/testing/ui/arrival-look, then decide.")])
    caps = looks_api.build_payload(NOW)["open"][0]["captures"]
    assert [c["name"] for c in caps] == ["one.png"]


def test_an_unlanded_items_captures_come_from_the_t3_worktree_named_in_its_note(home):
    # Captures are committed on the branch, so before the land only the worker's worktree has them.
    (home / "Projects" / "demo-app").mkdir()
    wt = home / ".t3" / "worktrees" / "demo-app" / "t3-6fd8a246"
    make_pngs(wt / "docs" / "testing" / "ui" / "synergy-card", ["phone.png"])
    put(home, [item(1, note="Review PASS. Worktree t3-6fd8a246.",
                    question="look at docs/testing/ui/synergy-card. a) land it b) change")])
    assert [c["name"] for c in looks_api.build_payload(NOW)["open"][0]["captures"]] == ["phone.png"]


def test_a_title_path_resolves_through_the_ledger_conductor_path(home):
    root = home / "elsewhere" / "tool"
    make_pngs(root / "docs" / "testing" / "ui" / "x", ["p.png"])
    put(home, [item(1, repo="tool", title="look docs/testing/ui/x")], {"tool": {"session": "s", "seen": stamp(1), "path": str(root)}})
    assert [c["name"] for c in looks_api.build_payload(NOW)["open"][0]["captures"]] == ["p.png"]


def test_a_scope_key_resolves_to_the_repo_that_declares_it(home):
    root = home / "Github" / "biggame"
    root.mkdir()
    (root / "conductor-scopes.json").write_text(json.dumps({"scopes": {"plush-valley": {}}}), encoding="utf-8")
    make_pngs(root / "docs" / "testing" / "ui" / "pv", ["q.png"])
    put(home, [item(1, repo="plush-valley", note="docs/testing/ui/pv")])
    assert [c["name"] for c in looks_api.build_payload(NOW)["open"][0]["captures"]] == ["q.png"]


# --- image lookup ------------------------------------------------------------------------------


def test_image_for_serves_only_an_in_range_index_of_an_open_or_answered_item(home):
    folder = home / "caps"
    make_pngs(folder, ["a.png", "b.png"])
    put(home, [
        item(1, captures=[str(folder)]),
        item(2, captures=[str(folder)], state="running"),
    ])
    assert looks_api.image_for(1, 1, NOW).endswith("b.png")
    assert looks_api.image_for(1, 2, NOW) is None
    assert looks_api.image_for(1, -1, NOW) is None
    assert looks_api.image_for(2, 0, NOW) is None
    assert looks_api.image_for(99, 0, NOW) is None


# --- answer ------------------------------------------------------------------------------------


def test_answer_records_via_page_and_a_second_answer_is_a_409_with_the_first(home):
    put(home, [item(1)])
    assert looks_api.answer(1, "a") == (200, {"ok": True})
    stored = json.loads((home / "store" / "ledger.json").read_text(encoding="utf-8"))["items"][0]
    assert (stored["answer"], stored["answered_via"], stored["state"]) == ("a", "page", "queued")
    code, body = looks_api.answer(1, "b")
    assert code == 409
    assert body["ok"] is False
    assert body["answer"] == "a"


@pytest.mark.parametrize("item_id, text", [(99, "x"), (1, ""), (1, "   "), ("1", "x"), (True, "x")])
def test_answer_rejects_bad_input_with_400(home, item_id, text):
    put(home, [item(1)])
    code, body = looks_api.answer(item_id, text)
    assert (code, body["ok"]) == (400, False)


# --- HTTP, through the real devserver handler --------------------------------------------------


@pytest.fixture()
def server(home, tmp_path, monkeypatch):
    monkeypatch.setattr(devserver, "MOUNTS", str(tmp_path / "mounts.json"))
    monkeypatch.setattr(devserver, "LOG", str(tmp_path / "devserver.log"))
    monkeypatch.setattr(devserver, "_mounts", {"mtime": None, "map": {}})
    httpd = devserver.Server(("127.0.0.1", 0), devserver.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def call(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path, body=body, headers=headers or {})
    response = conn.getresponse()
    data = response.read()
    conn.close()
    return response, data


def test_get_api_returns_the_payload_as_json(server, home):
    put(home, [item(1)])
    response, data = call(server, "GET", "/__looks/api")
    assert response.status == 200
    assert response.getheader("Content-Type").startswith("application/json")
    assert [i["id"] for i in json.loads(data)["open"]] == [1]


def test_get_img_serves_the_image_and_404s_everything_else(server, home):
    folder = home / "caps"
    make_pngs(folder, ["a.png"])
    put(home, [item(1, captures=[str(folder)])])
    response, data = call(server, "GET", "/__looks/img?id=1&n=0")
    assert (response.status, data) == (200, PNG)
    assert response.getheader("Content-Type") == "image/png"
    for path in ("/__looks/img?id=1&n=5", "/__looks/img?id=9&n=0", "/__looks/img?id=1&n=x",
                 "/__looks/img?id=1&n=..%2F..%2Fx", "/__looks/img", "/__looks/nothing"):
        assert call(server, "GET", path)[0].status == 404, path


def test_post_answer_needs_the_x_looks_header_else_403(server, home):
    put(home, [item(1)])
    body = json.dumps({"id": 1, "text": "a"})
    response, _ = call(server, "POST", "/__looks/answer", body, {"Content-Type": "application/json"})
    assert response.status == 403
    stored = json.loads((home / "store" / "ledger.json").read_text(encoding="utf-8"))["items"][0]
    assert stored["answer"] == ""


def test_post_answer_records_then_409s_and_rejects_junk(server, home):
    put(home, [item(1)])
    headers = {"X-Looks": "1", "Content-Type": "application/json"}
    response, data = call(server, "POST", "/__looks/answer", json.dumps({"id": 1, "text": "a"}), headers)
    assert (response.status, json.loads(data)) == (200, {"ok": True})
    response, data = call(server, "POST", "/__looks/answer", json.dumps({"id": 1, "text": "b"}), headers)
    assert (response.status, json.loads(data)["answer"]) == (409, "a")
    assert call(server, "POST", "/__looks/answer", "not json", headers)[0].status == 400
    assert call(server, "POST", "/__looks/answer", json.dumps({"id": 1}), headers)[0].status == 400


def test_post_answer_over_8kb_is_413(server, home):
    put(home, [item(1)])
    body = json.dumps({"id": 1, "text": "x" * (looks_api.BODY_CAP + 1)})
    response, _ = call(server, "POST", "/__looks/answer", body, {"X-Looks": "1"})
    assert response.status == 413
    assert looks_api.BODY_CAP == 8192


@pytest.mark.parametrize("host, origin, ok", [
    ("localhost\x3a8000", None, True),
    ("127.0.0.1:8000", "http://127.0.0.1:8000", True),
    ("[::1]:8000", None, True),
    ("pc.tail1234\x2ets.net", "https://pc.tail1234\x2ets.net", True),
    ("evil.example:8000", None, False),                       # DNS rebinding keeps the foreign Host
    ("localhost\x3a8000", "https://evil.example", False),       # another site posting
    ("pc.tail1234\x2ets.net", "https://other\x2ets.net", False),
    (None, None, False),
])
def test_only_this_machine_or_its_tailnet_name_is_trusted(host, origin, ok):
    assert looks_api.trusted_origin(host, origin) is ok


def test_a_scope_key_is_grouped_under_its_repo_folder_as_the_project(home):
    root = home / "Projects" / "game"
    root.mkdir()
    (root / "conductor-scopes.json").write_text(json.dumps({"scopes": {"side-quest": {}}}), encoding="utf-8")
    (home / "Github" / "tools").mkdir()
    put(home, [item(1, repo="side-quest"), item(2, repo="tools"), item(3, repo="gone")])
    got = {i["repo"]: i["project"] for i in looks_api.build_payload(NOW)["open"]}
    assert got == {"side-quest": "game", "tools": "tools", "gone": "gone"}


def test_each_game_in_a_project_gets_a_name_and_a_colour_slot_in_scope_order(home):
    root = home / "Projects" / "game"
    root.mkdir()
    scopes = {"scopes": {"brawl": {"title": "Brawl, the arena one"}, "valley": {}}}
    (root / "conductor-scopes.json").write_text(json.dumps(scopes), encoding="utf-8")
    put(home, [item(1, repo="game"), item(2, repo="brawl"), item(3, repo="valley"), item(4, repo="gone")])
    got = {i["repo"]: i["game"] for i in looks_api.build_payload(NOW)["open"]}
    assert got["game"] == {"key": "game", "name": "Game", "slot": 0}
    assert got["brawl"] == {"key": "brawl", "name": "Brawl", "slot": 1}
    assert got["valley"] == {"key": "valley", "name": "Valley", "slot": 2}
    assert got["gone"] == {"key": "gone", "name": "Gone", "slot": 0}


@pytest.mark.parametrize("text", ['{"scopes": null}', '{"scopes": 5}', '{"scopes": [1]}', '[1]', 'not json'])
def test_a_malformed_scopes_file_never_breaks_the_payload(home, text):
    root = home / "Projects" / "game"
    root.mkdir()
    (root / "conductor-scopes.json").write_text(text, encoding="utf-8")
    put(home, [item(1, repo="game"), item(2, repo="brawl")])
    got = {i["repo"]: i["game"]["slot"] for i in looks_api.build_payload(NOW)["open"]}
    assert got == {"game": 0, "brawl": 0}


@pytest.mark.parametrize("include_legacy", [False, True], ids=["flowstate-only", "both-files"])
def test_flowstate_scopes_drive_discovery_and_slot_order(home, include_legacy):
    root = home / "Github" / "game"
    root.mkdir()
    current = {"scopes": {"valley": {}, "brawl": {"title": "Arena, the brawler"}}}
    (root / "flowstate.json").write_text(json.dumps(current), encoding="utf-8")
    if include_legacy:
        legacy = {"scopes": {"brawl": {"title": "Old Arena"}, "retired": {}}}
        (root / "conductor-scopes.json").write_text(json.dumps(legacy), encoding="utf-8")
    put(home, [item(1, repo="brawl"), item(2, repo="retired")])

    results = {entry["repo"]: entry for entry in looks_api.build_payload(NOW)["open"]}
    assert (results["brawl"]["project"], results["brawl"]["game"]) == (
        "game", {"key": "brawl", "name": "Arena", "slot": 2},
    )
    assert results["retired"]["project"] == "retired"


def test_flowstate_without_scopes_uses_legacy_scopes(home):
    root = home / "Projects" / "game"
    root.mkdir()
    (root / "flowstate.json").write_text('{"adapters": []}', encoding="utf-8")
    legacy = {"scopes": {"brawl": {}}}
    (root / "conductor-scopes.json").write_text(json.dumps(legacy), encoding="utf-8")
    put(home, [item(1, repo="brawl")])

    result = looks_api.build_payload(NOW)["open"][0]
    assert (result["project"], result["game"]["slot"]) == ("game", 1)


def test_a_scope_title_with_nothing_before_its_comma_falls_back_to_the_key(home):
    root = home / "Projects" / "game"
    root.mkdir()
    (root / "conductor-scopes.json").write_text(json.dumps({"scopes": {"loft-brawl": {"title": ",x"}}}), encoding="utf-8")
    put(home, [item(1, repo="loft-brawl")])
    assert looks_api.build_payload(NOW)["open"][0]["game"]["name"] == "Loft Brawl"


@pytest.mark.parametrize("text, expected", [
    ("play http://localhost\x3a8000/plush/play.html?boss=1 now", [("/plush/play.html?boss=1", "plush", False)]),
    ("see http://127.0.0.1:8000/looks/#demo-app.", [("/looks/#demo-app", "looks", False)]),
    ("dev http://localhost:5173/?mode=mock", [("http://localhost:5173/?mode=mock", "localhost", True)]),
    ("site https://demo-app.example.org/rumble", [("https://demo-app.example.org/rumble", "rumble", False)]),
    ("twice http://localhost\x3a8000/a/ and http://localhost\x3a8000/a/", [("/a/", "a", False)]),
    ("no links here", []),
])
def test_links_in_the_question_become_buttons_and_devserver_links_go_relative(home, text, expected):
    put(home, [item(1, question=text)])
    got = looks_api.build_payload(NOW)["open"][0]["links"]
    assert [(l["url"], l["label"], l["local_only"]) for l in got] == expected


@pytest.mark.parametrize("question, title, note", [
    ("Which build?", "Pick a build", "Evidence: https://example.test/logs"),
    ("", "Review https://example.test/report", ""),
], ids=["evidence", "title-fallback"])
def test_evidence_and_fallback_title_urls_do_not_become_page_links(home, question, title, note):
    put(home, [item(1, question=question, title=title, note=f"Why: https://example.test/demo\n{note}")])
    links = looks_api.build_payload(NOW)["open"][0]["links"]
    assert [link["url"] for link in links] == ["https://example.test/demo"]


def test_links_are_capped_at_four(home):
    put(home, [item(1, question=" ".join(f"http://localhost\x3a8000/m{n}/" for n in range(6)))])
    assert len(looks_api.build_payload(NOW)["open"][0]["links"]) == 4


def test_two_links_on_one_mount_get_labels_that_tell_them_apart(home):
    q = "http://localhost\x3a8000/plush/play.html?scene=trees http://localhost\x3a8000/plush/play.html?scene=wind http://localhost\x3a8000/plush/score.html http://localhost\x3a8000/rumble/"
    put(home, [item(1, question=q)])
    got = [l["label"] for l in looks_api.build_payload(NOW)["open"][0]["links"]]
    assert got == ["plush scene trees", "plush scene wind", "plush score", "rumble"]


@pytest.mark.parametrize("bad", [
    "http://[::1", "http://localhost:99999/x", "http://localhost:abc/",
    "http://localhost\x3a8000\\evil.com/x", "http://localhost\x3a8000//evil.com/x",
])
def test_a_malformed_url_is_skipped_and_never_breaks_the_payload(home, bad):
    put(home, [item(1, question=f"see {bad} and http://localhost\x3a8000/ok/")])
    links = looks_api.build_payload(NOW)["open"][0]["links"]
    assert [l["url"] for l in links] == ["/ok/"]


def test_wake_store_passes_create_no_window(home, monkeypatch):
    import subprocess
    for key in ("AGENT_CONDUCTOR_DIR", "FLOWSTATE_DIR"):
        monkeypatch.delenv(key, raising=False)
    for key in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(key, str(home))
    (home / ".flowstate").mkdir()
    (home / ".flowstate" / "config.json").write_text('{"store": "repo"}', encoding="utf-8")
    (repo := home / "Github" / "demo").mkdir()
    calls, sentinel = [], 0x08000000
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", sentinel, raising=False)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: (calls.append(kw), subprocess.CompletedProcess(cmd, 0, f"{repo}\n", ""))[1])
    assert looks_api.wake_store("demo") == repo and calls and (calls[0].get("creationflags", 0) & sentinel)
