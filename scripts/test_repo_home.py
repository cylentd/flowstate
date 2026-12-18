"""Windows PowerShell and guard watchdog checkout selection against a disposable USERPROFILE."""
import base64
import os
import subprocess
import sys
from pathlib import Path

import pytest

from powershell_fixture import POWERSHELL

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
import guard_watch  # noqa: E402
from flowstate_platform.folder_links import ensure  # noqa: E402

RESOLVER = SCRIPTS / "repo-home.ps1"
OLD, NEW = "Github\x2fagent-config", "Projects\x2fflowstate"
# Each case: (dirs that exist as real dirs, old is a junction to new) -> (expected name, warns)
CASES = {
    "other-names": ({"Github/flowstate", "Projects\x2fflowstate-other"}, False, OLD, False),
    "only-old": ({OLD}, False, OLD, False),
    "old-junction-to-new": ({NEW}, True, NEW, False),
    "both-real-dirs": ({OLD, NEW}, False, OLD, True),
    "only-new": ({NEW}, False, NEW, False),
}


def build_home(tmp_path, real_dirs, old_is_junction):
    (tmp_path / "Github").mkdir()
    for name in real_dirs:
        (tmp_path / name).mkdir(parents=True)
    if old_is_junction:
        ensure(tmp_path / OLD, tmp_path / NEW, set())


def powershell(script, env_extra):
    env = dict(os.environ)
    env.pop("FLOWSTATE_HOME", None)
    env["PATH"] = os.pathsep.join((str(Path(sys.executable).parent), os.defpath, env.get("PATH", "")))
    env.update(env_extra)
    return subprocess.run([POWERSHELL, "-NoProfile", "-Command", script],
                          capture_output=True, text=True, env=env, check=False)


def ps_resolve(tmp_path):
    done = powershell(f". '{RESOLVER}'; Get-RepoHome", {"USERPROFILE": str(tmp_path)})
    assert done.returncode == 0, done.stderr
    return Path(done.stdout.strip()), done.stderr


@pytest.mark.parametrize("case", CASES)
def test_powershell_resolver_picks_by_rule(tmp_path, case):
    real_dirs, junction, want, warns = CASES[case]
    build_home(tmp_path, real_dirs, junction)
    got, stderr = ps_resolve(tmp_path)
    assert got == tmp_path / want
    assert bool(stderr.strip()) is warns


@pytest.mark.parametrize("case", CASES)
def test_python_resolver_picks_by_rule(tmp_path, case, capsys, monkeypatch):
    monkeypatch.setattr(guard_watch, "_repo_home_warned", False)
    monkeypatch.delenv("FLOWSTATE_HOME", raising=False)
    real_dirs, junction, want, warns = CASES[case]
    build_home(tmp_path, real_dirs, junction)
    assert guard_watch.repo_home(tmp_path) == tmp_path / want
    assert bool(capsys.readouterr().err.strip()) is warns


def test_python_resolver_warns_only_once_per_process(tmp_path):
    build_home(tmp_path, {OLD, NEW}, False)
    env = dict(os.environ, USERPROFILE=str(tmp_path))
    env.pop("FLOWSTATE_HOME", None)
    done = subprocess.run([sys.executable, "-c",
                           "import guard_watch; print(guard_watch.repo_home()); print(guard_watch.repo_home())"],
                          cwd=SCRIPTS, env=env, capture_output=True, text=True, check=True)
    assert done.stdout.splitlines() == [str(tmp_path / OLD)] * 2
    assert done.stderr.splitlines() == [
        f"warning: both {tmp_path / OLD} and {tmp_path / NEW} are real directories; using {tmp_path / OLD}"
    ]


def test_neither_exists_defaults_to_old_name(tmp_path):
    (tmp_path / "Github").mkdir()
    assert ps_resolve(tmp_path)[0] == tmp_path / OLD
    assert guard_watch.repo_home(tmp_path) == tmp_path / OLD


def test_env_override_wins_in_both(tmp_path, monkeypatch):
    build_home(tmp_path, {OLD}, False)
    other = tmp_path / "elsewhere"
    done = powershell(f". '{RESOLVER}'; Get-RepoHome",
                      {"USERPROFILE": str(tmp_path), "FLOWSTATE_HOME": str(other)})
    assert Path(done.stdout.strip()) == other
    monkeypatch.setenv("FLOWSTATE_HOME", str(other))
    assert guard_watch.repo_home(tmp_path) == other


@pytest.mark.parametrize("name", [OLD, NEW])
def test_stub_check_accepts_either_import_path(name):
    text = f"# stub\n\n@~/{name}/claude/CLAUDE.md\n"
    done = powershell(f". '{RESOLVER}'; Test-StubImport @'\n{text}\n'@ 'claude/CLAUDE.md'", {})
    assert done.stdout.strip() == "True"


def test_stub_check_rejects_other_repo():
    text = "@~/Github/other-repo/claude/CLAUDE.md"
    done = powershell(f". '{RESOLVER}'; Test-StubImport '{text}' 'claude/CLAUDE.md'", {})
    assert done.stdout.strip() == "False"


def test_powershell_resolver_reports_foreign_junction(tmp_path):
    foreign = "Projects/other"
    build_home(tmp_path, {NEW, foreign}, False)
    ensure(tmp_path / OLD, tmp_path / foreign, set())
    got, stderr = ps_resolve(tmp_path)
    assert got == tmp_path / NEW
    assert stderr.strip() == f"warning: {tmp_path / OLD} points to {tmp_path / foreign}; using {tmp_path / NEW}"


def test_powershell_resolver_accepts_explicit_home_with_spaces_and_unicode(tmp_path):
    home = tmp_path / "répo home's fixtures"
    home.mkdir()
    build_home(home, {NEW}, False)
    done = powershell(f". '{RESOLVER}'; $path = Get-RepoHome $env:FIXTURE_HOME; "
                      "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($path))",
                      {"USERPROFILE": str(tmp_path), "FIXTURE_HOME": str(home)})
    assert done.returncode == 0, done.stderr
    assert Path(base64.b64decode(done.stdout.strip()).decode("utf-8")) == home / NEW
