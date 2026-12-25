"""The optional parts of an install: who decides them, what a first install asks, and what each answer leaves out."""

import argparse
import json
import subprocess
import sys

import pytest

import install_jobs
from install_extras import EXTRAS, ask_extras, choose, parse_extras, save_choice
from install_transaction import Plan
from test_install_jobs import Runner, windows, write_job_config  # noqa: F401 (windows is a fixture)
from test_install_portable import (ROOT, home, installed, isolated_env, publish_base, repo,  # noqa: F401 (fixtures)
                                   run_install)
from test_install_settings import write

RULES = {".claude/CLAUDE.md", ".claude/rules", ".codex/AGENTS.md"}
CONFIG = ".flowstate/config.json"
TERMINAL = """
import runpy, sys
sys.stdin.isatty = sys.stdout.isatty = lambda: True
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


@pytest.mark.parametrize(("value", "expected"), [
    ("all", ("rules", "git-hooks", "jobs")), ("none", ()), ("jobs", ("jobs",)), ("jobs, rules", ("rules", "jobs")),
])
def test_the_option_names_exactly_the_parts_to_install(value, expected):
    assert parse_extras(value) == expected


@pytest.mark.parametrize("value", ["rules,hooks", "", "all,hooks"])
def test_an_unknown_part_is_refused(value):
    with pytest.raises(argparse.ArgumentTypeError, match="expected all, none, or any of rules, git-hooks, jobs"):
        parse_extras(value)


@pytest.mark.parametrize(("requested", "saved", "existing", "ask", "all_jobs", "expected"), [
    (("rules",), ["jobs"], True, lambda: pytest.fail("asked a question"), False, (("rules",), True)),
    (None, None, True, None, False, (("rules", "git-hooks", "jobs"), False)),
    (None, ["rules"], True, None, False, (("rules",), False)),
    (None, ["jobs"], False, lambda: ("rules",), False, (("rules",), True)),
    (None, ["jobs"], False, None, False, (("jobs",), True)),
    (None, None, False, None, False, ((), True)),
    (None, ["rules"], True, None, True, (("rules", "jobs"), True)),
    (None, None, True, None, True, (("rules", "git-hooks", "jobs"), False)),
], ids=["option", "installed-before-the-choice", "reinstall", "first-install", "unattended-with-a-config", "unattended",
        "all-jobs-adds-jobs", "all-jobs-already-on"])
def test_who_decides_the_optional_parts(requested, saved, existing, ask, all_jobs, expected):
    assert choose(requested, saved, existing, ask, all_jobs) == expected


@pytest.mark.parametrize(("answers", "expected"), [
    (["y", "", "n"], ("rules",)), (["maybe", "YES", " y "], ("git-hooks", "jobs")), (["", "", ""], ()),
])
def test_a_part_is_added_only_on_a_yes(answers, expected):
    replies = iter(answers)
    assert ask_extras(lambda _: next(replies)) == expected


def test_saving_the_same_choice_again_leaves_the_file_as_it_is():
    config = b'{ "install": {"extras": ["rules"]},\n\n  "store": "repo" }'
    assert save_choice(config, ("rules",)) == config


def test_the_saved_choice_is_read_back(tmp_path):
    write_job_config(tmp_path, '{"install": {"allJobs": true, "extras": ["rules"]}}')
    assert install_jobs.install_options(tmp_path) == {"allJobs": True, "extras": ["rules"]}


@pytest.mark.parametrize("value", ['"rules"', '["rule"]', '[["rules"]]', "null"])
def test_a_malformed_choice_is_refused(tmp_path, value):
    write_job_config(tmp_path, f'{{"install": {{"extras": {value}}}}}')
    with pytest.raises(ValueError, match="install.extras must be an array of rules, git-hooks, jobs"):
        install_jobs.install_options(tmp_path)


def test_the_schema_lists_every_optional_part():
    schema = json.loads((ROOT / "shared/skills/flowstate/config.schema.json").read_text(encoding="utf-8"))
    extras = schema["$defs"]["user"]["properties"]["install"]["properties"]["extras"]
    assert (extras["type"], extras["items"]["enum"]) == ("array", list(EXTRAS))


@pytest.mark.parametrize(("wanted", "decided", "calls"), [(True, False, 1), (False, True, 1), (False, False, 0)],
                         ids=["on", "taken-out-by-this-run", "off"])
def test_jobs_are_unregistered_only_when_this_run_leaves_them_out(windows, wanted, decided, calls):
    runner = Runner()
    assert install_jobs.settle_jobs(Plan(), ROOT, wanted=wanted, decided=decided, check=False, isolated=False,
                                    all_jobs=False, run=runner)
    assert len(runner.calls) == calls
    assert ["-Remove" in command for command in runner.calls] == [not wanted] * calls


def parts(home):
    """What the optional parts left in this home."""
    config = home / ".gitconfig"
    hooks = config.is_file() and "hooksPath" in config.read_text(encoding="utf-8")
    return {name for name in RULES if (home / name).exists()} | ({"core.hooksPath"} if hooks else set())


@pytest.mark.parametrize(("first", "then"), [((), ()), (("--extras", "all"), ("--extras", "none"))],
                         ids=["never-added", "taken-out"])
def test_an_install_without_the_optional_parts(home, repo, tmp_path, first, then):
    publish_base(repo, tmp_path / "origin.git")
    installed(home, *first)
    assert "Windows guard" not in installed(home, *then)  # The author's own firewall advice.
    assert parts(home) == set()
    assert (home / ".claude/skills/flowstate/SKILL.md").is_file()
    assert "0 problem(s)" in installed(home, "--check")


def test_an_install_from_before_the_choice_keeps_every_part(home, repo):
    installed(home, "--extras", "all")
    earlier = b'{"store": "repo"}'  # A config from before the choice existed.
    write(home / CONFIG, earlier)
    installed(home)
    assert parts(home) == RULES | {"core.hooksPath"}
    assert (home / CONFIG).read_bytes() == earlier


def at_terminal(home, answers, *args):
    """Run the installer for a person at a terminal who types `answers`."""
    return subprocess.run([sys.executable, "-c", TERMINAL, str(ROOT / "install.py"), "--user-home", str(home), *args],
                          input=answers, env=isolated_env(home), capture_output=True, text=True, encoding="utf-8")


def test_a_first_install_at_a_terminal_adds_what_was_agreed(home, repo):
    write(home / CONFIG, b'{"store": "repo", "install": {"allJobs": false}}')
    result = at_terminal(home, "y\nn\nn\ny\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert parts(home) == RULES
    assert json.loads((home / CONFIG).read_bytes()) == {
        "store": "repo", "install": {"allJobs": False, "extras": ["rules"]}}
    assert at_terminal(home, "").returncode == 0  # A reinstall asks nothing.


def test_an_install_whose_choice_was_deleted_asks_again(home, repo):
    installed(home)
    (home / CONFIG).unlink()
    result = at_terminal(home, "\nyes\n\ny\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert parts(home) == {"core.hooksPath"}


@pytest.mark.parametrize(("answers", "message"), [
    ("y\ny\ny\nn\n", "Nothing changed."), ("y\n", "stopped; nothing changed"),
], ids=["declined", "closed-early"])
def test_a_first_install_changes_nothing_without_a_final_yes(home, repo, answers, message):
    result = at_terminal(home, answers)
    assert result.returncode == 1 and message in result.stdout + result.stderr
    assert sorted(path.name for path in home.iterdir()) == [".flowstate", "Projects"]
    assert [path.name for path in (home / ".flowstate").iterdir()] == ["install.lock"]


def test_an_occupied_folder_is_reported_before_any_question(home, repo):
    write(home / ".claude/skills/mine.md", b"mine")
    result = at_terminal(home, "")
    assert (result.returncode, result.stdout) == (1, "")
    assert f"{home / '.claude/skills'} is occupied" in result.stderr


def test_uninstall_at_a_terminal_asks_first(home, repo):
    installed(home)
    before = sorted(path.name for path in (home / ".claude").iterdir())
    declined = at_terminal(home, "\n", "--uninstall")
    assert declined.returncode == 1 and "Nothing changed." in declined.stdout
    assert sorted(path.name for path in (home / ".claude").iterdir()) == before
    assert at_terminal(home, "y\n", "--uninstall").returncode == 0
    assert list((home / ".claude").iterdir()) == []


@pytest.mark.parametrize("mode", ["--capture", "--rollback", "--uninstall"])
def test_the_option_is_refused_where_it_means_nothing(home, mode):
    result = run_install(home, mode, "--extras", "rules")
    assert result.returncode == 2 and "--extras applies to an install or --check" in result.stderr
