"""Offline tests for #1308: Project Dashboard, Quota & Burn, and 3-tab Flowstate integration.

Run: python -m pytest scripts/test_looks_dashboard.py
"""
import json
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest

import test_looks_api as api_tests
from looks_browser_fixture import FIXTURE_ORIGIN, fixture_page, launch_fixture_browser, serve_assets

sys.path.insert(0, api_tests.HERE)
import looks_api  # noqa: E402
import looks_dashboard  # noqa: E402
from devserver import CODE_FILES  # noqa: E402

NOW = datetime(2026, 12, 4, 18, 0, 0, tzinfo=timezone.utc)
def stamp(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).isoformat(timespec="seconds").replace("+00:00", "Z")


def item(item_id, repo="calendar", state="landed", kind="story", **over):
    base = api_tests.item(item_id, repo=repo, state=state, started=stamp(48), updated=stamp(2), question="")
    base["kind"] = kind
    base.update(over)
    return base


def attempt(task_id, stage, started_h, delivered_h, *, repo="calendar", provider="codex",
            model="gpt-6.2-sol", outcome="accepted", tokens=100_000, rev="a1b2c3d4",
            thread="w1", closed_h=None):
    closed = closed_h if closed_h is not None else delivered_h
    return {
        "task": str(task_id), "stage": stage, "kind": stage, "provider": provider, "model": model,
        "expected": {"repo": "/repo/fieldnotes", "revision": rev, "scope": repo},
        "observed": {"repo": "/repo/fieldnotes", "revision": rev, "scope": repo},
        "started": stamp(started_h),
        "delivered": stamp(delivered_h) if delivered_h is not None else None,
        "closed": stamp(closed) if closed is not None else None,
        "outcome": outcome, "tokens": tokens,
        "delivered_thread": f"thread:delegated-task:{thread}" if thread else "",
    }


def write_ledger(home, items, attempts=None, conductors=None):
    payload = {"items": list(items), "attempts": attempts or {}, "conductors": conductors or {}}
    (home / "store" / "ledger.json").write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture()
def dash_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path


@pytest.fixture()
def dash_home(dash_profile, monkeypatch):
    for folder in ("Projects", "Github", "store"):
        (dash_profile / folder).mkdir()
    monkeypatch.setenv("AGENT_CONDUCTOR_DIR", str(dash_profile / "store"))
    monkeypatch.setattr(looks_api, "HOME_DIR", str(dash_profile))
    root = dash_profile / "Github" / "fieldnotes"
    root.mkdir()
    (root / "flowstate.json").write_text(
        json.dumps({"scopes": {"calendar": {"title": "Calendar, schedule"}, "search": {"title": "Search"}}}),
        encoding="utf-8",
    )
    return dash_profile


def _verdict(verdict, head, hours_ago, panel=False):
    return {"verdict": verdict, "by": "reviewer", "head": head, "time": stamp(hours_ago), "repo": "/repo/fieldnotes", "panel": panel}


@pytest.fixture()
def verdict_ledger(dash_home):
    items = [
        item(10, kind="goal", state="running", title="Calendar release"), item(11, kind="epic", state="running", parent=10, title="Week view"),
        item(101, state="landed", parent=11, landed_at=stamp(4), asked_at=stamp(8), answered_at=stamp(7), answer="yes"),
        item(102, state="landed", parent=11, landed_at=stamp(6)), item(103, state="landed", parent=11, updated=""),
        item(42, state="needs-david", parent=11, question="Private C:/Users/secret/file.txt", status_summary={"question": "Pick starting week?"}),
    ]
    rev = lambda tid, s, d, r: attempt(tid, "review", s, d, rev=r, provider="claude", model="claude-sonnet-4-6")
    attempts = {"b-101": attempt(101, "build", 10, 8, rev="rev101a"), "r-101-fail": rev(101, 8, 7, "rev101a"),
                "b-101-fix": attempt(101, "build", 7, 6, rev="rev101b"), "r-101-pass": rev(101, 6, 5, "rev101b"),
                "r-102-pass": rev(102, 9, 8, "rev102a"), "r-panel-only": rev(104, 12, 11, "revpanel")}
    verdicts = [_verdict("fail", "rev101a", 7.5), _verdict("pass", "rev101b", 5.5), _verdict("pass", "rev102a", 8.5),
                _verdict("fail", "revpanel", 11.5, panel=True), _verdict("fail", "rev102a", 20)]
    write_ledger(dash_home, items, attempts, {"calendar": {"session": "s1", "seen": stamp(1)}})
    return attempts, verdicts


