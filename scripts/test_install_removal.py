"""Uninstall takes back what an install wrote and leaves everything else as the user had it."""

import json
from pathlib import Path

import pytest

import codex_suite_rules
from flowstate_platform.folder_links import ensure
import install_jobs
from install_entrypoints import (BROWSER_TIMEOUT, BROWSER_TIMEOUT_MS, plan_block, profile_block, remove_environment,
                                 remove_windows_environment, sync_git, windows_environment)
from install_layout import plan_codex, remove_codex, remove_links, remove_stubs
from install_transaction import Plan
from test_install_jobs import Runner, run_scheduler, scheduler_script  # noqa: F401 (scheduler_script is a fixture)
from test_install_portable import home, installed, repo, run_install  # noqa: F401 (home and repo are fixtures)
from test_install_settings import OWN, files, run, write
from test_launchd_jobs import LABEL, Launchctl, mac  # noqa: F401 (mac is a fixture)

ROOT = Path(__file__).resolve().parents[1]


def test_only_links_into_a_checkout_are_removed(tmp_path):
    checkout, claude = tmp_path / "flowstate", tmp_path / ".claude"
    write(checkout / "shared/skills/a.md", b"a")
    write(tmp_path / "dotfiles/agents/b.md", b"b")
    ensure(claude / "skills", checkout / "shared/skills", set())
    ensure(claude / "agents", tmp_path / "dotfiles/agents", set())
    run(remove_links, tmp_path, [checkout])
    assert [path.name for path in claude.iterdir()] == ["agents"]
    assert (checkout / "shared/skills/a.md").read_bytes() == b"a"


@pytest.mark.parametrize(("name", "before", "after"), [
    (".claude/CLAUDE.md", "# .claude instructions\n\n@~/flowstate/claude/CLAUDE.md\n", None),
    (".claude/CLAUDE.md", "Use tabs.\r\n@~/flowstate/claude/CLAUDE.md\r\n", "Use tabs.\r\n"),
    (".claude/CLAUDE.md", "\ufeff@~/flowstate/claude/CLAUDE.md\nUse tabs.\n", "Use tabs.\n"),
    ("Projects/AGENTS.md", "# Mine\nRead `~/flowstate/shared/projects/AGENTS.md` before working here.\n", "# Mine\n"),
    ("Projects/CLAUDE.md", "@~/.flowstate/project-instructions.md\n", "@~/.flowstate/project-instructions.md\n"),
], ids=["generated", "import-added-to-own-file", "saved-by-notepad", "own-heading", "own-folder-rules"])
def test_only_the_generated_line_leaves_an_instruction_file(tmp_path, name, before, after):
    write(tmp_path / name, before.encode("utf-8"))
    run(remove_stubs, tmp_path, [tmp_path / "flowstate"])
    assert files(tmp_path) == ({} if after is None else {name: after.encode("utf-8")})


CONFIG = b'model = "gpt-5"\n\n[features]\nmulti_agent = true\n'


@pytest.fixture
def codex(tmp_path):
    """A home whose user already had Codex rules and settings when Flowstate was installed."""
    write(tmp_path / ".codex/AGENTS.md", b"# My rules\n")
    write(tmp_path / ".codex/config.toml", CONFIG)
    run(plan_codex, ROOT, tmp_path)
    return tmp_path / ".codex"


def test_codex_files_go_back_to_what_the_first_install_replaced(codex):
    run(plan_codex, ROOT, codex.parent)  # a reinstall must not replace the saved copies
    assert b"My rules" not in (codex / "AGENTS.md").read_bytes()
    run(remove_codex, codex.parent)
    assert files(codex) == {"AGENTS.md": b"# My rules\n", "config.toml": CONFIG}


def test_a_codex_setting_changed_since_the_install_stays_changed(codex):
    config = codex / "config.toml"
    config.write_bytes(config.read_bytes().replace(b"gpt-5", b"gpt-6"))
    run(remove_codex, codex.parent)
    assert config.read_bytes() == CONFIG.replace(b"gpt-5", b"gpt-6")


def test_codex_files_an_install_never_wrote_stay(tmp_path):
    own = {".codex/AGENTS.md": b"# My rules\n", ".codex/rules/suite-guard.rules": b"# mine\n"}
    for name, data in own.items():
        write(tmp_path / name, data)
    run(remove_codex, tmp_path)
    assert files(tmp_path) == own


def test_an_older_saved_copy_is_never_overwritten(codex):
    (codex / "rules/suite-guard.rules").unlink()
    write(codex / "AGENTS.md", b"# Newer rules\n")
    with pytest.raises(ValueError, match="AGENTS.md.before-flowstate"):
        run(plan_codex, ROOT, codex.parent)
    assert (codex / "AGENTS.md.before-flowstate").read_bytes() == b"# My rules\n"


