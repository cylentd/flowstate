"""The dashboard's read-only ledger projection, GET /__looks/snapshot (#1721).

Run: python -m pytest scripts/test_looks_snapshot.py
"""
import json
import sqlite3
import sys
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import test_looks_api as api_tests

sys.path.insert(0, api_tests.HERE)
import looks_api  # noqa: E402
import looks_snapshot  # noqa: E402

STAMP = "2026-12-04T18:00:00Z"
EPOCH = 1796407200  # STAMP in seconds
SECRETS = ("C:\\Users\\someone\\secret.txt", "thread:delegated-task:abc", "token sk-abcdef", "https://evil.example.com")


@pytest.fixture
def home(tmp_path, monkeypatch):
    (tmp_path / "store").mkdir()
    (tmp_path / "Github" / "calendar").mkdir(parents=True)
    (tmp_path / "Projects").mkdir()
    (tmp_path / ".flowstate").mkdir()
    (tmp_path / ".flowstate" / "public-repos.json").write_text('["calendar"]', encoding="utf-8")
    monkeypatch.setenv("AGENT_CONDUCTOR_DIR", str(tmp_path / "store"))
    monkeypatch.setattr(looks_api, "HOME_DIR", str(tmp_path))
    return tmp_path


def entry(item_id, state="running", title="Arena lights", **over):
    return {"id": item_id, "repo": "calendar", "state": state, "title": title, "updated": STAMP, **over}


def write(home, items=(), attempts=None):
    payload = {"items": list(items), "attempts": attempts or {}, "conductors": {}}
    (home / "store" / "ledger.json").write_text(json.dumps(payload), encoding="utf-8")


def test_an_empty_ledger_projects_empty_lists_and_no_quota(home):
    write(home)
    out = looks_snapshot.build_snapshot()
    assert (out["items"], out["workers"], out["quota"]) == ([], [], None)
    assert isinstance(out["at"], int)


def test_an_open_decision_carries_the_times_the_answer_link_is_checked_against(home):
    write(home, [entry(7, "needs-david", asked_at="2026-12-04T17:00:00Z", question="Which lights?")])
    row = looks_snapshot.build_snapshot()["items"][0]
    assert row == {"id": 7, "title": "Arena lights", "scope": "calendar", "state": "needs-david", "filed": None,
                   "at": EPOCH - 3600, "asked": EPOCH - 3600, "updated": EPOCH}


def test_only_allowlisted_fields_and_states_are_published(home):
    write(home, [entry(1, kind="epic", question="private", note="private", branch="private"),
                 entry(2, parent=1, goal="#1",
                       coordinator_handoffs={"h": {"status": "pending"}}),
                 entry(3, "dropped")])
    first, second = looks_snapshot.build_snapshot()["items"]
    assert first == {"id": 1, "title": "Arena lights", "scope": "calendar", "state": "running", "at": EPOCH,
                     "filed": None, "kind": "epic"}
    assert (second["parent"], second["goal"], second["pending"]) == (1, 1, True)


@pytest.mark.parametrize("secret", SECRETS)
def test_private_text_never_leaves_the_projection(home, secret):
    write(home, [entry(1, title=f"Fix {secret}", goal=secret, note=secret, question=secret, owner=secret)])
    out = json.dumps(looks_snapshot.build_snapshot())
    assert secret.split()[-1] not in out
    assert "Users" not in out


def test_an_open_attempt_is_a_worker_that_is_local_only_when_its_tree_is_here(home):
    open_attempt = {"item": 1, "outcome": "open", "started": STAMP, "expected": {"scope": "calendar"}}
    write(home, [entry(1)], {"a": {**open_attempt, "observed": {"tree": str(home)}},
                             "b": {**open_attempt, "observed": {"tree": "/elsewhere"}},
                             "c": {**open_attempt, "outcome": "accepted"}})
    workers = looks_snapshot.build_snapshot()["workers"]
    assert [w["local"] for w in workers] == [str(home)[1:2] == ":", False]
    assert workers[0] == {"id": 1, "stage": "", "started": EPOCH, "scope": "calendar",
                          "local": workers[0]["local"], "delivered": None, "ended": None}


