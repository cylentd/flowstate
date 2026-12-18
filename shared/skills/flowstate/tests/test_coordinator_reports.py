"""A routine Lead report reaches the current Coordinator without a T3 turn."""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_live_lead_delivery import checkout, cli, ledger_file, seed  # noqa: F401


REPORT = "#1251 stopped at the service-tier gate. Status only."


@pytest.fixture
def registered(cli):
    assert cli("hello", "--repo", "app", "--session", "Lead t3:lead").returncode == 0
    assert cli("coordinator", "--session", "Coordinator t3:old", "--repo", "app").returncode == 0
    assert cli("add", "--repo", "app", "--title", "Show token usage").returncode == 0
    return cli


def send_status(cli):
    return cli("coordinator-report", "1", "--text", REPORT, thread="lead").returncode


def test_concurrent_status_only_reports_are_stored_once_and_follow_the_coordinator_binding(registered):
    with ThreadPoolExecutor() as pool:
        results = list(pool.map(send_status, (registered, registered)))
    assert results == [0, 0]
    assert registered("coordinator", "--session", "Coordinator t3:new", "--repo", "app").returncode == 0
    old = registered("coordinator-reports", thread="old")
    current = registered("coordinator-reports", thread="new")
    assert json.loads(old.stdout) == []
    assert json.loads(current.stdout) == [{"item": 1, "scope": "app", "text": REPORT}]


def test_changed_report_remains_available(registered):
    assert send_status(registered) == 0
    changed = registered("coordinator-report", "1", "--text", "The branch passed tests.", thread="lead")
    assert changed.returncode == 0, changed.stderr
    result = registered("coordinator-reports", thread="old")
    assert json.loads(result.stdout) == [{"item": 1, "scope": "app", "text": "The branch passed tests."}]


def test_wrong_thread_cannot_replace_the_current_leads_report(registered):
    result = registered("coordinator-report", "1", "--text", REPORT, thread="retired")

    assert result.returncode == 2
    assert "only the current Lead for app can record this report" in result.stderr
    assert "coordinator_report" not in json.loads(ledger_file(registered).read_text())["items"][0]


def test_an_actionable_ask_still_resolves_the_live_coordinator_address(registered):
    ask = registered("ask", "1", "--question", "Which branch should land?")
    route = registered("coordinator-for", "--repo", "app")

    assert ask.returncode == 0, ask.stderr
    assert route.stdout == "coordinator: t3:old\n"


def test_ac1_move_changes_only_the_selected_items_repo(cli):
    seed(cli, items=[{"id": 1, "repo": "app", "title": "Move me"}, {"id": 2, "repo": "app", "from": "app"}],
         conductors={"app": {"session": "t3:lead"}}, aliases={"legacy": "docs"})
    path = ledger_file(cli)
    expected = json.loads(path.read_bytes())
    expected["items"][0]["repo"] = "docs"

    result = cli("move", "1", "--repo", "legacy")

    assert result.returncode == 0, result.stderr
    assert json.loads(path.read_bytes()) == expected


@pytest.mark.parametrize(("item", "key", "reason"), [
    ("2", "app", "no item with id 2"),
    ("1", " ", "repo key is empty"),
    ("1", "path/app", "looks like a path"),
])
def test_ac1_move_rejects_bad_input_without_writing(cli, item, key, reason):
    seed(cli, items=[{"id": 1, "repo": "app"}])
    path = ledger_file(cli)
    before = path.read_bytes()

    result = cli("move", item, "--repo", key)

    assert result.returncode == 2
    assert reason in result.stderr
    assert path.read_bytes() == before


def test_ac2_report_under_another_scope_names_the_move_command(registered):
    assert registered("add", "--repo", "docs", "--title", "Wrong scope").returncode == 0
    path = ledger_file(registered)
    before = path.read_bytes()

    result = registered("coordinator-report", "2", "--text", REPORT, thread="lead")

    assert result.returncode == 2
    assert "only the current Lead for docs can record this report" in result.stderr
    assert "fix:" in result.stderr and "move 2 --repo" in result.stderr
    assert path.read_bytes() == before
