"""Exercise aged asks through the installed CLI and prompt hook."""
import json
import subprocess
import sys

import pytest
from _fresh_helpers import run, sandbox_env

OLD = "2000-01-01T00:00:00Z"
RECENT = "2020-01-01T00:00:00Z"
THREAD = "coordinator-thread"


def item(number, question, **fields):
    base = {"id": number, "repo": "project", "title": f"Ask {number}", "from": "",
            "state": "needs-david", "question": question, "updated": RECENT}
    return dict(base, **fields)


@pytest.fixture
def user_ledger(repo, tmp_path):
    home = tmp_path / "user"
    config = home / ".flowstate" / "config.json"
    config.parent.mkdir(parents=True)
    path = repo / ".flowstate" / "ledger.json"
    path.parent.mkdir()

    def seed(items, **settings):
        config.write_text(json.dumps(dict(store="repo", **settings)), encoding="utf-8")
        path.write_text(json.dumps({"items": items,
                                   "coordinators": {f"t3:{THREAD}": {"root": "--david"[2:]}},
                                   "conductors": {"project": {"session": "t3:lead-thread"}}}), encoding="utf-8")

    return home, seed, path


@pytest.fixture
def aged_store(installed_home, repo, user_ledger):
    home, seed, path = user_ledger
    skill = installed_home / ".claude" / "skills" / "flowstate"

    def invoke(*args, hook_env=None):
        env = sandbox_env(home)
        if hook_env is None:
            return run([skill / "scripts" / "flowstate.py", *args], env, repo)
        return subprocess.run([sys.executable, str(skill / "hooks" / "aged_questions.py")],
                              env=dict(env, **hook_env), cwd=repo, input="{}", capture_output=True, encoding="utf-8")

    return seed, invoke, path


def test_reasking_records_a_fresh_timestamp(aged_store):
    seed, invoke, path = aged_store
    seed([item(1, "Old question?", asked_at=OLD)])

    result = invoke("ask", "1", "--question", "New question?")

    assert result.returncode == 0, result.stderr
    saved = json.loads(path.read_text(encoding="utf-8"))["items"][0]
    assert saved["asked_at"] == saved["updated"]
    assert saved["asked_at"] > OLD


def test_cli_orders_asks_and_ignores_answered_or_inactive_items(aged_store):
    seed, invoke, _ = aged_store
    seed([item(2, "Legacy ask?"), item(1, "  Which\n locale? " + "x" * 300, asked_at=OLD),
          item(3, "Answered?", answer="Yes"), item(4, "Closed?", state="queued")])

    result = invoke("aged-questions")

    assert result.returncode == 0, result.stderr
    first, second = result.stdout.splitlines()
    assert first.startswith("1 project") and first.split()[2].endswith("d")
    assert "Which locale?" in first and len(first) <= 240 and first.endswith("...")
    assert second.startswith("2 project") and second.endswith("Legacy ask?")


def test_cli_override_and_greet_share_the_user_threshold(aged_store):
    seed, invoke, _ = aged_store
    seed([item(1, "Which locale?", asked_at=OLD)], ask_age_hours=1_000_000)
    hidden = invoke("aged-questions")
    before = invoke("greet")

    shown = invoke("aged-questions", "--hours", "0")
    seed([item(1, "Which locale?", asked_at=OLD)], ask_age_hours=0)
    after = invoke("greet")

    assert all(result.returncode == 0 for result in (hidden, before, shown, after))
    assert hidden.stdout == "" and "Which locale?" in shown.stdout
    assert "Open questions\n1 project \u00b7 Which locale?\n" in before.stdout
    assert "Open questions\n1 project \u00b7 Which locale? (" in after.stdout


@pytest.mark.parametrize("hours", ["not a number", -1])
def test_greet_warns_and_uses_default_for_invalid_user_threshold(aged_store, hours):
    seed, invoke, _ = aged_store
    seed([item(1, "Which locale?", asked_at=OLD)], ask_age_hours=hours)

    result = invoke("greet")

    assert result.returncode == 0, result.stderr
    assert "Open questions\n1 project \u00b7 Which locale? (" in result.stdout
    assert result.stderr.splitlines() == [
        "warning: ask_age_hours must be a finite non-negative number of hours; using default (4 hours)"
    ]


@pytest.mark.parametrize(("hours", "error"), [
    ("bad", "argument --hours: invalid float value"),
    ("-1", "--hours must be a finite non-negative number of hours"),
])
def test_cli_rejects_invalid_explicit_threshold(aged_store, hours, error):
    seed, invoke, _ = aged_store
    seed([item(1, "Which locale?", asked_at=OLD)])

    result = invoke("aged-questions", "--hours", hours)

    assert result.returncode == 2
    assert result.stdout == ""
    assert error in result.stderr


@pytest.mark.parametrize("env", [{"T3CODE_THREAD_ID": THREAD}, {"T3CODE_THREAD_ID": "lead-thread"},
                                 {"CLAUDE_CONDUCTOR": "project"}, {"T3CODE_THREAD_ID": "other"}])
def test_hook_only_shows_bounded_context_to_registered_coordinator(aged_store, env):
    seed, invoke, _ = aged_store
    seed([item(number, f"Question {number}?", asked_at=OLD) for number in range(1, 11)])

    result = invoke(hook_env=env)

    assert result.returncode == 0 and result.stderr == ""
    if env.get("T3CODE_THREAD_ID") != THREAD:
        assert result.stdout == ""
        return
    output = json.loads(result.stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == "UserPromptSubmit"
    lines = output["additionalContext"].splitlines()
    assert len(lines) == 8
    assert "Question 1?" in lines[0] and lines[-1] == "... 3 more"


@pytest.mark.parametrize(("count", "shown", "overflow"), [(8, 8, []), (9, 7, ["... 2 more"])])
def test_registered_hook_caps_at_eight_lines_only_on_overflow(aged_store, count, shown, overflow):
    seed, invoke, _ = aged_store
    seed([item(number, f"Question {number}?", asked_at=OLD) for number in range(1, count + 1)])

    result = invoke(hook_env={"T3CODE_THREAD_ID": THREAD})

    assert result.returncode == 0 and result.stderr == ""
    lines = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"].splitlines()
    assert [line.split(" \u00b7 ")[-1] for line in lines] == [
        *(f"Question {number}?" for number in range(1, shown + 1)), *overflow
    ]


@pytest.mark.parametrize("bad_ledger", [False, True])
def test_registered_hook_is_silent_without_aged_asks_or_on_error(aged_store, bad_ledger):
    seed, invoke, path = aged_store
    seed([item(1, "Too soon?", asked_at=OLD)], ask_age_hours=1_000_000)
    if bad_ledger:
        path.write_text("{", encoding="utf-8")

    result = invoke(hook_env={"T3CODE_THREAD_ID": THREAD})

    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
