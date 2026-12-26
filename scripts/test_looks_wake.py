"""Tests for the look page's batch answers and the conductor wake-up (looks_api.answer_batch, wake).

Run: python -m pytest scripts/test_looks_wake.py
Fixtures and builders come from test_looks_api.py; the wake POST is stubbed, so no test touches the network.
"""
import argparse
import io
import json
import os
import sys
import urllib.error
from unittest.mock import Mock

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import looks_api  # noqa: E402
from test_looks_api import call, home, item, put, server  # noqa: E402,F401  (fixtures by import)

WAKE_PREFIX = "https://relay.t3.codes/"
LOOKS_HEADERS = {"X-Looks": "1", "Content-Type": "application/json"}


@pytest.fixture
def clear_recipient(home, monkeypatch):
    looks_api.ledger()
    from flowstate_core import coordinator_handoffs
    monkeypatch.setattr(coordinator_handoffs, "read_thread", lambda thread, count: (False, False, []))


@pytest.fixture()
def wakes(home, monkeypatch, clear_recipient):
    """Records every wake POST instead of sending it; set wakes.status or wakes.error to vary it."""
    class Wakes(list):
        status, error = 200, None
    rec = Wakes()

    def fake(url, payload):
        rec.append((url, payload))
        if rec.error:
            raise rec.error
        return rec.status
    monkeypatch.setattr(looks_api, "wake_post", fake)
    monkeypatch.setattr(looks_api.ledger().answer_notify, "send_handoff",
                        lambda thread, text: ("pending", "transport unavailable"))
    return rec


def wake_file(home, repo, text, *, thread="current"):
    folder = home / "store" / "wake"
    folder.mkdir(exist_ok=True)
    (folder / f"{repo}.url").write_text(text + "\n", encoding="utf-8")
    (folder / f"{repo}.thread").write_text(thread + "\n", encoding="utf-8")


def put_with_live_leads(home, items):
    put(home, items, {row["repo"]: {"session": "t3:current", "seen": "9999-01-01"} for row in items})


def batch(*pairs):
    return looks_api.answer_batch([{"id": i, "text": t} for i, t in pairs])


def test_page_wakes_current_lead_when_the_recorded_owner_differs(home, wakes):
    put_with_live_leads(home, [item(1, owner="t3:old")])
    wake_file(home, "demo-app", WAKE_PREFIX + "current")

    out = batch((1, "yes"))

    assert (out["woken"], list(wakes)) == (["demo-app"], [(WAKE_PREFIX + "current", {"repo": "demo-app", "count": 1})])


def test_page_sends_to_current_lead_when_the_webhook_still_targets_the_old_lead(home, wakes, monkeypatch):
    put_with_live_leads(home, [item(1, owner="t3:old")])
    wake_file(home, "demo-app", WAKE_PREFIX + "old", thread="old")
    sent = []
    monkeypatch.setattr(looks_api.ledger().answer_notify, "send_handoff",
                        lambda thread, text: sent.append(thread) or ("sent", None))

    out = batch((1, "yes"))

    assert (out["woken"], list(wakes), sent) == (["demo-app"], [], ["current"])


@pytest.fixture()
def rotated_lead(home, monkeypatch):
    led = looks_api.ledger()
    put(home, [item(1, owner="t3:old")], {"demo-app": {"session": "t3:old", "seen": "9999-01-01"}})
    wake_file(home, "demo-app", WAKE_PREFIX + "old", thread="old")
    with monkeypatch.context() as caller:
        caller.setenv("T3CODE_THREAD_ID", "old")
        led.cmd_handoff(argparse.Namespace(from_="t3:old", to="t3:successor", scope="demo-app", note="rotate"))
    return led


def test_page_post_delivers_to_successor_after_rotation(rotated_lead, wakes, monkeypatch):
    send = Mock(return_value=("sent", None))
    monkeypatch.setattr(rotated_lead.answer_notify, "send_handoff", send)
    body = b'{"answers":[{"id":1,"text":"yes"}]}'
    headers = {**LOOKS_HEADERS, "Host": "localhost", "Content-Length": str(len(body))}
    handler = Mock(path="/__looks/answer", headers=headers, command="POST", rfile=io.BytesIO(body), wfile=io.BytesIO())
    looks_api.handle(handler, "POST")
    handler.send_response.assert_called_once_with(200)
    assert json.loads(handler.wfile.getvalue()) == {"results": [{"id": 1, "status": 200}], "woken": ["demo-app"]}
    assert (rotated_lead.load()["items"][0]["answer"], list(wakes), [args[0] for args, _ in send.call_args_list]) == (
        "yes", [], ["successor"])


@pytest.mark.parametrize("registration", [
    {"session": "t3:old", "seen": "2000-01-01"},
    None,
], ids=["stale-registration", "missing-registration"])
def test_page_records_answer_without_posting_to_old_lead(home, wakes, registration):
    conductors = {"demo-app": registration} if registration else {}
    put(home, [item(1, owner="t3:old")], conductors)
    wake_file(home, "demo-app", WAKE_PREFIX + "old", thread="old")

    out = batch((1, "yes"))

    assert (out["results"], out["woken"], list(wakes)) == ([{"id": 1, "status": 200}], [], [])


def test_a_mixed_batch_gives_per_item_statuses_and_wakes_only_repos_with_a_200(home, wakes):
    put_with_live_leads(home, [item(1, repo="a"), item(2, repo="b", answer="done", state="queued"), item(3, repo="c")])
    for repo in "abc":
        wake_file(home, repo, WAKE_PREFIX + "tok-" + repo)
    out = batch((1, "yes"), (2, "again"), (3, " "))
    assert [(r["id"], r["status"]) for r in out["results"]] == [(1, 200), (2, 409), (3, 400)]
    assert out["woken"] == ["a"]
    assert [u for u, _ in wakes] == [WAKE_PREFIX + "tok-a"]


