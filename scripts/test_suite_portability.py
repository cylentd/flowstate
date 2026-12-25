"""Portable suite discovery, dispatch and impact contracts."""
import subprocess
import sys

import pytest

import impact
import run_suites
from conftest import windows_requirement


@pytest.mark.parametrize("windows", [False, True], ids=["posix", "windows"])
def test_platform_selects_native_or_git_bash(tmp_path, monkeypatch, windows):
    native = "/bin/bash"
    git_exec = tmp_path / "Git With Spaces/mingw64/libexec/git-core"
    git_bash = git_exec.parents[2] / "bin/bash.exe"
    git_bash.parent.mkdir(parents=True)
    git_bash.touch()
    monkeypatch.setattr(run_suites.shutil, "which", lambda name: native)
    monkeypatch.setattr(run_suites.subprocess, "check_output", lambda *args, **kw: f"{git_exec}\n")

    assert run_suites.git_bash(windows=windows) == (str(git_bash) if windows else native)


def test_discovery_and_impact_read_the_same_fixed_inventory(tmp_path, monkeypatch):
    paths = ("shared/hooks/test_hook.py", "claude/hooks/test_hook.py", "scripts/test_main.py",
             "shared/scripts/test_usage_by_session.py", "shared/skills/example/test_test.py",
             "packages/example/tests/test_package.py", "git-hooks/test_hook.sh")
    for name in (*paths, "scripts/conftest.py", "testsched/tests/test_managed.py"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# fixture\n", encoding="utf-8")
    monkeypatch.setattr(run_suites, "ROOT", tmp_path)
    monkeypatch.setattr(impact, "ROOT", tmp_path)

    assert [name for name, _ in run_suites.suites()] == list(paths)
    assert set(impact.suite_sources()) == set(paths)


@pytest.mark.parametrize("stem", ["ticket_metrics", "usage_by_session"])
def test_shared_script_source_selects_its_own_suite(stem):
    pick = impact.select([f"shared/scripts/{stem}.py"])

    assert not pick["all"]
    assert impact.chosen(f"shared/scripts/test_{stem}.py", pick)
    assert not impact.chosen(impact.TESTSCHED, pick)


def test_impact_patterns_match_git_paths_case_sensitively():
    pick = {"all": False, "suites": ["shared/scripts/test_usage_by_session.py"]}

    assert not impact.chosen("Shared/scripts/test_usage_by_session.py", pick)


def test_successful_pytest_suite_reports_skip_and_counts(capsys, monkeypatch):
    done = subprocess.CompletedProcess([], 0,
        "s. [100%]\nSKIPPED [1] test_demo.py:2: native capability\n1 passed, 1 skipped in 0.01s\n", "")
    monkeypatch.setattr(run_suites, "run_one", lambda command, timing: (command[0], done))

    assert run_suites.run_all([("test_demo.py", [sys.executable, "-m", "pytest"])]) == []
    assert capsys.readouterr().out.splitlines() == [
        "ok   test_demo.py", "SKIPPED [1] test_demo.py:2: native capability", "1 passed, 1 skipped in 0.01s",
    ]


@pytest.mark.parametrize(("node", "reason"), [
    ("test_guard_status.py::test_a_longer_wait_still_counts", None),
    ("test_guard_box.py::test_a_second_process_cannot_open_a_second_box", None),
    ("test_install_portable.py::test_upgrade_archives_pre_upgrade_bytes_and_rollback_restores_owned_link", None),
    ("test_egress_guard.py::test_a_real_lookup_of_a_rule_that_does_not_exist_needs_no_admin",
     "Windows NetSecurity firewall query"),
    ("test_flowstate_regression.py::TestWindowsSharing::test_poll_retries_during_windows_writer_replacement",
     "Win32 file-sharing mode"),
])
def test_only_native_cases_have_windows_requirements(node, reason):
    assert windows_requirement(f"scripts/{node}") == reason


def test_full_suite_fails_if_ordinary_discovery_is_empty(monkeypatch, capsys):
    monkeypatch.setattr(run_suites, "suites", lambda: [])
    monkeypatch.setattr(run_suites, "run_all", lambda commands, workers: [])

    assert run_suites.main(["--full"]) == 1
    assert "no standalone suites discovered" in capsys.readouterr().out


@pytest.mark.parametrize("path", [
    "install.py", "install.ps1", "bin/claude-conductor", "bin/claude-lead", "claude/settings.json",
    "scripts/install_entrypoints.py", "scripts/install_layout.py", "scripts/install_settings.py",
    "scripts/install_transaction.py", "scripts/test_install_portable.py", "scripts/install_extras.py",
    "scripts/install_text.json",
])
def test_installer_changes_have_explicit_impact_coverage(path):
    pick = impact.select([path])

    assert pick["why"] != [f"no area owns {path}"]
    assert impact.chosen("scripts/test_install_portable.py", pick)
