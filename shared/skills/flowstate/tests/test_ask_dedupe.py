"""One decision reaches the user once (#2139): a repeated open ask is refused, and a bundle names what it replaces."""
import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from _ea_helpers import release_world
from flowstate_core.conductor_registry import ROOT_MARK
from flowstate_core.store import project_identity

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("ask_dedupe_cli", SCRIPTS / "flowstate.py")
flowstate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(flowstate)

SHA, OTHER_SHA = "a" * 40, "b" * 40
QUESTION = "Push the branch? a) yes b) no"
RELEASE = ("--decision", "prod-release", "--candidate", SHA)
MESSAGE = ("--decision", "external-message")
LIMIT = ("--decision", "limit-change", "--candidate", SHA)


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    for key in ("HOME", "USERPROFILE", "FLOWSTATE_DIR"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setenv("T3CODE_THREAD_ID", "lead")
    monkeypatch.delenv("CLAUDE_CONDUCTOR", raising=False)
    lead = dict(session="t3:lead", seen=datetime.now(timezone.utc).isoformat())
    rows = [dict(id=n, repo=repo, title=f"item {n}", state="running", note="", branch="")
            for n, repo in ((1, "app"), (2, "app"), (3, "app"), (4, "tool"))]
    (tmp_path / "ledger.json").write_text(
        json.dumps(dict(items=rows, conductors=dict(app=lead, tool=lead))), encoding="utf-8")
    return tmp_path


@pytest.fixture
def release_ready(sandbox, monkeypatch):
    """A release ask is filed from the checkout `app` is bound to."""
    project = sandbox / "project"
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    monkeypatch.chdir(project)
    data = json.loads((sandbox / "ledger.json").read_text(encoding="utf-8"))
    data["conductors"]["app"].update(project_binding=project_identity(project), root=ROOT_MARK)
    (sandbox / "ledger.json").write_text(json.dumps(data), encoding="utf-8")
    release_world(monkeypatch, sandbox, sandbox, {"app": project})


def ask(item, *flags, question=QUESTION):
    return flowstate.main(["ask", str(item), "--question", question, *flags])


def item(folder, number):
    rows = json.loads((folder / "ledger.json").read_text(encoding="utf-8"))["items"]
    return next(row for row in rows if row["id"] == number)


@pytest.mark.parametrize("flags", [(), MESSAGE, (*MESSAGE, "--candidate", SHA), LIMIT])
def test_identical_ask_on_another_item_names_the_open_one(sandbox, capsys, flags):
    ask(1, *flags)
    code = ask(2, *flags, question="Push the  branch?\na) yes b) no")
    assert (code, item(sandbox, 2)["state"]) == (2, "running")
    assert "#1 already has this ask open" in capsys.readouterr().err


@pytest.mark.usefixtures("release_ready")
def test_same_commit_release_in_other_words_is_one_decision(sandbox, capsys):
    ask(1, *RELEASE)
    assert ask(2, *RELEASE, question="Ship it?") == 2
    assert "#1 already has this ask open" in capsys.readouterr().err


@pytest.mark.parametrize("first, second", [
    (RELEASE, ("--decision", "prod-release", "--candidate", OTHER_SHA)),
    ((*MESSAGE, "--candidate", SHA), (*MESSAGE, "--candidate", OTHER_SHA)),
    (MESSAGE, ("--decision", "destructive-action")),
    ((), ("--options", '[{"key": "a", "text": "Delete it"}]')),
])
@pytest.mark.usefixtures("release_ready")
def test_a_different_decision_or_commit_is_asked(sandbox, first, second):
    ask(1, *first)
    assert (ask(2, *second), item(sandbox, 2)["state"]) == (0, "needs-david")


@pytest.mark.parametrize("flags", [("--question", "Raise the other limit?"),
                                   ("--options", '[{"key": "a", "text": "Raise it"}]')])
def test_another_limit_change_on_the_same_commit_is_asked(sandbox, flags):
    ask(1, *LIMIT)
    assert ask(2, *LIMIT, *flags) == 0


def test_similar_wording_is_asked(sandbox):
    ask(1, *MESSAGE, question="Email Ann?")
    assert ask(2, *MESSAGE, question="Email Bob?") == 0


def test_another_scope_is_asked(sandbox):
    ask(1)
    assert ask(4) == 0


def test_items_on_different_branches_are_asked(sandbox):
    flowstate.main(["set", "1", "--branch", "one"])
    flowstate.main(["set", "2", "--branch", "two"])
    ask(1)
    assert ask(2) == 0


@pytest.mark.usefixtures("release_ready")
def test_the_same_item_may_be_asked_again(sandbox):
    ask(1, *RELEASE)
    assert ask(1, *RELEASE) == 0


def test_an_answered_ask_does_not_block_a_new_one(sandbox):
    ask(1)
    with_answer = json.loads((sandbox / "ledger.json").read_text(encoding="utf-8"))
    with_answer["items"][0].update(answer="yes", state="queued")
    (sandbox / "ledger.json").write_text(json.dumps(with_answer), encoding="utf-8")
    assert ask(2) == 0


def test_replaces_takes_the_old_asks_off_the_user(sandbox):
    ask(1, question="Push one?")
    ask(2, question="Push two?")
    ask(3, "--replaces", "1", "--replaces", "2", question="Push both as one PR?")
    old = item(sandbox, 1)
    assert (old["state"], old["replaced_by"], old["note"]) == ("blocked", 3, "ask replaced by #3")
    assert [item(sandbox, n)["state"] for n in (2, 3)] == ["blocked", "needs-david"]


def test_an_ask_cannot_replace_itself(sandbox, capsys):
    ask(1)
    assert ask(1, "--replaces", "1") == 2
    assert "an ask cannot replace itself" in capsys.readouterr().err


@pytest.mark.parametrize("old, new", [
    (RELEASE, ("--decision", "destructive-action")),
    (MESSAGE, RELEASE),
    ((), MESSAGE),
])
@pytest.mark.usefixtures("release_ready")
def test_replaces_refuses_another_approval_kind(sandbox, capsys, old, new):
    ask(1, *old)
    assert ask(2, *new, "--replaces", "1", question="Bundle?") != 0
    assert "only an ask of the same approval kind replaces it" in capsys.readouterr().err
    assert [item(sandbox, n)["state"] for n in (1, 2)] == ["needs-david", "running"]


@pytest.mark.parametrize("old, new", [
    (RELEASE, ("--decision", "prod-release", "--candidate", OTHER_SHA)),
    ((), ()),
])
@pytest.mark.usefixtures("release_ready")
def test_replaces_allows_the_same_approval_kind(sandbox, old, new):
    ask(1, *old)
    assert ask(2, *new, "--replaces", "1", question="Bundle?") == 0


@pytest.mark.usefixtures("release_ready")
def test_replaces_allows_the_same_decision_to_move_items(sandbox):
    ask(1, *RELEASE)
    assert ask(2, *RELEASE, "--replaces", "1") == 0


@pytest.mark.parametrize("target, message", [
    ("3", "#3 has no open ask"),
    ("4", "#4 belongs to tool"),
    ("1", "#1 is an owner-hard-gate"),
])
def test_replaces_refuses_and_changes_nothing(sandbox, capsys, target, message):
    ask(1, *MESSAGE, question="Email Ann?")
    ask(4, question="Other scope?")
    code = ask(2, "--replaces", target, question="Bundle?")
    assert code != 0 and message in capsys.readouterr().err
    assert [item(sandbox, n)["state"] for n in (1, 2, 4)] == ["needs-david", "running", "needs-david"]