@pytest.mark.parametrize(("folder", "name", "data", "remove"), [
    (".codex", "rules/suite-guard.rules", codex_suite_rules.render().encode("utf-8"), remove_codex),
    (".claude", "CLAUDE.md", b"@~/flowstate/claude/CLAUDE.md\n",
     lambda plan, home: remove_stubs(plan, home, [home / "flowstate"])),
], ids=["codex", "stub"])
def test_files_behind_a_link_are_left_alone(tmp_path, folder, name, data, remove):
    write(tmp_path / "dotfiles" / name, data)
    ensure(tmp_path / folder, tmp_path / "dotfiles", set())
    run(remove, tmp_path)
    assert (tmp_path / "dotfiles" / name).read_bytes() == data


def git_wanted(checkout):
    return {"core.hooksPath": (checkout / "git-hooks").as_posix(), "alias.land": "!git show main:scripts/a",
            "alias.work": "!git show main:scripts/b"}


def test_the_users_own_git_values_outlast_install_and_uninstall(tmp_path, capsys):
    config, checkout = tmp_path / ".gitconfig", tmp_path / "flowstate"
    own = b"[core]\n\thooksPath = ~/hooks\n[alias]\n\tland = push\n"
    write(config, own)
    run(sync_git, config, tmp_path, [checkout], git_wanted(checkout))
    assert config.read_bytes() == own + b"\twork = !git show main:scripts/b\n"
    kept = [line.split()[1:3] for line in capsys.readouterr().out.splitlines() if line.startswith("KEPT")]
    assert kept == [["git", "core.hooksPath"], ["git", "alias.land"]]
    run(sync_git, config, tmp_path, [checkout], {})
    assert config.read_bytes() == own


def test_git_values_from_an_older_checkout_are_replaced_then_removed(tmp_path):
    config, checkout, older = tmp_path / ".gitconfig", tmp_path / "flowstate", tmp_path / "older"
    run(sync_git, config, tmp_path, [older], git_wanted(older))
    run(sync_git, config, tmp_path, [checkout, older], git_wanted(checkout))
    text = config.read_text(encoding="utf-8")
    assert git_wanted(checkout)["core.hooksPath"] in text and older.as_posix() not in text
    run(sync_git, config, tmp_path, [checkout, older], {})
    assert not config.exists()


@pytest.mark.parametrize("own", [{}, {".zprofile": b"export EDITOR=vim\n"}], ids=["no-profile", "own-profile"])
def test_the_login_profile_goes_back_to_what_it_was(tmp_path, own):
    for name, data in own.items():
        write(tmp_path / name, data)
    run(plan_block, tmp_path / ".zprofile", profile_block(tmp_path / "flowstate/bin"))
    assert b"flowstate/bin" in (tmp_path / ".zprofile").read_bytes().replace(b"\\", b"/")
    run(remove_environment, tmp_path, [tmp_path / "flowstate"], True)
    assert files(tmp_path) == own


@pytest.mark.parametrize(("path", "timeout", "left"), [
    ("{tools};{bin}", BROWSER_TIMEOUT_MS, {"Path": "{tools}", BROWSER_TIMEOUT: None}),
    ("{bin}", "5000", {"Path": None}),
    ("{tools}", None, {}),
], ids=["added-to-a-path", "only-ours-and-own-timeout", "nothing-ours"])
def test_only_our_windows_variables_are_removed(tmp_path, path, timeout, left):
    names, kind = {"tools": tmp_path / "tools", "bin": tmp_path / "flowstate/bin"}, 1
    state = {"Path": [path.format(**names), kind], BROWSER_TIMEOUT: timeout and [timeout, kind]}
    plan = Plan()
    remove_windows_environment(plan, [tmp_path / "flowstate"], state.get)
    after = {change.name: change.after and change.after[0] for change in plan.changes}
    assert after == {name: value and value.format(**names) for name, value in left.items()}


def test_an_install_keeps_the_users_own_browser_timeout(tmp_path):
    plan = Plan()
    windows_environment(plan, tmp_path / "flowstate/bin", {BROWSER_TIMEOUT: ["5000", 1]}.get)
    assert [change.name for change in plan.changes] == ["Path"]