def test_a_lead_is_attributed_to_this_pc_only_when_its_thread_is_open_on_windows(tmp_path):
    db = tmp_path / "state.sqlite"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE orchestration_v2_projection_threads (thread_id, archived_at, deleted_at)")
        conn.execute("INSERT INTO orchestration_v2_projection_threads VALUES ('t1', NULL, NULL)")
        conn.execute("INSERT INTO orchestration_v2_projection_threads VALUES ('t2', 'x', NULL)")
    threads = {"calendar": "t1", "brawl": "t2"}
    assert looks_snapshot.machines(threads, db, "Windows", str) == {"calendar": "PC"}
    assert looks_snapshot.machines(threads, db, "Darwin", str) == {}
    assert looks_snapshot.machines(threads, tmp_path / "absent.sqlite", "Windows", str) == {}


def test_quota_reports_what_remains_with_its_own_reset(home):
    write(home)
    folder = home / ".codex" / "sessions" / "2026" / "12" / "04"
    folder.mkdir(parents=True)
    rates = {"primary": {"used_percent": 40, "resets_at": EPOCH + 60, "window_minutes": 300}}
    event = {"type": "event_msg", "timestamp": STAMP, "payload": {"type": "token_count", "rate_limits": rates}}
    (folder / "rollout-a.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
    assert looks_snapshot.build_snapshot()["quota"] == {"at": EPOCH, "windows": [[60, EPOCH + 60, 300]]}


@pytest.mark.parametrize("host,code", [("127.0.0.1:8000", 200), ("evil.example.com", 403)])
def test_the_route_serves_the_projection_to_trusted_hosts_only(home, monkeypatch, host, code):
    write(home, [entry(1)])
    sent = []
    monkeypatch.setattr(looks_api, "send_json", lambda handler, status, body: sent.append((status, body)))
    looks_api.handle(SimpleNamespace(path="/__looks/snapshot", headers={"Host": host}), "GET")
    assert [s for s, _ in sent] == [code]
    assert ("items" in sent[0][1]) is (code == 200)


@pytest.mark.parametrize("text", [
    "Door PIN 4821", "PIN is 4821 for the gate", "4821 is the gate PIN", "PIN: 4821",
    "Passphrase correct horse battery staple", "Use passcode 99-12", "pwd hunter2", "passwd hunter2",
    "OTP 551203", "Recovery code 7HQ2", "Door code 4821", "Seed phrase apple river stone",
    "Key AKIAABCDEFGHIJKLMNOP", "Slack xoxb-12-abc", "WiFi key hunter2", "Wi-Fi password swordfish", "api_key=abcdefgh",
    "The token is swordfish", "Rotate ghp_abcdefghijklmnopqrst", "Use 9f8e7d6c5b4a39281706f5e4d3c2b1a0",
])
def test_a_secret_in_a_title_or_goal_never_leaves(home, text):
    write(home, [entry(1, title=text, goal=text, note=text)])
    out = looks_snapshot.build_snapshot()
    assert out["items"][0]["title"] == ""  # the page then names the item by its number
    assert {"goal", "note"}.isdisjoint(out["items"][0])
    assert text not in json.dumps(out)


@pytest.mark.parametrize("text", [
    "DB_PASSWORD=hunter2", "DB_PASS=hunter2", "PGPASSWORD=hunter2", "STRIPE_SECRET_KEY: abcdefgh",
    "AWS_SECRET_ACCESS_KEY=abcdefgh", "client_secret = abcdefgh", "apiKey=abcdefgh", "authToken: abcdefgh",
    "secretKey=abcdefgh", 'Config {"password": "swordfish"}', "db_password hunter2", "MY_TOKEN_PROD is abcdefgh",
    "Authorization: Bearer abcdef123456", "Proxy-Authorization: Basic dXNlcjpwYXNz", "authorization=abcd1234efgh",
    "Send Bearer abcdef123456", "Cookie: session=abcdefgh",
    "postgres://app:swordfish@db.internal/main", "redis://:swordfish@cache:6379", "ssh://deploy@host.internal",
    "Connect app:swordfish@db.internal", "DB_PASS: hunter2", '{"secretKey": "abcd1234"}',
    "sk_live_" "Ab12Cd34Ef56Gh78Ij90Kl12", "Bearer abcdefghijklmnop",  # split: made up, but scanners read it as real
])
def test_a_labelled_value_a_header_or_url_credentials_withhold_the_title(home, text):
    write(home, [entry(1, title=text)])
    assert looks_snapshot.build_snapshot()["items"][0]["title"] == ""


@pytest.mark.parametrize("text", [
    "Add a password reset page", "Show the password field on phones", "Password manager support",
    "Rename DB_PASSWORD in the docs", "Rotate the token before release", "Tokenizer: faster startup",
    "Authorization: check the owner first", "Bearer token support", "Authorization header is missing",
    "Monkey: patch the clock", "Read postgres://db.internal/main", "Reply to @orchard: map tiles",
])
def test_a_title_that_only_mentions_a_password_token_or_header_is_published(home, text):
    write(home, [entry(1, title=text)])
    assert looks_snapshot.build_snapshot()["items"][0]["title"] == text


@pytest.mark.parametrize("text", [
    "Pin the header while the list scrolls", "Token usage by day", "Keyboard focus after Back", "Key rows by item #2333",
    "Merge the two dashboards into 1 view", "Risk-list order", "Keep secrets out of titles",
])
def test_an_ordinary_title_that_only_names_such_a_word_is_published(home, text):
    write(home, [entry(1, title=text)])
    assert looks_snapshot.build_snapshot()["items"][0]["title"] == text


def test_an_authored_decision_summary_is_not_published_either(home):
    summary = {"question": "Ship the input/output checks?"}
    write(home, [entry(48, "needs-david", status_summary=summary)])
    assert "input/output" not in json.dumps(looks_snapshot.build_snapshot())


@pytest.mark.parametrize("title, shown", [("  Pick the\n arena light ", "Pick the arena light"), (None, ""), (7, "")])
def test_a_title_is_published_as_one_line_of_text(home, title, shown):
    write(home, [entry(1, title=title)])
    assert looks_snapshot.build_snapshot()["items"][0]["title"] == shown


LIVE_FIELDS = {"generated", "keys", "alarms", "open", "answered", "review"}


@pytest.mark.parametrize("scope", ["/local/private/project", r"C:\Workspace\project"])
def test_live_scopes_match_the_snapshot_without_exposing_local_paths(home, scope, monkeypatch):
    write(home, [entry(1, repo=scope), entry(2, "needs-david", repo=scope)])
    snapshot = looks_snapshot.build_snapshot()
    live = looks_snapshot.build_live()
    assert [i["scope"] for i in snapshot["items"]] == ["unidentified", "unidentified"]
    assert [b["key"] for b in live["keys"]] == ["unidentified"]
    assert [b["lead"]["state"] for b in live["keys"]] == ["none"]
    assert [q["repo"] for q in live["open"]] == ["unidentified"]
    assert scope not in repr(live)


def test_the_live_feed_carries_ids_and_states_but_no_ledger_text(home):
    write(home, [entry(1, title="Door PIN 4821", note="WiFi key hunter2"),
                 entry(2, "needs-david", title="Gate", question="WiFi key hunter2?", updated=STAMP)])
    out = looks_snapshot.build_live()
    assert set(out) == LIVE_FIELDS
    assert out["keys"][0]["running"] == [{"id": 1, "state": "running"}]
    assert [q["id"] for q in out["open"]] == [2]
    assert not {"4821", "hunter2", "Gate"} & set(json.dumps(out).replace('"', " ").split())


@pytest.mark.parametrize("first_pass, expected", [
    ({"count": 3, "sample_count": 5, "unknown_count": 1}, {"count": 3, "sample_count": 5, "unknown_count": 1}),
    ({"count": "WiFi key hunter2", "sample_count": -4, "unknown_count": True},
     {"count": 0, "sample_count": 0, "unknown_count": 0}),
    ({"count": 2.5, "sample_count": None, "unknown_count": [7]}, {"count": 0, "sample_count": 0, "unknown_count": 0}),
])
def test_review_counts_are_published_only_as_non_negative_integers(home, monkeypatch, first_pass, expected):
    write(home, [entry(1)])
    monkeypatch.setattr(looks_snapshot, "build_dashboard",
                        lambda *a, **k: {"metrics": {"review": {"first_pass": first_pass}}})
    assert looks_snapshot.build_live()["review"] == expected


@pytest.mark.parametrize("route", ["/__looks/live", "/__looks/snapshot"])
def test_every_dashboard_route_serves_a_labelled_secret_withheld(home, monkeypatch, route):
    write(home, [entry(1, title="Door PIN 4821", note="Door PIN 4821")])
    sent = []
    monkeypatch.setattr(looks_api, "send_json", lambda handler, status, body: sent.append((status, body)))
    looks_api.handle(SimpleNamespace(path=route, headers={"Host": "localhost"}), "GET")
    assert sent[0][0] == 200
    assert "4821" not in json.dumps(sent[0][1])


@pytest.mark.parametrize("route", ["/__looks/live", "/__looks/snapshot"])
@pytest.mark.parametrize("scope", ["/local/private/project", "C:/Workspace/project", "private.md"])
def test_dashboard_routes_do_not_publish_path_scopes(home, monkeypatch, route, scope):
    write(home, [entry(1, "needs-david", repo=scope),
                 entry(2, "landed", repo=scope, landed_at=STAMP),
                 entry(3, "needs-david", repo="calendar")])
    sent = []
    monkeypatch.setattr(looks_api, "send_json", lambda handler, status, body: sent.append((status, body)))
    looks_api.handle(SimpleNamespace(path=route, headers={"Host": "localhost"}), "GET")
    assert sent[0][0] == 200
    published = json.dumps(sent[0][1])
    assert scope.casefold() not in published.casefold()
    assert "calendar" in published


# --- what the Timetable draws (#2333) ------------------------------------------------------------

NOW = datetime(2026, 12, 4, 20, 0, 0, tzinfo=timezone.utc)  # two hours after STAMP
BUILD_RUN = {"item": 1, "kind": "build", "outcome": "accepted", "started": "2026-12-04T17:00:00Z"}


def test_an_item_carries_when_it_was_filed_and_the_feed_how_many_hours_it_covers(home):
    write(home, [entry(1, "queued", started="2026-12-04T17:00:00Z")])
    out = looks_snapshot.build_snapshot(NOW)
    assert (out["items"][0]["filed"], out["hours"]) == (EPOCH - 3600, 24)


@pytest.mark.parametrize("over, word", [
    ({"owner": ""}, "no-owner"),
    ({"owner": "lead", "updated": "2026-12-04T16:59:00Z"}, "silent"),
    ({"owner": "lead", "updated": "2026-12-04T17:01:00Z"}, None),
    ({"owner": "lead", "updated": "last week"}, None),
    ({"owner": "", "kind": "epic"}, None),
    ({"owner": "", "kind": "goal"}, None),
    ({"owner": "", "state": "queued"}, None),
])
def test_running_work_is_quiet_without_an_owner_or_an_update_for_three_hours(home, over, word):
    write(home, [{**entry(1), **over}])
    assert looks_snapshot.build_snapshot(NOW)["items"][0].get("quiet") == word


@pytest.mark.parametrize("started, word", [("2026-12-04T19:00:00Z", None), ("2026-12-04T12:00:00Z", "silent")])
def test_a_worker_started_in_the_last_three_hours_means_the_item_is_not_silent(home, started, word):
    stale = entry(1, owner="lead", updated="2026-12-04T12:00:00Z")
    write(home, [stale], {"a": {**BUILD_RUN, "outcome": "open", "started": started}})
    assert looks_snapshot.build_snapshot(NOW)["items"][0].get("quiet") == word


@pytest.mark.parametrize("over, ended", [
    ({"outcome": "open"}, None),
    ({"outcome": "open", "delivered": STAMP}, EPOCH),
    ({"closed": STAMP}, EPOCH),
    ({"delivered": STAMP, "closed": "2026-12-04T19:00:00Z"}, EPOCH),
])
def test_a_worker_run_ends_at_its_report_else_when_it_closed(home, over, ended):
    write(home, [entry(1)], {"a": {**BUILD_RUN, **over}})
    row, = looks_snapshot.build_snapshot(NOW)["workers"]
    assert (row["id"], row["stage"], row["started"], row["ended"]) == (1, "build", EPOCH - 3600, ended)


@pytest.mark.parametrize("over", [
    {"closed": "2026-12-03T19:59:00Z"},
    {"closed": STAMP, "started": "last week"},
    {"closed": None},
], ids=["ended-before-the-day", "no-start", "no-end"])
def test_a_finished_run_that_cannot_be_drawn_is_left_out(home, over):
    write(home, [entry(1)], {"a": {**BUILD_RUN, **over}})
    assert looks_snapshot.build_snapshot(NOW)["workers"] == []


def test_a_run_of_an_unknown_kind_publishes_no_word(home):
    write(home, [entry(1)], {"a": {**BUILD_RUN, "kind": "WiFi key hunter2", "closed": STAMP}})
    out = looks_snapshot.build_snapshot(NOW)
    assert out["workers"][0]["stage"] == ""
    assert "hunter2" not in json.dumps(out)
