"""Tests for looks_status.py, the live facts behind GET /__looks/live.

Run: python -m pytest scripts/test_looks_status.py
Every test uses a temp AGENT_CONDUCTOR_DIR and a temp HOME; the real ledger and transcripts are never read.
"""
import json
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import test_looks_api as api_tests
from looks_browser_fixture import FIXTURE_ORIGIN, fixture_page, launch_fixture_browser, serve_assets
from test_looks_api import put

sys.path.insert(0, api_tests.HERE)
import looks_api  # noqa: E402
import looks_status  # noqa: E402
import looks_snapshot  # noqa: E402
from devserver import CODE_FILES  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc)


def stamp(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).isoformat(timespec="seconds").replace("+00:00", "Z")


def item(item_id, repo, state, **over):
    base = api_tests.item(item_id, repo=repo, state=state, started=stamp(10), updated=stamp(1), question="")
    base.update(over)
    return base


@pytest.fixture()
def profile(tmp_path, monkeypatch):
    """Path.home() is tmp_path on every OS, so the observer reads transcripts from there."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))


@pytest.fixture()
def home(tmp_path, monkeypatch, profile):
    """test_looks_api's fake HOME with one project `game` declaring scopes brawl and valley."""
    (tmp_path / "Projects").mkdir()
    (tmp_path / "Github").mkdir()
    (tmp_path / ".flowstate").mkdir()
    (tmp_path / ".flowstate" / "public-repos.json").write_text('["game"]', encoding="utf-8")
    (tmp_path / "store").mkdir()
    monkeypatch.setenv("AGENT_CONDUCTOR_DIR", str(tmp_path / "store"))
    monkeypatch.setattr(looks_api, "HOME_DIR", str(tmp_path))
    root = tmp_path / "Github" / "game"
    root.mkdir()
    (root / "flowstate.json").write_text(json.dumps({"scopes": {"brawl": {"title": "Brawl, arena"}, "valley": {}}}),
                                         encoding="utf-8")
    return tmp_path


def keys_of(payload):
    return {block["key"]: block for block in payload["keys"]}