@pytest.fixture()
def quota_ledger(dash_home):
    items = [item(101, state="landed", landed_at=stamp(3)), item(102, state="landed", landed_at=stamp(72))]
    attempts = {
        "a1": attempt(101, "build", 6, 5, model="gpt-6.2-sol", tokens=200_000, outcome="accepted"),
        "a2": attempt(101, "review", 5, 4, model="gpt-6.2-sol", tokens=100_000, outcome="accepted", rev="r101f"),
        "a3": attempt(101, "build", 4, 3.5, model="gpt-6.2-sol", tokens=150_000, outcome="accepted", rev="r101p"),
        "a4": attempt(101, "qa", 3.5, 3.2, model="gpt-6.2-sol", tokens=None, outcome="failed"),
        "a5": attempt(101, "design", 3.2, None, model="gpt-6.2-sol", tokens=None, outcome="open", closed_h=None),
        "a6": attempt(102, "build", 80, 78, provider="claude", model="claude-sonnet-4-6", tokens=300_000, outcome="accepted"),
    }
    verdicts = [{"verdict": "fail", "by": "reviewer", "head": "r101f", "time": stamp(4.5), "repo": "/repo/fieldnotes", "panel": False}]
    write_ledger(dash_home, items, attempts)
    return verdicts


@pytest.fixture()
def packaged_dashboard(dash_home, monkeypatch):
    repo = Path(__file__).resolve().parents[1]
    package = dash_home / ".agents" / "devserver"
    package.mkdir(parents=True)
    for name in CODE_FILES:
        shutil.copy2(repo / "scripts" / name, package / name)
    job = dash_home / ".agent-config-code"
    (job / "scripts").mkdir(parents=True)
    shutil.copy2(repo / "scripts" / "conductor-ledger.py", job / "scripts")
    skill = Path("shared/skills/flowstate/scripts")
    shutil.copytree(repo / skill, job / skill, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setenv("FLOWSTATE_DIR", str(dash_home / "store"))
    write_ledger(dash_home, [item(1, state="landed", landed_at=stamp(2))])
    return package


# --- Backend & Contract Tests ------------------------------------------------------------------


def test_AC_1308_1_dashboard_metrics_joins_goals_and_throughput(verdict_ledger):
    _, verdicts = verdict_ledger
    payload = looks_dashboard.build_dashboard(NOW, verdicts=verdicts)
    metrics = payload["metrics"]
    assert (metrics["throughput"]["dated_landed_count"], metrics["throughput"]["undated_landed_count"]) == (2, 1)
    assert metrics["throughput"]["day"]["count"] is None
    assert metrics["goals"]["calendar"]["goal-10"]["scope_count"] == 4
    assert metrics["launch_blockers"] == [{"key": "calendar", "item_id": 42, "category": "approval"}]
    assert "Pick starting week?" not in json.dumps(payload)


def test_AC_1308_1_exact_head_verdict_join_ignores_panel_and_out_of_window(verdict_ledger):
    attempts, verdicts = verdict_ledger
    payload = looks_dashboard.build_dashboard(NOW, verdicts=verdicts)
    assert payload["metrics"]["review"]["first_pass"] == {"count": 1, "sample_count": 2, "unknown_count": 0, "rate": 0.5}
    assert payload["metrics"]["review"]["rework"] == {"count": 1, "sample_count": 2, "unknown_count": 0, "rate": 0.5}
    assert "r-panel-only" not in looks_dashboard.join_review_verdicts(attempts, verdicts, looks_api.parse_time)


def test_AC_1308_1_quota_burn_24h_tracks_tokens_stages_and_warnings(quota_ledger):
    qb24 = looks_dashboard.build_dashboard(NOW, verdicts=quota_ledger)["quota_burn"]["24h"]
    stages = {s["stage"]: s for s in qb24["by_stage"]}
    assert (qb24["total_runs"], qb24["recorded_token_runs"], qb24["total_recorded_tokens"]) == (5, 3, 450_000)
    assert qb24["runs_per_landed_story"]["value"] == 5.0
    assert qb24["failure"] == {"count": 1, "sample_count": 4, "unknown_count": 1, "rate": 0.25}
    assert (stages["design"]["recorded_tokens"], stages["qa"]["recorded_tokens"]) == (None, None)
    assert {w["code"] for w in qb24["warnings"]} == {"model_concentration", "high_rework"}


def test_AC_1308_1_quota_burn_7d_includes_older_runs_and_landings(quota_ledger):
    qb7d = looks_dashboard.build_dashboard(NOW, verdicts=quota_ledger)["quota_burn"]["7d"]
    assert (qb7d["total_runs"], qb7d["total_recorded_tokens"]) == (6, 750_000)
    assert qb7d["runs_per_landed_story"]["value"] == 3.0


def test_AC_1308_1_absent_denominators_and_unknown_tokens_never_fabricate_zeros(dash_home):
    write_ledger(dash_home, [], {"u1": attempt(99, "build", 2, None, tokens=None, outcome="open", closed_h=None)})
    qb24 = looks_dashboard.build_dashboard(NOW, verdicts=[])["quota_burn"]["24h"]
    assert qb24["total_runs"] == 1
    assert qb24["total_recorded_tokens"] is None
    assert qb24["runs_per_landed_story"]["value"] is None
    assert (qb24["rework"]["rate"], qb24["failure"]["rate"]) == (None, None)


def test_AC_1308_1_dashboard_omits_private_fields_and_enforces_trusted_origin(dash_home):
    items = [
        item(10, kind="goal", state="running", title="Ship C:/Users/Private/secret.md"),
        item(42, state="needs-david", title="PRIVATE_TITLE", question="PRIVATE_QUESTION", note="PRIVATE_NOTE"),
    ]
    write_ledger(dash_home, items)
    serialized = json.dumps(looks_dashboard.build_dashboard(NOW, verdicts=[]))
    assert not any(secret in serialized for secret in ("PRIVATE_TITLE", "PRIVATE_QUESTION", "PRIVATE_NOTE", "C:/Users/Private"))
    handler = Mock(path="/__looks/live", headers={"Host": "foreign.invalid"}, command="GET", wfile=BytesIO())
    looks_api.handle(handler, "GET")
    assert handler.send_response.call_args.args[0] == 403


def test_AC_1308_3_packaged_devserver_serves_dashboard(packaged_dashboard):
    script = (
        "import json, sys; from types import SimpleNamespace; sys.path.insert(0, sys.argv[1]); import looks_api; "
        "looks_api.send_json = lambda h, c, p: print(json.dumps([c, [i['id'] for i in p['items']]])); "
        "looks_api.handle(SimpleNamespace(path='/__looks/snapshot', headers={'Host': 'localhost'}), 'GET')"
    )
    result = subprocess.run([sys.executable, "-I", "-c", script, str(packaged_dashboard)],
                            capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [200, [1]]


# --- Offline Browser / Playwright Integration Tests --------------------------------------------


QUESTIONS_FIXTURE = {
    "generated": "2026-12-04T18:00:00Z",
    "open": [{
        "id": 42, "repo": "calendar", "project": "fieldnotes",
        "game": {"key": "calendar", "name": "Calendar", "slot": 1},
        "title": "Starting week for Calendar", "question": "Which day starts the week?",
        "options": [{"key": "a", "text": "Monday", "effect": "", "cost": "", "recommended": True, "why": ""},
                    {"key": "b", "text": "Sunday", "effect": "", "cost": "", "recommended": False, "why": ""}],
        "age_hours": 2, "captures": [],
    }],
    "answered": [],
}
@pytest.fixture
def app_page():  # shape: allow offline browser lifetime and fixture routes
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        with launch_fixture_browser(playwright) as browser:
            with fixture_page(browser, viewport={"width": 1280, "height": 900}) as page:
                page.route(FIXTURE_ORIGIN + "/__looks/api", lambda r: r.fulfill(json=QUESTIONS_FIXTURE))
                page.route(FIXTURE_ORIGIN + "/__looks/snapshot", lambda r: r.abort())
                serve_assets(page, FIXTURE_ORIGIN + "/flowstate/")
                yield page


def test_AC_1308_2_draft_survives_tab_switch_and_hidden_shortcut_cannot_send(app_page):  # shape: allow browser journey
    from playwright.sync_api import expect
    page = app_page
    posted = []
    page.route(FIXTURE_ORIGIN + "/__looks/answer", lambda r: (posted.append(r.request.post_data), r.fulfill(json={"results": [], "woken": []})))
    page.goto(FIXTURE_ORIGIN + "/flowstate/index.html#42")
    choice = page.get_by_role("button", name="a Monday")
    choice.click()
    expect(choice).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="Project Dashboard").click()
    expect(page.locator("#cart")).to_be_hidden()
    page.keyboard.press("Control+Enter")
    page.get_by_role("link", name="Lead Status").click()
    page.keyboard.press("Control+Enter")
    assert posted == []
    page.get_by_role("link", name="Questions").click()
    expect(choice).to_have_attribute("aria-pressed", "true")


# --- #1436 AC2, AC3, AC4: Real landings, Antigravity tokens, and Dashboard de-clutter -----------


_AG_THREAD_JSON = json.dumps({
    "nativeThreadRef": {"nativeId": "conv-ag-1", "strength": "strong"},
    "contextUsage": {"usedTokens": 65000, "maxTokens": 1048576},
})
_AG_STEP = {"step_index": 1, "type": "PLANNER_RESPONSE", "model": "gemini-4-neon",
            "input_tokens": 10000, "cache_read_tokens": 50000, "output_tokens": 2000}


@pytest.fixture()
def ag_token_home(dash_home):
    import sqlite3
    db = dash_home / ".t3/userdata/statev2.sqlite"
    db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE orchestration_v2_projection_provider_threads (provider TEXT, thread_id TEXT, payload_json TEXT)")
        con.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES (?, ?, ?)",
                    ("antigravity", "thread:delegated-task:ag-1", _AG_THREAD_JSON))
    tr = dash_home / ".t3/userdata/providers/antigravity/acct/antigravity-acp/brain/conv-ag-1/.system_generated/logs/transcript.jsonl"
    tr.parent.mkdir(parents=True, exist_ok=True)
    tr.write_text(json.dumps({**_AG_STEP, "created_at": stamp(1)}) + "\n", encoding="utf-8")
    write_ledger(dash_home, [item(101, state="landed", updated=stamp(1))],
                 {"ag-run-1": attempt(101, "build", 2, 1, provider="antigravity", model="gemini-4-neon", tokens=None, thread="ag-1")})
    return dash_home