REMOVABLE_JOBS = """
$JobsRepo = Split-Path $PSScriptRoot -Parent
$Jobs = @(
    @{ Name = "registered"; Owner = "flowstate"; Script = "first.ps1" }
    @{ Name = "missing"; Owner = "flowstate"; Script = "second.ps1" }
    @{ Name = "same name"; Owner = "flowstate"; Script = "third.ps1" }
    @{ Name = "another project"; Owner = "other"; Script = "fourth.ps1" }
)
function Get-ScheduledTask($TaskName) {
    if ($TaskName -eq "missing") { return }
    @{ TaskPath = "/mine/"; TaskName = $TaskName; State = "Ready"; Actions = @(@{ Arguments = "mine.ps1" }) }
    if ($TaskName -eq "same name") { return }
    @{ TaskPath = "/"; TaskName = $TaskName; State = "Disabled"; Actions = @(@{ Arguments = "run-job.ps1 x" }) }
}
function Unregister-ScheduledTask {
    param([Parameter(ValueFromPipeline)]$InputObject, [switch]$Confirm)
    process { Write-Host "UNREGISTERED $($InputObject.TaskPath)$($InputObject.TaskName)" }
}
function git { throw "unexpected Git call" }
"""


@pytest.mark.parametrize(("flags", "expected"), [
    (("-Remove",), (0, ["/registered"])),
    (("-Remove", "-Check"), (1, [])),
])
def test_only_jobs_an_install_registered_are_removed(scheduler_script, monkeypatch, flags, expected):
    scheduler_script.with_name("jobs.ps1").write_text(REMOVABLE_JOBS, encoding="utf-8")
    result = run_scheduler(scheduler_script, monkeypatch, "Ready", *flags)
    removed = [line.removeprefix("UNREGISTERED ") for line in result.stdout.splitlines() if "UNREGISTERED" in line]
    assert (result.returncode, removed) == expected, result.stdout + result.stderr
    assert "job      registered (remove)" in result.stdout


def test_a_macos_agent_is_listed_then_removed(mac):
    launchctl = Launchctl()
    mac.sync(launchctl)
    launchctl.changes.clear()
    plan = Plan()
    assert not install_jobs.launchd_jobs.remove(plan, ROOT, mac.home, check=True, run=launchctl)
    assert launchctl.changes == [] and mac.plist.is_file()
    assert install_jobs.launchd_jobs.remove(plan, ROOT, mac.home, check=False, run=launchctl)
    assert LABEL not in launchctl.loaded and not mac.plist.exists()


def test_job_removal_never_touches_the_scheduler_for_an_isolated_home(monkeypatch):
    monkeypatch.setattr(install_jobs.os, "name", "nt")
    runner = Runner()
    assert install_jobs.remove_jobs(Plan(), ROOT, check=False, isolated=True, run=runner)
    assert runner.calls == []


def outside(home):
    """The home's files, leaving out the checkout and Flowstate's own state folder."""
    tops = [path for path in (*home.iterdir(), *(home / "Projects").iterdir())
            if path.name not in ("Projects", "flowstate", ".flowstate")]
    paths = [path for top in tops for path in (top, *top.rglob("*")) if path.is_file()]
    return {path.relative_to(home).as_posix(): path.read_bytes() for path in paths}


@pytest.mark.parametrize("own", [{}, {
    ".claude/settings.json": OWN, ".codex/AGENTS.md": b"# My rules\n", ".codex/config.toml": CONFIG,
    ".gitconfig": b"[user]\n\tname = Me\n", ".profile": b"export EDITOR=vim\n",
}], ids=["empty-home", "own-files"])
def test_uninstall_gives_back_the_home_it_was_given(home, repo, own):
    for name, data in own.items():
        write(home / name, data)
    installed(home, "--extras", "all")
    assert outside(home) != own
    installed(home, "--uninstall")
    assert outside(home) == own
    assert sorted(path.name for path in (home / ".flowstate").iterdir()) == ["config.json", "install.lock"]
    assert "Nothing to remove" in installed(home, "--uninstall")


def test_uninstall_waits_for_an_interrupted_upgrade(home):
    write(home / ".flowstate/install-upgrade.json", b'{"complete": false}')
    result = run_install(home, "--uninstall")
    assert result.returncode == 1 and "run --rollback before continuing" in result.stderr


def test_uninstall_drops_the_record_of_a_finished_upgrade(home):
    write(home / ".flowstate/install-upgrade.json", b'{"complete": true}')
    installed(home, "--uninstall")
    assert [path.name for path in (home / ".flowstate").iterdir()] == ["install.lock"]


def test_uninstall_leaves_the_optional_parts_off(home):
    write(home / ".flowstate/config.json", b'{"store": "repo", "install": {"allJobs": true}}')
    write(home / ".gitconfig", b"[alias]\n\tland = !git show main:scripts/git-land.sh\n")
    installed(home, "--uninstall")
    config = json.loads((home / ".flowstate/config.json").read_bytes())
    assert config == {"store": "repo", "install": {"allJobs": True, "extras": []}}