@pytest.fixture()
def packaged_devserver(home, monkeypatch):
    repo = Path(__file__).resolve().parents[1]
    package = home / ".agents" / "devserver"
    package.mkdir(parents=True)
    for name in CODE_FILES:
        shutil.copy2(repo / "scripts" / name, package / name)
    job = home / ".agent-config-code"
    (job / "scripts").mkdir(parents=True)
    shutil.copy2(repo / "scripts" / "conductor-ledger.py", job / "scripts")
    skill = Path("shared/skills/flowstate/scripts")
    shutil.copytree(repo / skill, job / skill, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setenv("FLOWSTATE_DIR", str(home / "store"))
    return package


def test_AC_1282_1_packaged_live_uses_the_job_ledger(home, packaged_devserver):
    put(home, [item(48, "game", "needs-david", question="Private question")])
    script = """
import json, sys
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
import looks_api
looks_api.send_json = lambda handler, code, payload: print(json.dumps([code, [o["id"] for o in payload["open"]]]))
looks_api.handle(SimpleNamespace(path="/__looks/live", headers={"Host": "localhost"}), "GET")
"""
    result = subprocess.run([sys.executable, "-I", "-c", script, str(packaged_devserver)],
                            capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [200, [48]]


# --- per-repo blocks ---------------------------------------------------------------------------


@pytest.mark.parametrize("seen_hours, state", [((30, 1), "live"), ((30, 40), "stale")])
def test_a_repo_is_live_while_any_of_its_leads_is(home, seen_hours, state):
    first, second = seen_hours
    put(home, [], {"game": {"session": "s1", "seen": stamp(first)}, "brawl": {"session": "s2", "seen": stamp(second)}})
    assert keys_of(looks_status.build_status(NOW))["game"]["lead"] == {"state": state}


def test_every_scope_of_a_repo_adds_to_its_one_block(home):
    put(home, [item(3, "brawl", "blocked"), item(1, "valley", "running"), item(2, "brawl", "queued"),
               item(4, "game", "queued"), item(5, "brawl", "landed"), item(6, "brawl", "dropped")])
    block = keys_of(looks_status.build_status(NOW))["game"]
    assert block["running"] == [{"id": 1, "state": "running"}, {"id": 3, "state": "blocked"}]
    assert (block["queued_count"], block["lead"]) == (2, {"state": "none"})


def test_the_next_ask_is_the_repos_first_open_question_in_page_order(home):
    put(home, [
        item(1, "valley", "needs-david", question="Pick?", updated=stamp(1)),
        item(2, "brawl", "needs-david", question="Ship?", updated=stamp(5)),
        item(3, "valley", "queued", question="Done?", answer="a", answered_at=stamp(2)),
    ])
    assert keys_of(looks_status.build_status(NOW))["game"]["next_ask"] == {"id": 2, "waiting": 2}


def test_a_key_that_is_a_folder_outside_the_repo_folders_is_unidentified(home):
    put(home, [], {(home / "Comfy" / "Story_Studio").as_posix(): {"session": "s1", "seen": stamp(1)}})
    blocks = looks_status.build_status(NOW)["keys"]
    assert [(b["key"], b["lead"]["state"]) for b in blocks] == [("unidentified", "none")]


def test_a_repo_with_nothing_open_and_no_lead_stays_off_the_view(home):
    (home / "Github" / "old").mkdir()
    put(home, [item(1, "old", "landed"), item(2, "brawl", "running")])
    assert [b["key"] for b in looks_status.build_status(NOW)["keys"]] == ["game"]


_OPEN_ATTEMPT = {"task": "55", "kind": "build", "expected": {"scope": "brawl"}, "delivered": None, "outcome": "open"}


def put_ledger(home, **over):
    ledger = {"items": [item(55, "brawl", "running")], "conductors": {}, "attempts": {}, **over}
    (home / "store" / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")


def workers():
    return keys_of(looks_status.build_status(NOW))["game"]["workers"]


def test_AC_1436_1_an_open_attempt_is_a_worker_with_a_number_stage_and_start(home):
    put_ledger(home, attempts={"a": {**_OPEN_ATTEMPT, "started": stamp(1)}})
    started = int((NOW - timedelta(hours=1)).timestamp())
    assert workers() == [{"task": 55, "stage": "build", "started": started}]


@pytest.mark.parametrize("ids,published", [
    ({"task": "55", "item": 7}, 7),
    ({"task": "named-job", "item": 7}, 7),
    ({"task": "55", "item": None}, 55),
    ({"task": "55", "item": "named-job"}, 55),
    ({"task": "named-job"}, None),
])
def test_a_worker_publishes_its_valid_item_id_else_its_numeric_task(home, ids, published):
    put_ledger(home, attempts={"a": {**_OPEN_ATTEMPT, **ids}})
    assert [w["task"] for w in workers()] == [published]


def test_a_delivered_attempt_that_is_still_open_stays_a_worker(home):
    put_ledger(home, attempts={"b": {**_OPEN_ATTEMPT, "started": stamp(1), "delivered": stamp(0)}})
    assert [(w["task"], w["delivered"]) for w in workers()] == [(55, True)]


def test_a_closed_attempt_is_not_a_worker(home):
    put_ledger(home, attempts={"a": {**_OPEN_ATTEMPT, "delivered": stamp(0), "outcome": "accepted"}})
    assert workers() == []


MAC_ENV = "env-mac"


@pytest.fixture()
def machine_map(home):
    labels = {MAC_ENV: "Mac", "env-odd": "a-hostname.local"}
    (home / ".flowstate" / "config.json").write_text(json.dumps({"machine_labels": labels}), encoding="utf-8")


@pytest.mark.parametrize("record", [{"remote": {"assignment": {"environment": MAC_ENV}}},
                                    {"observed": {"scope": "brawl", "environment": MAC_ENV}}])
def test_a_worker_names_the_machine_its_recorded_environment_maps_to(home, machine_map, record):
    put_ledger(home, attempts={"a": {**_OPEN_ATTEMPT, **record}})
    assert [w["machine"] for w in workers()] == ["Mac"]


@pytest.mark.parametrize("environment", ["env-never-mapped", "env-odd"])
def test_an_unmapped_or_unrecognised_machine_label_is_unknown(home, machine_map, environment):
    put_ledger(home, attempts={"a": {**_OPEN_ATTEMPT, "remote": {"assignment": {"environment": environment}}}})
    assert [w["machine"] for w in workers()] == ["unknown"]


def test_an_attempt_with_no_recorded_environment_names_no_machine(home, machine_map):
    put_ledger(home, attempts={"a": _OPEN_ATTEMPT})
    assert "machine" not in workers()[0]


# --- why a Lead cannot dispatch ----------------------------------------------------------------


def lead_block(home, rotation):
    row = {"scope": "brawl", "id": "secret-rotation-id", **rotation}
    put_ledger(home, conductors={"brawl": {"session": "t3:lead", "seen": stamp(1)}}, lead_rotations={"r": row})
    return keys_of(looks_status.build_status(NOW))["game"]["lead"]


@pytest.mark.parametrize("rotation, word", [
    ({"old": "t3:lead"}, "rotation pending"),
    ({"old": "t3:lead", "new": "t3:next"}, "retired"),
    ({"old": "t3:gone", "new": "t3:lead"}, "checkpoint not restored"),
])
def test_a_lead_says_why_it_cannot_dispatch(home, rotation, word):
    assert lead_block(home, rotation) == {"state": "live", "blocked": [word]}


@pytest.mark.parametrize("rotation", [
    {"old": "t3:gone", "new": "t3:lead", "restored": "2026-12-03T00:00:00Z"},
    {"old": "t3:lead", "restored_in_place": "2026-12-03T00:00:00Z"},
    {"old": "t3:lead", "abandoned": {"by": "t3:boss"}},
])
def test_a_finished_rotation_blocks_nothing(home, rotation):
    assert lead_block(home, rotation) == {"state": "live"}


@pytest.fixture()
def local_tree(tmp_path, monkeypatch):
    """A Windows-shaped folder that exists, which is what counts as a checkout on this PC."""
    monkeypatch.chdir(tmp_path)
    tree = str(tmp_path) if tmp_path.drive else "C:/wt"
    Path(tree).mkdir(parents=True, exist_ok=True)
    return tree


@pytest.fixture()
def status_page(page):
    """Opens Lead Status over the two feeds the server builds from the temp ledger."""
    page.route(FIXTURE_ORIGIN + "/__looks/snapshot", lambda r: r.fulfill(json=looks_snapshot.build_snapshot(NOW)))
    page.route(FIXTURE_ORIGIN + "/__looks/live", lambda r: r.fulfill(json=looks_snapshot.build_live(NOW, verdicts=[])))
    page.clock.set_fixed_time(NOW)
    return lambda: page.goto(FIXTURE_ORIGIN + "/flowstate/index.html?view=status")


@pytest.mark.parametrize("own,number", [({"item": 7}, 7), ({"kind": "review"}, 6)])
def test_a_delivered_worker_row_borrows_no_other_rows_machine_or_item(home, local_tree, status_page, page,
                                                                      own, number):
    from playwright.sync_api import expect
    twin = {**_OPEN_ATTEMPT, "task": "6", "started": stamp(1)}
    here = {**twin, "item": 6, "observed": {"scope": "brawl", "tree": local_tree}}
    put_ledger(home, items=[item(6, "brawl", "running"), item(7, "brawl", "running")],
               attempts={"here": here, "other": {**twin, "delivered": stamp(0), **own}})
    status_page()
    row = page.locator(".worker", has_text="Report delivered")
    expect(row.locator(".machine-name")).to_have_text("Machine unknown")
    expect(row.locator("strong")).to_contain_text(f"Item #{number} ")
    expect(page.locator(".worker", has_text="PC \u00b7 checkout").locator("strong")).to_contain_text("Item #6 ")


@pytest.fixture
def new_status_decision(page, home):  # shape: allow the original Questions load and delayed ledger update
    from playwright.sync_api import expect
    page.route(FIXTURE_ORIGIN + "/__looks/snapshot", lambda r: r.fulfill(json=looks_snapshot.build_snapshot(NOW)))
    page.route(FIXTURE_ORIGIN + "/__looks/live", lambda r: r.fulfill(json=looks_snapshot.build_live(NOW, verdicts=[])))
    original = item(7, "game", "needs-david", title="Original ask", question="Start now?")
    put(home, [original])
    page.route(FIXTURE_ORIGIN + "/__looks/api", lambda r: r.fulfill(json=looks_api.build_payload(NOW)))
    page.clock.set_fixed_time(NOW)
    page.goto(FIXTURE_ORIGIN + "/flowstate/index.html?visit#7")
    expect(page.get_by_role("heading", name="Original ask")).to_be_visible()
    put(home, [original, item(48, "game", "needs-david", title="Preview release", question="Ship the preview?",
                              status_summary=dict(question="Ship the preview?"))])
    page.get_by_role("button", name="Lead Status").click()
    link = page.locator('[id^="answer-48-"]').first
    expect(link).to_be_visible()
    return original, link


@pytest.mark.parametrize("failure,message", [
    (False, "#48 is no longer waiting"),
    (True, "Can't check decision #48. Trying again in a minute."),
])
def test_AC_1282_3_unavailable_selection_reports_own_outcome(page, home, new_status_decision, failure, message):
    from playwright.sync_api import expect
    original, link = new_status_decision
    put(home, [original])
    if failure:
        page.route(FIXTURE_ORIGIN + "/__looks/api", lambda r: r.abort())
    link.click()
    expect(page.locator("#focus")).to_have_text(message)
    expect(page.locator("#focus")).to_be_focused()
    assert page.url.endswith("#48")


def test_AC_1282_3_stale_poll_cannot_replace_selection(page, new_status_decision):
    from playwright.sync_api import expect
    _, link = new_status_decision
    api = FIXTURE_ORIGIN + "/__looks/api"
    stale = []
    page.route(api, lambda route: stale.append(route), times=1)  # the poll that showing Questions starts
    link.click()
    expect(page.get_by_role("heading", name="Preview release")).to_be_visible()
    with page.expect_request_finished(lambda request: request.url == api):
        stale[0].fulfill(json=QUESTIONS)
    expect(page.get_by_role("heading", name="Preview release")).to_be_visible()


# --- page --------------------------------------------------------------------------------------


QUESTIONS = {"open": [{"id": 7, "repo": "brawl", "title": "Pick the arena light", "age_hours": 1, "captures": []}],
             "answered": []}


@pytest.fixture
def page():  # shape: allow browser lifetime and fixture routes
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        with launch_fixture_browser(playwright) as browser:
            with fixture_page(browser, viewport={"width": 390, "height": 800}) as tab:
                tab.route(FIXTURE_ORIGIN + "/__looks/api", lambda route: route.fulfill(json=QUESTIONS))
                origin = FIXTURE_ORIGIN + "/flowstate/"
                serve_assets(tab, origin)
                tab.goto(origin + "index.html")
                yield tab


# --- #1337 U3: prioritized alarms ----------------------------------------------------------------


def alarms(now=NOW):
    return [(a["kind"], a["item_id"]) for a in looks_status.build_status(now)["alarms"]]


def test_AC_1337_U3_1_an_alarm_is_its_kind_and_item_number(home):
    put(home, [item(5, "brawl", "running", owner="")])
    assert looks_status.build_status(NOW)["alarms"] == [{"kind": "unowned_running", "item_id": 5}]


def test_AC_1337_U3_1_no_alarm_means_an_empty_list(home):
    put(home, [item(5, "brawl", "running", owner="lead")])
    assert alarms() == []


@pytest.mark.parametrize("over,quiet", [({"owner": ""}, "unowned_running"),
                                        ({"owner": "lead", "updated": stamp(5)}, "stale_running")])
def test_an_unfinished_prerequisite_does_not_hide_a_quiet_running_item(home, over, quiet):
    put(home, [item(6, "brawl", "queued"), item(5, "brawl", "running", depends_on=[6], **over)])
    assert [a for a in alarms() if a[1] == 5] == [("blocked_running", 5), (quiet, 5)]


def test_an_owned_recent_item_with_an_unfinished_prerequisite_has_no_quiet_alarm(home):
    put(home, [item(6, "brawl", "queued"), item(5, "brawl", "running", owner="lead", depends_on=[6])])
    assert [a for a in alarms() if a[1] == 5] == [("blocked_running", 5)]


@pytest.mark.parametrize("field", ["updated", "started"])
def test_a_ledger_time_that_is_not_one_keeps_the_view_available(home, field):
    put(home, [item(5, "brawl", "running", owner="", **{field: "last week"})])
    assert alarms() == [("unowned_running", 5)]


def verdict(branch, result, hours_ago):
    return {"by": "reviewer", "branch": branch, "verdict": result, "time": stamp(hours_ago)}


def test_AC_1337_U3_1_project_verdicts_raise_review_alarms(home, monkeypatch):
    verdicts = [verdict("brawl-a1", "fail", 5), verdict("brawl-a1", "fail", 4),
                verdict("valley-b1", "fail", 3), verdict("valley-c1", "fail", 2)]
    monkeypatch.setattr(looks_status.observer_sources(), "read_verdicts", lambda *a, **k: verdicts)
    put(home, [item(5, "brawl", "running", owner="lead"), item(6, "valley", "running", owner="lead")])
    assert alarms() == [("repeated_rework", None), ("low_first_review_pass", None)]


def alarm_row(key, priority, kind="high_context"):
    return dict(severity="warning", priority=priority, kind=kind, key=key, item_id=None,
                summary="Words.", next_action="Check.")


@pytest.fixture()
def two_projects(home, monkeypatch):
    """Two project roots (brawl, valley); po_observe returns interleaved priorities per project."""
    per_project = {"brawl": [alarm_row("brawl", 20, "unowned_running"), alarm_row("brawl", 60, "idle_ready_work")],
                   "valley": [alarm_row("valley", 10, "blocked_running"), alarm_row("valley", 40, "stale_running")]}
    seen = []

    def prioritize(data, work, context, now):  # called once per project; `work` holds that project's keys
        (key,) = work
        seen.append(key)
        return per_project[key]
    monkeypatch.setattr(looks_status.po_observe(), "prioritize_alarms", prioritize)
    for name in per_project:
        (home / "Projects" / name).mkdir()
    put(home, [item(5, "brawl", "running", owner="lead"), item(6, "valley", "running", owner="lead")])
    return seen


def test_AC_1337_U3_4_two_real_projects_merge_into_one_global_priority_order(two_projects):
    kinds = [kind for kind, _ in alarms()]
    assert sorted(two_projects) == ["brawl", "valley"]
    assert kinds == ["blocked_running", "unowned_running", "stale_running", "idle_ready_work"]


def test_AC_1337_U3_3_unmatched_verdict_with_unreadable_scope_config_keeps_status_available(home, monkeypatch):
    root = home / "Github" / "game"
    (root / "flowstate.json").write_text("{not valid json", encoding="utf-8")
    monkeypatch.setattr(looks_status.observer_sources(), "read_verdicts",
                        lambda *a, **k: [verdict("unmatched-branch", "fail", 2)])
    put(home, [item(5, "brawl", "running", owner="lead")],
        {"brawl": {"session": "s1", "seen": stamp(1), "path": str(root)}})
    assert list(keys_of(looks_status.build_status(NOW))) == ["game"]
    assert alarms() == [("low_first_review_pass", None)]


def test_an_alarm_kind_outside_the_known_list_is_not_published(home, monkeypatch):
    unknown = alarm_row("brawl", 10, "WiFi key hunter2 at /home/me/notes")
    known = alarm_row("brawl", 20)
    monkeypatch.setattr(looks_status.po_observe(), "prioritize_alarms", lambda *a: [unknown, known])
    (home / "Projects" / "brawl").mkdir()
    put(home, [item(5, "brawl", "running", owner="lead")])
    assert alarms() == [("high_context", None)]
