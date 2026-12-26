"""No free text from the ledger reaches a dashboard data file, except an item's title in the snapshot
(#1721, Owner 2026-12-16; titles allowed by #2357, Owner 2026-12-26).

Run: python -m pytest scripts/test_looks_no_text.py
"""
import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import test_looks_api as api_tests

sys.path.insert(0, api_tests.HERE)
import looks_api  # noqa: E402
import looks_public  # noqa: E402

ROUTES = ("/__looks/snapshot", "/__looks/live")
REMOVED_ROUTES = ("/__looks/status", "/__looks/dashboard")  # no page read them; both carried text
ITEM_FIELDS = ("title", "note", "question", "answer", "branch", "goal", "owner", "repo", "kind", "parent",
               "updated", "asked_at", "started", "landed_at", "answered_at")
SUMMARY_FIELDS = ("question", "why", "cost")
ATTEMPT_FIELDS = ("task", "stage", "kind", "model", "provider", "started", "delivered", "branch", "outcome_note")
OTHER_FIELDS = ("scope_key", "scope_title", "session", "seen", "decision_title", "environment", "machine_label",
                "rotation_id", "wake_task")


def secret(place, field):
    """A marker no filter would recognise as a secret, so only leaving the field out can hide it."""
    return f"zq{place}{field}".replace("_", "")


MARKERS = ([secret("item", f) for f in ITEM_FIELDS] + [secret("summary", f) for f in SUMMARY_FIELDS]
           + [secret("attempt", f) for f in ATTEMPT_FIELDS] + [secret("other", f) for f in OTHER_FIELDS])
STAMP = "2026-12-04T18:00:00Z"


def poisoned(item_id, state, **keep):
    """An item whose every free-text field holds its own marker; `keep` restores what a row needs to be listed."""
    row = {field: secret("item", field) for field in ITEM_FIELDS}
    row["status_summary"] = {field: secret("summary", field) for field in SUMMARY_FIELDS}
    return {**row, "id": item_id, "state": state, **keep}


@pytest.fixture(scope="module")
def ledger_payload():
    attempt = {field: secret("attempt", field) for field in ATTEMPT_FIELDS}
    scoped = {"scope": secret("other", "scope_key"), "tree": secret("attempt", "branch")}
    open_attempt = {**attempt, "item": 1, "outcome": "open", "delivered": None, "expected": scoped, "observed": scoped}
    items = [poisoned(1, "running", repo="calendar", updated=STAMP), poisoned(2, "running"),
             poisoned(3, "needs-david", answer="", answered_at=None), poisoned(4, "blocked", repo="calendar"),
             poisoned(5, "landed", repo="calendar", landed_at=STAMP), poisoned(6, "queued"),
             poisoned(7, "needs-david", repo="calendar", answer="", answered_at=None, updated=STAMP,
                      title=secret("other", "decision_title"))]
    lead = {"session": secret("other", "session"), "seen": secret("other", "seen")}
    remote = {**open_attempt, "remote": {"assignment": {"environment": secret("other", "environment")}}}
    rotation = {"scope": secret("other", "scope_key"), "old": secret("other", "session"),
                "id": secret("other", "rotation_id"), "wake_task": secret("other", "wake_task")}
    return {"items": items, "lead_rotations": {"r": rotation},
            "attempts": {"a": open_attempt, "b": {**open_attempt, "delivered": attempt["delivered"]}, "c": remote},
            "conductors": {"calendar": lead, secret("other", "scope_key"): lead, secret("item", "repo"): lead}}


@pytest.fixture(scope="module")
def home(tmp_path_factory, ledger_payload):
    """A home folder holding one poisoned ledger and the configs that name it."""
    home = tmp_path_factory.mktemp("home")
    (home / "store").mkdir()
    (home / "Projects").mkdir()
    (home / "Github" / "fieldnotes").mkdir(parents=True)
    config = {"scopes": {"calendar": {"title": secret("other", "scope_title")}}}
    (home / "Github" / "fieldnotes" / "flowstate.json").write_text(json.dumps(config), encoding="utf-8")
    (home / "store" / "ledger.json").write_text(json.dumps(ledger_payload), encoding="utf-8")
    (home / ".flowstate").mkdir()
    labels = {"machine_labels": {secret("other", "environment"): secret("other", "machine_label")}}
    (home / ".flowstate" / "config.json").write_text(json.dumps(labels), encoding="utf-8")
    (home / ".flowstate" / "public-repos.json").write_text('["fieldnotes"]', encoding="utf-8")
    return home


@pytest.fixture(scope="module")
def redirected(home):
    """A patcher pointing the API at the poisoned home; whoever takes it undoes it once it has read."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("AGENT_CONDUCTOR_DIR", str(home / "store"))
        patch.setenv("HOME", str(home))
        patch.setattr(looks_api, "HOME_DIR", str(home))
        yield patch


@pytest.fixture(scope="module")
def bodies(redirected):
    """Every dashboard data file for one poisoned ledger, in ROUTES order."""
    sent = []
    redirected.setattr(looks_api, "send_json", lambda handler, status, body: sent.append(json.loads(json.dumps(body))))
    for route in ROUTES:
        looks_api.handle(SimpleNamespace(path=route, headers={"Host": "localhost"}), "GET")
    redirected.undo()
    return sent


@pytest.fixture(scope="module")
def published(bodies):
    """The data files as one string, without the one field that may hold text: a snapshot item's title."""
    snapshot, live = bodies
    untitled = [{field: value for field, value in row.items() if field != "title"} for row in snapshot["items"]]
    return json.dumps([{**snapshot, "items": untitled}, live]).casefold()


@pytest.mark.parametrize("marker", MARKERS)
def test_no_free_text_field_reaches_a_dashboard_data_file(published, marker):
    assert marker.casefold() not in published


def test_a_snapshot_item_carries_its_own_title(bodies, ledger_payload):
    assert {row["id"]: row["title"] for row in bodies[0]["items"]} == {
        row["id"]: row["title"] for row in ledger_payload["items"]}


def test_a_scope_key_is_published_as_its_repo_folder_name(published):
    assert '"fieldnotes"' in published
    assert '"calendar"' not in published


def test_a_path_key_resolves_to_its_folder_name(monkeypatch, tmp_path):
    monkeypatch.setattr(looks_api, "HOME_DIR", str(tmp_path))
    key = os.path.join(str(tmp_path), "elsewhere", "Calendar")
    assert looks_public.repo_of(key, {}, {"calendar": "calendar"}) == "calendar"


def test_the_data_files_are_served_for_the_poisoned_ledger(published):
    assert '"items"' in published and '"keys"' in published


@pytest.mark.parametrize("route", REMOVED_ROUTES)
def test_a_route_that_served_ledger_text_is_gone(route):
    handler = Mock(path=route, headers={"Host": "localhost"})
    looks_api.handle(handler, "GET")
    handler.send_error.assert_called_once_with(404)
