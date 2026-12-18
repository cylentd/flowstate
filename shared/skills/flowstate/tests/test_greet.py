"""Exercise the greeting from an installed copy, without reading personal data."""
import json
from datetime import datetime, timezone

import pytest
from _fresh_helpers import run, sandbox_env


@pytest.fixture(autouse=True)
def isolated_verdicts(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_LAND_HOME", str(tmp_path / "land data"))
    return tmp_path / "land data" / "verdicts"


def greet(ledger, *args):
    done = ledger("greet", *args)
    assert done.returncode == 0, done.stderr
    assert not done.stderr
    return done.stdout


def test_first_greeting_resolves_repo_store_without_creating_it(ledger, repo):
    store = repo / ".flowstate"
    (repo / "GOALS.md").write_text("## Active\n\n## Done\n### Finished\n", encoding="utf-8")
    assert ledger("store-path").stdout.strip().replace("\\", "/") == store.as_posix()

    output = greet(ledger)

    assert "Active goals\nnone" in output
    assert "project: nothing open" in output
    assert "Open questions\nnone" in output
    assert not store.exists()


def test_missing_observer_sources_are_reported_as_unavailable(ledger):
    output = greet(ledger)

    assert "Telemetry: unavailable" in output
    assert "Reviewer verdicts: unavailable" in output


def test_missing_goals_are_unavailable(ledger):
    assert "Active goals\nunavailable\n" in greet(ledger)


@pytest.mark.parametrize("config", ["{", "[]", '{"scopes": null}', '{"scopes": "app"}'])
def test_malformed_scope_config_marks_flags_unavailable(ledger, repo, config):
    (repo / "flowstate.json").write_text(config, encoding="utf-8")

    output = greet(ledger)

    assert "project: nothing open" in output
    assert "Quality flags\nproject: flags unavailable\n" in output


def test_greet_orders_all_open_items_by_state(ledger):
    for state, title in [("queued", "Queued request"), ("blocked", "Blocked"),
                         ("running", "Running"), ("needs-david", "Needs Owner")]:
        assert ledger("add", "--repo", "project", "--from", "partner", "--state", state,
                      "--title", title).returncode == 0

    brief = greet(ledger).split("Per-key brief\n")[1].split("Open questions\n")[0]

    assert [line.split("[")[1].split("]")[0] for line in brief.splitlines()] == [
        "needs-david", "running", "blocked", "queued"]


def test_greet_keeps_hidden_count_after_compacting_long_item(ledger):
    for index in range(12):
        assert ledger("add", "--repo", "project", "--title", f"Item {index} " + "x" * 300).returncode == 0

    brief = greet(ledger).split("Per-key brief\n")[1].split("Open questions\n")[0].splitlines()

    assert len(brief) == 10
    assert all(len(line) <= 240 for line in brief)
    assert brief[-1].endswith("(+2 more)")


@pytest.fixture(params=["/", "\\"], ids=["posix-config", "windows-config"])
def nested_ledger(request, installed_home, repo, tmp_path):
    home = tmp_path / "fresh home"
    config = home / ".flowstate" / "config.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"store": f"~{request.param}ledger data"}), encoding="utf-8")
    child = repo / "child folder"
    child.mkdir()
    (repo / "GOALS.md").write_text("## Active\n### G7: Ship it\n## Done\n### G6: Finished\n", encoding="utf-8")
    script = installed_home / ".claude" / "skills" / "flowstate" / "scripts" / "flowstate.py"
    env = sandbox_env(home)
    return (lambda *args: run([script, *args], env, child)), home / "ledger data"


def test_first_greeting_from_a_child_uses_configured_path_and_repo_goals(nested_ledger):
    cli, store = nested_ledger
    assert cli("store-path").stdout.strip().replace("\\", "/") == store.as_posix()

    output = greet(cli)

    assert "G7: Ship it" in output
    assert "G6: Finished" not in output
    assert not store.exists()


@pytest.fixture()
def greeting_with_pending_ask(ledger, repo):
    (repo / "flowstate.json").write_text('{"scopes":{"app":{}}}', encoding="utf-8")
    (repo / "GOALS.md").write_text("## Active\n### G1: Launch\n" + "- slice\n" * 40, encoding="utf-8")
    assert ledger("add", "--repo", "app", "--title", "Ship app").returncode == 0
    assert ledger("ask", "1", "--question", "Which locale?").returncode == 0
    assert ledger("add", "--repo", "project", "--title", "Pick color").returncode == 0
    assert ledger("ask", "2", "--question", "Which color?").returncode == 0
    assert ledger("answer", "2", "--text", "Red", "--via", "terminal").returncode == 0

    return greet(ledger)


def test_greeting_keeps_sections_bounded(greeting_with_pending_ask):
    assert len(greeting_with_pending_ask.splitlines()) <= 34
    assert "more" in greeting_with_pending_ask
    assert "app: #1 [needs-david] Ship app" in greeting_with_pending_ask


def test_greeting_shows_only_open_questions(greeting_with_pending_ask):
    questions = greeting_with_pending_ask.split("Open questions\n", 1)[1].split("Quality flags\n", 1)[0]
    assert "1 app" in questions and "Which locale?" in questions
    assert "Which color?" not in questions


def test_greeting_flags_a_key_waiting_for_an_answer(greeting_with_pending_ask):
    assert "app: IDLE" in greeting_with_pending_ask


def test_greeting_distinguishes_a_failed_first_review_from_zero_reviews(ledger, repo, isolated_verdicts):
    (repo / "flowstate.json").write_text('{"scopes":{"app":{}}}', encoding="utf-8")
    isolated_verdicts.mkdir(parents=True)
    (isolated_verdicts / "review.json").write_text(json.dumps({
        "repo": str(repo), "branch": "app-launch", "by": "reviewer", "verdict": "fail",
        "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }), encoding="utf-8")

    output = greet(ledger)

    assert "app: first-review pass rate 0/1" in output
    assert "project: 0 reviewed" in output
    assert "Reviewer verdicts: unavailable" not in output


def test_ac_1337_u2_2_greeting_leads_with_path_free_action(ledger):
    assert ledger("add", "--repo", "project", "--title", r"C:\Users\Private\title").returncode == 0

    output = greet(ledger)

    assert output.split("Active goals\n", 1)[0] == (
        "Lead alarms\nproject | Item #1 is ready and the Lead has no recorded work in motion. "
        "Confirm the Lead is idle, then start item #1.\n")


def test_ac_1337_u2_4_empty_greeting_has_no_alarm_section(ledger):
    assert "Lead alarms" not in greet(ledger)
