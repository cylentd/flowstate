"""#1032: `attempt-start --brief FILE` refuses a worker brief that would misdirect the worker."""
import argparse
import json
import subprocess
import sys
from datetime import date

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate_core import attempt_receipts, brief_lint  # noqa: E402
from flowstate_core.conductor_registry import Fail  # noqa: E402

ATTEMPT = "1032-build-1"
REVISION = "117f2a6ab56b6397200cb8ad99f78f1eb0c30c9e"
STALE = "0123456789abcdef0123456789abcdef01234567"
CONTEXT = f"Start at {REVISION}. Edit shared/skills/lead/reference/qa.md."


def brief(attempt, *lines):
    """A worker brief that names its own attempt, followed by the given lines."""
    return "\n".join([f"Attempt {attempt}: build it.", *lines])


def lint(extra, kind="build", others=("902-r1", "950")):
    return brief_lint.problems(brief(ATTEMPT, CONTEXT, extra), ATTEMPT, others, kind, REVISION)


def test_clean_brief_has_no_problem():
    assert lint("") == []


@pytest.mark.parametrize("extra", [
    "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>", "Mail <first.last+tag@sub.example.org> after.",
    "Read <http://127.0.0.1:8000/mount/> first.", "Read <https://example.org/a?b=1#c> first.",
])
def test_angle_wrapped_email_or_web_url_is_allowed(extra):
    assert lint(extra) == []


@pytest.mark.parametrize("found", ["<user@host>", "<the https://example.org link>", "<ftp://example.org>"])
def test_angle_text_that_is_not_an_email_or_web_url_is_a_problem(found):
    assert lint(f"Send to {found} now.") == [f"angle-bracket placeholder: {found}"]


@pytest.mark.parametrize("extra, kind, line", [
    ("Write to <tmp> first.", "build", "angle-bracket placeholder: <tmp>; fix: write the real value, "
     "or put HTML in backticks"),
    ("See x/notes.md now.", "build", "one-letter path: x/; fix: write the full path"),
    ("Set FLOWSTATE_DIR first.", "build", "FLOWSTATE_DIR in a build brief; fix: remove it; only a qa brief "
     "may name it"),
    (f"FLOWSTATE_DIR for {ATTEMPT}", "qa", f"FLOWSTATE_DIR on the {ATTEMPT} line: its receipt is in the real "
     "ledger; fix: move FLOWSTATE_DIR to a line without the attempt ID"),
    ("Then close 902-r1.", "build", "another attempt's ID: 902-r1; fix: remove it or describe that attempt "
     "in words"),
    (f"Was {STALE}.", "build", f"stale revision: {STALE}; fix: use the expected HEAD {REVISION}"),
])
def test_each_refused_finding_ends_with_its_fix_hint(tmp_path, extra, kind, line):
    path = tmp_path / "brief.md"
    path.write_text(brief(ATTEMPT, extra), encoding="utf-8")

    with pytest.raises(Fail) as caught:
        brief_lint.require(path, ATTEMPT, ("902-r1",), kind, REVISION, date(2026, 12, 9))

    assert str(caught.value).splitlines() == ["brief refused; no receipt written:", line]


def test_missing_own_attempt_id_ends_with_its_fix_hint(tmp_path):
    path = tmp_path / "brief.md"
    path.write_text("Build it.", encoding="utf-8")

    with pytest.raises(Fail) as caught:
        brief_lint.require(path, ATTEMPT, (), "build", REVISION, date(2026, 12, 9))

    line = f"missing own attempt ID: {ATTEMPT}; fix: name {ATTEMPT} in the brief"
    assert str(caught.value).splitlines()[-1] == line


@pytest.mark.parametrize("path, hint", [
    (None, "; fix: pass --brief with the worker brief file"),
    ("no-such-brief.md", "; fix: point --brief at a readable UTF-8 file"),
])
def test_omitted_or_unreadable_brief_ends_with_its_fix_hint(tmp_path, monkeypatch, path, hint):
    monkeypatch.chdir(tmp_path)

    with pytest.raises(Fail) as caught:
        brief_lint.require(path, ATTEMPT, (), "build", REVISION, date(2026, 12, 9))

    assert str(caught.value).endswith(hint)


@pytest.mark.parametrize("extra, found", [
    ("Write to <tmp> first.", "<tmp>"),
    ("Name it <the item number>.", "<the item number>"),
    ("Run `FLOW=<tmp> go`.", "<tmp>"),
    ("```\ncd <repo>\n```", "<repo>"),
    ("A bare <div> in prose.", "<div>"),
])
def test_angle_placeholder_is_a_problem(extra, found):
    assert lint(extra) == [f"angle-bracket placeholder: {found}"]


@pytest.mark.parametrize("extra", [
    'Keep `<div class="a">x</div>` and `<br/>`.', "```html\n<ul>\n<li>one</li>\n</ul>\n```",
    "Pass when 1 < n and n > 0.",
])
def test_html_in_code_and_comparisons_are_allowed(extra):
    assert lint(extra) == []


@pytest.mark.parametrize("extra, found", [
    ("Write under x/ only.", "x/"), ("See x/notes.md now.", "x/"),
    ("Run `x.py` twice.", "x.py"), ("Open (q.json) here.", "q.json"),
])
def test_one_letter_path_is_a_problem(extra, found):
    assert lint(extra) == [f"one-letter path: {found}"]