def test_three_answers_to_one_repo_wake_it_once_with_count_3_and_only_repo_and_count(home, wakes):
    put_with_live_leads(home, [item(1), item(2), item(3)])
    wake_file(home, "demo-app", WAKE_PREFIX + "tok")
    out = batch((1, "x"), (2, "secret answer"), (3, "z"))
    assert out["woken"] == ["demo-app"]
    assert [p for _, p in wakes] == [{"repo": "demo-app", "count": 3}]


def test_a_failed_entry_carries_its_error_and_a_passed_one_has_none(home, wakes):
    put(home, [item(1)])
    out = batch((1, "x"), (99, "y"))
    assert "error" not in out["results"][0]
    assert out["results"][1]["status"] == 400
    assert out["results"][1]["error"]


def test_no_wake_file_skips_silently(home, wakes):
    put(home, [item(1)])
    out = batch((1, "x"))
    assert (out["results"][0]["status"], out["woken"], list(wakes)) == (200, [], [])


@pytest.mark.parametrize("url", ["http://relay.t3.codes/x", "https://evil.example/https://relay.t3.codes/", "relay.t3.codes/x", "nothing"])
def test_a_wrong_prefix_url_is_skipped_with_no_call_and_never_logged(home, wakes, capsys, url):
    put_with_live_leads(home, [item(1)])
    wake_file(home, "demo-app", url)
    out = batch((1, "x"))
    assert (out["woken"], list(wakes)) == ([], [])
    assert url not in capsys.readouterr().err


@pytest.mark.parametrize("repo", ["../x", ".hidden", "a/b", "a\\b"])
def test_a_repo_name_that_could_leave_the_wake_folder_is_never_read(home, repo):
    target = os.path.normpath(os.path.join(home / "store" / "wake", f"{repo}.url"))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as handle:
        handle.write(WAKE_PREFIX + "planted\n")  # a valid URL sits where the name points
    assert looks_api.wake_url(repo) is None


@pytest.mark.parametrize("status, error", [(500, None), (200, OSError("down"))])
def test_a_failed_wake_never_changes_an_answers_result(home, wakes, capsys, status, error):
    put_with_live_leads(home, [item(1)])
    wake_file(home, "demo-app", WAKE_PREFIX + "tok")
    wakes.status, wakes.error = status, error
    out = batch((1, "x"))
    assert (out["results"][0]["status"], out["woken"]) == (200, [])
    err = capsys.readouterr().err
    assert "demo-app" in err
    assert "tok" not in err


def test_a_relay_error_logs_its_http_status_not_the_url(home, wakes, capsys):
    put_with_live_leads(home, [item(1)])
    wake_file(home, "demo-app", WAKE_PREFIX + "tok")
    wakes.error = urllib.error.HTTPError(WAKE_PREFIX + "tok", 503, "busy", {}, None)
    batch((1, "x"))
    err = capsys.readouterr().err
    assert "503" in err
    assert "tok" not in err


def test_an_unreadable_wake_file_is_a_failed_wake_not_a_failed_answer(home, wakes):
    put_with_live_leads(home, [item(1)])
    wake_file(home, "demo-app", WAKE_PREFIX + "tok")
    (home / "store" / "wake" / "demo-app.url").write_bytes(b"\xff\xfe\x00bad")
    out = batch((1, "x"))
    assert (out["results"][0]["status"], out["woken"], list(wakes)) == (200, [], [])


@pytest.mark.parametrize("body", [
    {"answers": []}, {"answers": "x"}, {"answers": [{"id": "1", "text": "x"}]},
    {"answers": [{"id": 1}]}, {"answers": [5]}, {"answers": [{"id": 1, "text": "x"}] * 21}, [1],
])
def test_a_malformed_batch_body_is_400_and_records_nothing(server, home, wakes, body):
    put(home, [item(1)])
    response, _ = call(server, "POST", "/__looks/answer", json.dumps(body), LOOKS_HEADERS)
    assert response.status == 400
    assert json.loads((home / "store" / "ledger.json").read_text(encoding="utf-8"))["items"][0]["answer"] == ""


def test_a_batch_over_http_returns_results_and_woken(server, home, wakes):
    put_with_live_leads(home, [item(1), item(2)])
    wake_file(home, "demo-app", WAKE_PREFIX + "tok")
    body = json.dumps({"answers": [{"id": 1, "text": "a"}, {"id": 2, "text": "b"}]})
    response, data = call(server, "POST", "/__looks/answer", body, LOOKS_HEADERS)
    assert response.status == 200
    assert json.loads(data) == {"results": [{"id": 1, "status": 200}, {"id": 2, "status": 200}], "woken": ["demo-app"]}


def test_the_old_single_body_keeps_its_reply_and_still_wakes(server, home, wakes):
    put_with_live_leads(home, [item(1)])
    wake_file(home, "demo-app", WAKE_PREFIX + "tok")
    response, data = call(server, "POST", "/__looks/answer", json.dumps({"id": 1, "text": "a"}), LOOKS_HEADERS)
    assert (response.status, json.loads(data)) == (200, {"ok": True})
    assert [p for _, p in wakes] == [{"repo": "demo-app", "count": 1}]
    response, data = call(server, "POST", "/__looks/answer", json.dumps({"id": 1, "text": "b"}), LOOKS_HEADERS)
    assert (response.status, json.loads(data)["answer"]) == (409, "a")