def test_AC_1436_2_landed_items_without_landed_at_use_updated_and_populate_cycle_and_throughput(dash_home):
    items = [item(201, state="landed", updated=stamp(3)), item(202, state="landed", updated=stamp(28)),
             item(203, state="landed", updated="")]
    attempts = {"b-201": attempt(201, "build", 6, 4, rev="rev201"), "r-201": attempt(201, "review", 4, 3.5, rev="rev201")}
    write_ledger(dash_home, items, attempts, {"calendar": {"session": "s1", "seen": stamp(0.5)}})
    payload = looks_dashboard.build_dashboard(NOW, verdicts=[])
    tp = payload["metrics"]["throughput"]
    assert (tp["dated_landed_count"], tp["undated_landed_count"], tp["day"]["verified_count"]) == (2, 1, 1)
    assert (payload["metrics"]["cycle"]["story_count"], payload["metrics"]["cycle"]["stage_sample_counts"]["build"]) == (2, 1)
    assert payload["quota_burn"]["24h"]["runs_per_landed_story"]["verified_landed_stories"] == 1


def test_AC_1436_3_quota_burn_resolves_antigravity_tokens_from_t3_store(ag_token_home):
    qb24 = looks_dashboard.build_dashboard(NOW, verdicts=[])["quota_burn"]["24h"]
    assert (qb24["recorded_token_runs"], qb24["total_recorded_tokens"]) == (1, 62000)
    assert (qb24["by_provider_model"][0]["provider"], qb24["by_provider_model"][0]["recorded_tokens"]) == ("antigravity", 62000)