@pytest.mark.parametrize("extra", [
    "Repo ~/Github and D:\\work.", "Git Bash path /c/Users/Owner.",
    "This is n/a, e.g. an I/O or A/B case.", "Module shared/a/b.py is nested.",
])
def test_drive_letters_and_abbreviations_are_allowed(extra):
    assert lint(extra) == []


def test_flowstate_dir_is_a_problem_outside_qa():
    assert lint("Set FLOWSTATE_DIR first.") == ["FLOWSTATE_DIR in a build brief"]


def test_qa_brief_may_name_flowstate_dir_away_from_the_attempt_id():
    assert lint("Set FLOWSTATE_DIR to a temporary folder first.", kind="qa") == []


def test_qa_brief_may_not_put_flowstate_dir_on_the_attempt_line():
    found = lint(f"Run FLOWSTATE_DIR=tmp attempt-check {ATTEMPT}", kind="qa")

    assert found == [f"FLOWSTATE_DIR on the {ATTEMPT} line: its receipt is in the real ledger"]


@pytest.mark.parametrize("extra", ["Then close 902-r1.", "See `902-r1`: it failed."])
def test_another_known_attempt_id_is_a_problem(extra):
    assert lint(extra) == ["another attempt's ID: 902-r1"]


@pytest.mark.parametrize("extra", ["Plan plans/job-902-r1.md.", "Retry 902-r10.", "Item #950, 950 lines."])
def test_longer_tokens_and_bare_item_numbers_are_not_attempt_ids(extra):
    assert lint(extra) == []


@pytest.mark.parametrize("text", [CONTEXT, brief(f"{ATTEMPT}0", CONTEXT)])
def test_brief_without_its_own_attempt_id_is_a_problem(text):
    assert brief_lint.problems(text, ATTEMPT, (), "build", REVISION) == [f"missing own attempt ID: {ATTEMPT}"]


def test_stale_revision_is_a_problem():
    assert lint(f"Was {STALE.upper()} before.") == [f"stale revision: {STALE.upper()}"]


def test_omitted_brief_warns_before_the_cutoff(capsys):
    brief_lint.require(None, ATTEMPT, (), "build", REVISION, date(2026, 12, 8))

    assert "--brief is required from 2026-12-09" in capsys.readouterr().err


def test_omitted_brief_fails_from_the_cutoff():
    with pytest.raises(Fail, match="--brief is required from 2026-12-09") as caught:
        brief_lint.require(None, ATTEMPT, (), "build", REVISION, date(2026, 12, 9))

    assert caught.value.code == 2


def test_start_reads_the_cutoff_from_the_receipt_clock(monkeypatch):
    monkeypatch.setattr(attempt_receipts, "now", lambda: "2026-12-09T00:00:00Z")
    args = argparse.Namespace(attempt=ATTEMPT, task="1032", stage="build", kind=None, provider="claude",
                              model="m", checkout=str(FLOWSTATE), scope="alpha", isolated=False, brief=None)
    rows = {}
    with pytest.raises(Fail, match="--brief is required"):
        attempt_receipts.start(rows, args)
    assert rows == {}


@pytest.fixture(scope="module")
def checkout(tmp_path_factory):
    folder = tmp_path_factory.mktemp("checkout")
    env = sandbox_env(folder)
    for args in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                                  "--allow-empty", "-m", "base"]):
        subprocess.run(["git", *args], cwd=folder, env=env, check=True)
    return folder


@pytest.fixture
def start(tmp_path, checkout):
    env = sandbox_env(tmp_path)

    def attempt_start(attempt, text, task="7"):
        path = tmp_path / "brief.md"
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return run([FLOWSTATE / "scripts" / "flowstate.py", "attempt-start", attempt, "--task", task,
                    "--stage", "build", "--provider", "claude", "--model", "m", "--checkout", ".",
                    "--scope", "alpha", "--brief", path], env, checkout)
    attempt_start.ledger = tmp_path / ".agent-conductor" / "ledger.json"
    return attempt_start


def test_cli_clean_brief_writes_the_receipt(start):
    done = start("7-build-1", brief("7-build-1"))

    assert done.returncode == 0, done.stderr
    assert list(json.loads(start.ledger.read_bytes())["attempts"]) == ["7-build-1"]


def test_cli_bad_brief_exits_2_lists_every_problem_and_writes_nothing(start):
    assert start("7-build-1", brief("7-build-1")).returncode == 0
    before = start.ledger.read_bytes()
    done = start("8-build-1", brief("7-build-1", "Follow it into <tmp>."), task="8")
    assert done.returncode == 2
    assert all(found in done.stderr for found in ("7-build-1", "<tmp>", "missing own attempt ID: 8-build-1"))
    assert start.ledger.read_bytes() == before


def test_cli_unreadable_brief_exits_2_and_writes_nothing(start):
    done = start("7-build-1", b"\xff\xfe\x00bad")

    assert done.returncode == 2 and "cannot read brief" in done.stderr
    assert not start.ledger.exists()


def test_start_accepts_prose_matching_a_cancelled_receipts_plain_word_id(start):
    start.ledger.parent.mkdir()
    prior = {"review": {"outcome": "cancelled"}}
    start.ledger.write_text(json.dumps({"attempts": prior}), encoding="utf-8")

    done = start("7-build-1", brief("7-build-1", "Read the review first."))

    assert done.returncode == 0, done.stderr
    assert list(json.loads(start.ledger.read_bytes())["attempts"]) == ["review", "7-build-1"]
