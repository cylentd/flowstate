"""Exercise the root installer in disposable homes and canonical checkouts."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from personal_jobs import LEGACY_CATALOG
from flowstate_platform.folder_links import ensure

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(("shell", "existing", "expected"), [
    ("zsh", (), ".zprofile"),
    ("bash", (".bash_profile", ".bash_login"), ".bash_profile"),
    ("bash", (".bash_login",), ".bash_login"),
    ("bash", (), ".profile"),
    ("sh", (".bash_profile",), ".profile"),
])
def test_login_shell_reads_installed_environment(tmp_path, shell, existing, expected):
    from install_entrypoints import login_profile
    for name in existing:
        (tmp_path / name).touch()
    assert login_profile(tmp_path, f"/bin/{shell}") == tmp_path / expected


@pytest.fixture
def home(tmp_path):
    return tmp_path / "portable home é"


@pytest.fixture
def repo(home):
    checkout = home / "Projects\x2fflowstate"
    for name in ("claude", "git", "git-hooks", "bin", "testsched", "shared/hooks", "shared/skills",
                 "shared/scripts", "packages/agent-framework/references", "codex"):
        shutil.copytree(ROOT / name, checkout / name,
                        ignore=shutil.ignore_patterns("__pycache__", ".git", ".pytest_cache"))
    shutil.copyfile(ROOT / "shared/instructions.md", checkout / "shared/instructions.md")
    git(checkout, "init", "-q", "-b", "main")
    return checkout


def git(repo, *args):
    config = repo.parent.parent / ".gitconfig"
    env = {**os.environ, "GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                          text=True, encoding="utf-8", check=True, env=env).stdout.strip()


def run_install(home, *args):
    return subprocess.run([sys.executable, str(ROOT / "install.py"), "--user-home", str(home), *args],
                          env=isolated_env(home), capture_output=True, text=True, encoding="utf-8")


def isolated_env(home):
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"), "PYTHONIOENCODING": "utf-8"}
    env.pop("FLOWSTATE_HOME", None)
    return env


def installed(home, *args):
    result = run_install(home, *args)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def publish_base(repo, origin):
    git(repo, "config", "user.name", "T")
    git(repo, "config", "user.email", "t@example.test")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-q", "origin", "main")
    git(repo, "fetch", "-q", "origin")


def test_a_checkout_outside_the_usual_place_is_told_where_to_go(home):
    usual = home / "Projects\x2fflowstate"
    result = run_install(home)
    assert (result.returncode, result.stdout) == (1, "")
    assert f"no checkout at {usual}" in result.stderr
    assert "FLOWSTATE_HOME" in result.stderr and "--repo" in result.stderr


def test_install_check_fails_when_origin_main_is_unknown(home, repo):
    installed(home)
    result = run_install(home, "--check")

    assert result.returncode == 1
    assert "FIX live-checkout" in result.stdout and "unknown ref or not a git repo" in result.stdout
    assert "level with" not in result.stdout and "fix: git -C" in result.stdout


def test_install_check_and_reinstall_are_idempotent(home, repo, tmp_path):
    publish_base(repo, tmp_path / "origin.git")
    assert run_install(home, "--check").returncode == 1
    assert not (home / ".claude").exists()
    installed(home)
    settings = home / ".claude/settings.json"
    before = settings.stat().st_mtime_ns
    installed(home, "--check")
    installed(home)
    assert settings.stat().st_mtime_ns == before
    assert (home / ".claude/hooks").resolve() == (repo / "claude/hooks").resolve()
    assert (home / ".agents/references").resolve() == (repo / "packages/agent-framework/references").resolve()
    assert not (home / ".flowstate/personal-jobs").exists()


def test_install_check_fails_when_the_checkout_is_behind_origin_main(home, repo, tmp_path):
    publish_base(repo, tmp_path / "origin.git")
    installed(home)
    assert "live-checkout" in installed(home, "--check")

    git(repo, "-c", "core.hooksPath=", "commit", "--allow-empty", "-qm", "newer")
    git(repo, "-c", "core.hooksPath=", "push", "-q", "origin", "main")
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    result = run_install(home, "--check")

    assert result.returncode == 1
    assert "FIX live-checkout" in result.stdout and "1 commit" in result.stdout
    assert f"git -C {repo.resolve()} merge --ff-only origin/main" in result.stdout


def test_installer_syncs_visual_direction_lead_role_and_playbook(home, repo, tmp_path):
    publish_base(repo, tmp_path / "origin.git")
    installed(home)
    agent = home / ".claude/agents/visual-direction-lead.md"
    playbook = "skills/visual-direction-lead/SKILL.md"
    assert agent.resolve(strict=True) == repo / "claude/agents/visual-direction-lead.md"
    assert (home / ".claude" / playbook).resolve(strict=True) == repo / "shared" / playbook
    assert (home / ".agents" / playbook).resolve(strict=True) == repo / "shared" / playbook
    assert "0 problem(s)" in installed(home, "--check")


def test_settings_render_hooks_and_capture_local_edits(home, repo):
    installed(home)
    settings = home / ".claude/settings.json"
    config = json.loads(settings.read_bytes())
    command = config["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    assert (home / ".claude/hooks/conductor-read-cap.py").as_posix() in command
    assert '"~/.claude/hooks/conductor-read-cap.py"' not in command
    config["permissions"]["allow"].append("LocalRule")
    settings.write_text(json.dumps(config), encoding="utf-8")
    installed(home, "--capture")
    snapshot = (repo / "claude/settings.json").read_text(encoding="utf-8")
    assert "LocalRule" in json.loads(snapshot)["permissions"]["allow"]
    assert home.as_posix() not in snapshot


@pytest.fixture
def old(home):
    source = home / "Github\x2fagent-config"
    (source / "scripts").mkdir(parents=True)
    (source / "claude/hooks").mkdir(parents=True)
    (source / "scripts/personal_jobs.py").write_text('PERSONAL_SCRIPT_PATHS = ("scripts/sample.ps1",)')
    for name in ("scripts/sample.ps1", LEGACY_CATALOG):
        (source / name).write_bytes(b"pre-upgrade bytes")
    ensure(home / ".claude/hooks", source / "claude/hooks", set())
    return source


def test_upgrade_archives_pre_upgrade_bytes_and_rollback_restores_owned_link(home, repo, old):
    xml = old / "paused-task.xml"
    xml.write_bytes(b"<Task><Enabled>false</Enabled></Task>")
    installed(home, "--upgrade-from", str(old), "--archive-config", f"tasks/paused.xml={xml}")
    bundle = home / ".flowstate/personal-jobs"
    assert (bundle / "scripts/sample.ps1").read_bytes() == b"pre-upgrade bytes"
    assert (home / ".claude/hooks").resolve() == (repo / "claude/hooks").resolve()
    installed(home, "--rollback")
    assert (home / ".claude/hooks").resolve() == (old / "claude/hooks").resolve()
    assert (bundle / "manifest.json").is_file()
    assert (bundle / "config/tasks/paused.xml").read_bytes() == b"<Task><Enabled>false</Enabled></Task>"


def test_upgrade_refuses_tampered_archive_before_relinking(home, repo, old):
    installed(home, "--upgrade-from", str(old))
    installed(home, "--rollback")
    (home / ".flowstate/personal-jobs/scripts/sample.ps1").write_bytes(b"modified")
    result = run_install(home, "--upgrade-from", str(old))
    assert result.returncode != 0
    assert "personal bundle differs" in result.stderr
    assert (home / ".claude/hooks").resolve() == (old / "claude/hooks").resolve()


def test_upgrade_preserves_divergent_settings_and_refuses_to_clobber_later_edits(home, repo, old):
    config = home / ".claude/settings.json"
    config.write_bytes(b'{"model": "custom", "permissions": {"deny": ["Edit"]}}')
    output = installed(home, "--upgrade-from", str(old))
    assert "weekly-review-rollup" in output
    assert all(name not in output for name in ("sample-scan", "worker-app-flake", "TCG Restock Watch"))
    assert json.loads(config.read_bytes())["model"] == "custom"
    assert "Edit" in json.loads(config.read_bytes())["permissions"]["deny"]
    config.write_bytes(b'{"model": "changed after upgrade"}')
    result = run_install(home, "--rollback")
    assert "changed since upgrade" in result.stderr
    assert (home / ".claude/hooks").resolve() == (repo / "claude/hooks").resolve()


def test_upgrade_recovers_owned_links_after_failed_verification(home, repo, old):
    (repo / "shared/skills/testing/framework/PROVENANCE.json").unlink()
    result = run_install(home, "--upgrade-from", str(old))
    assert result.returncode == 1
    assert "installed test strategy did not pass verification" in result.stderr
    assert (home / ".claude/hooks").resolve() == (old / "claude/hooks").resolve()
    assert not (home / ".gitconfig").exists()
    assert not (home / ".flowstate/install-upgrade.json").exists()
    assert (home / ".flowstate/personal-jobs/manifest.json").is_file()


def test_install_repairs_dangling_owned_link(home, repo, old):
    (old / "claude/hooks").rmdir()
    installed(home, "--repo", str(repo))
    assert (home / ".claude/hooks").resolve() == (repo / "claude/hooks").resolve()


@pytest.mark.parametrize("shell", ["powershell.exe"] if os.name == "nt" else [])
def test_windows_shim_checks_and_captures_with_python_exit_status(home, repo, shell, tmp_path):
    publish_base(repo, tmp_path / "origin.git")
    command = [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "install.ps1"),
               "-UserHome", str(home)]
    env = isolated_env(home)
    # install.ps1 runs `python` from PATH; the check compares against the interpreter the test installed with
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    options = dict(env=env, capture_output=True, text=True, encoding="utf-8")
    assert subprocess.run([*command, "-Check"], **options).returncode == 1
    installed(home)
    checked = subprocess.run([*command, "-Check"], **options)
    assert checked.returncode == 0, checked.stdout
    status = home / ".claude/statusline.py"
    status.write_bytes(b"# local snapshot\n")
    assert subprocess.run([*command, "-Capture"], **options).returncode == 0
    assert (repo / "claude/statusline.py").read_bytes() == b"# local snapshot\n"


def test_installed_lead_core_hook_injects_the_checkout_rules(home, repo):
    installed(home)
    settings = json.loads((home / ".claude/settings.json").read_bytes())
    entry = settings["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
    assert (home / ".claude/hooks/lead-core.py").as_posix() in entry
    result = subprocess.run([sys.executable, str(home / ".claude/hooks/lead-core.py")],
                            input='{"prompt": "ticket-wake demo"}', env=isolated_env(home), capture_output=True,
                            text=True, encoding="utf-8", check=True)
    assert result.stdout == (repo / "claude/lead-core.md").read_text(encoding="utf-8")


def test_posix_conductor_forwards_repo_and_claude_arguments(home, repo):
    shell = "sh" if os.name != "nt" else Path(git(repo, "--exec-path")).parents[2] / "bin/bash.exe"
    launcher = repo / "bin/claude-conductor"
    launcher.chmod(launcher.stat().st_mode | 0o100)
    lead = repo / "bin/claude-lead"
    lead.chmod(lead.stat().st_mode | 0o100)
    fake = home / "claude"
    fake.write_bytes(b'#!/bin/sh\nprintf "%s\\n" "$CLAUDE_CONDUCTOR" "$PWD" "$@"\n')
    fake.chmod(fake.stat().st_mode | 0o100)
    env = dict(isolated_env(home), PATH=os.pathsep.join((str(home), os.environ["PATH"])))
    result = subprocess.run([str(shell), launcher.as_posix(), "flowstate", "--label", "two words"],
                            capture_output=True, text=True, encoding="utf-8", env=env, check=True)
    lines = result.stdout.splitlines()
    assert lines[0] == "flowstate" and lines[2:4] == ["--name", "lead-flowstate"]
    assert lines[-3:] == ["--label", "two words", "/lead greet"]


def test_install_exposes_domain_references_without_inlining_into_codex_agents(home, repo):
    installed(home, "--extras", "rules")  # The Codex file is part of the house rules.
    source_domains = ROOT / "packages/agent-framework/references/domains"
    installed_domains = home / ".agents/references/domains"
    expected = sorted(p.name for p in source_domains.glob("*.md"))
    actual = sorted(p.name for p in installed_domains.glob("*.md"))
    assert expected and actual == expected
    agents_md = (home / ".codex/AGENTS.md").read_text(encoding="utf-8")
    assert "~/.agents/references/domains/" in agents_md
    assert "| Repo | What it is for | Reach for it when |" not in agents_md
    for shelf in source_domains.glob("*.md"):
        title = shelf.read_text(encoding="utf-8").splitlines()[0].strip()
        assert title not in agents_md, f"{shelf.name} title was inlined into AGENTS.md"


def test_install_fails_cleanly_when_domain_reference_index_is_missing(home, repo):
    (repo / "packages/agent-framework/references/domains/index.md").unlink()
    result = run_install(home)
    assert result.returncode == 1
    assert "domain reference index missing" in result.stderr


def test_lead_domain_packs_point_to_existing_reference_shelves():
    import re

    domains_dir = ROOT / "packages/agent-framework/references/domains"
    packs = sorted((ROOT / "shared/skills/lead/reference/domains").glob("*.md"))
    assert {"game.md", "sim.md", "web-ui.md", "poller.md"} <= {p.name for p in packs}
    pattern = re.compile(r"~/.agents/references/domains/([a-z0-9-]+\.md)")
    refs = {p.name: pattern.findall(p.read_text(encoding="utf-8")) for p in packs}
    assert all(refs.values()), refs
    missing = [(pack, name) for pack, names in refs.items() for name in names if not (domains_dir / name).is_file()]
    assert missing == []


def test_install_exposes_build_humanoid_skill(home, repo):
    installed(home, "--extras", "none")
    skill = home / ".agents/skills/build-humanoid/SKILL.md"
    assert skill.is_file()
    assert skill.samefile(repo / "shared/skills/build-humanoid/SKILL.md")
    header = skill.read_text(encoding="utf-8").split("---", 2)[1]
    assert "name: build-humanoid" in header.splitlines()
    assert "description:" in header


def test_installed_humanoid_separates_cached_replay_from_guarded_build(home, repo):
    installed(home, "--extras", "none")
    guide = (home / ".agents/skills/build-humanoid/SKILL.md").read_text(encoding="utf-8")
    replay, heading, build = guide.partition("## Build a fresh rig")
    assert heading and "BUILD_HUMANOID.md" in replay
    command = "python -B -m studio.recipe"
    assert replay.index("explicit private author permission") < replay.index(command)
    assert [line for line in replay.splitlines() if command in line] == [
        f"{command} run-a --author-permission --credits 0",
        f"{command} run-b --author-permission --credits 0 --match run-a",
    ]
    required = ("inputs.json", "result.json", "matched", "take.json", "clearance.json", "ticks", "SHA-256")
    assert all(term in replay for term in required)
    assert "host-approved guard" in build and "CPU queue" in build and "Stop if" in build
    assert "--python build_character.py" not in guide


def test_installed_playtest_handoffs(home, repo):
    installed(home, "--extras", "none")
    skills = home / ".agents/skills"
    guide = (skills / "lead/reference/playtest.md").read_text(encoding="utf-8")
    for role in ("ea", "lead", "coordinator", "launch-game"):
        text = (skills / role / "SKILL.md").read_text(encoding="utf-8")
        assert "reference/playtest.md" in text
    assert "--update" in text.split("## 5. Finish")[1]
    assert all(word in guide for word in ("environment", "build", "baseline", "unknown", "changes",
                                          "excluded", "issues", "device", "tested", "checks", "expect"))


def test_installed_game_paths_require_entry_checks_before_publish(home, repo):
    installed(home, "--extras", "none")
    skills = home / ".agents/skills"
    pack = skills / "lead/reference/domains/game.md"
    game = pack.read_text(encoding="utf-8")
    day_one = game.split("## Day-one requirements")[1].split("## ")[0]
    launch = (skills / "launch-game/SKILL.md").read_text(encoding="utf-8")
    build = launch.split("## 2. Build")[1].split("## 3. Plan")[0]
    assert "first playable" in day_one.lower()
    assert "~/.agents/references/domains/game-brief.md" in day_one
    assert "(#player-entry-checks)" in day_one and "## Player entry checks" in game
    assert "(../lead/reference/domains/game.md#player-entry-checks)" in build
    assert "--update" in build and "stop" in build.lower()


@pytest.mark.parametrize("terms", [
    ("first playable", "title scene", "quick play", "explicit", "start"),
    ("multiplayer", "customization", "invite", "join"),
    ("controls", "help", "audio", "graphics", "accessibility", "remember", "reduced motion"),
    ("loading", "retry", "pause", "resume", "results", "replay", "menu"),
])
def test_copied_game_brief_includes_player_journey(terms):
    brief = ROOT / "packages/agent-framework/references/domains/game-brief.md"
    template = brief.read_text(encoding="utf-8").split("```text")[1].split("```")[0].lower()
    assert not [term for term in terms if term not in template]


@pytest.mark.parametrize(("visit", "terms"), [
    ("first visit", ("title", "quick play", "idle", "help", "controls")),
    ("return", ("reload", "audio", "graphics", "accessibility", "reduced motion")),
    ("invite", ("room", "join", "settings", "retry")),
    ("play", ("loading", "retry", "pause", "resume", "results", "replay", "menu")),
])
def test_game_release_checks_cover_both_devices_and_expected_outcomes(visit, terms):
    pack = ROOT / "shared/skills/lead/reference/domains/game.md"
    checks = pack.read_text(encoding="utf-8").lower().split("## player entry checks")[1].split("## ")[0]
    scope = checks.split("- **")[0]
    assert all(word in scope for word in ("phone", "desktop", "release", "update"))
    scenario = checks.split(f"- **{visit}**")[1].split("- **")[0]
    assert not [term for term in terms if term not in scenario]


def test_game_domain_pack_points_to_game_dev_without_inlining_tables():
    packs = sorted((ROOT / "shared/skills/lead/reference/domains").glob("*.md"))
    inlined = [p.name for p in packs if "| Repo | What it is for |" in p.read_text(encoding="utf-8")]
    assert inlined == []
    game_text = (ROOT / "shared/skills/lead/reference/domains/game.md").read_text(encoding="utf-8")
    assert "~/.agents/references/domains/game-dev.md" in game_text
    assert "pixijs/pixijs" not in game_text


def test_domain_index_and_lead_prompts_wire_progressive_disclosure():
    index_text = (ROOT / "packages/agent-framework/references/domains/index.md").read_text(encoding="utf-8")
    missing_owners = [name for name in ("game.md", "sim.md", "web-ui.md", "poller.md") if name not in index_text]
    assert missing_owners == []
    assert "~/.agents/references/domains/*.md" in (ROOT / "shared/skills/lead/SKILL.md").read_text(encoding="utf-8")
    assert "~/.agents/references/domains/*.md" in (ROOT / "claude/lead-core.md").read_text(encoding="utf-8")



def test_wake_checkout_and_rollback_support_deep_schema_paths(tmp_path, monkeypatch):
    from install_transaction import Change
    monkeypatch.delenv("GIT_CONFIG_COUNT", raising=False)
    git(tmp_path, "init", "-q")
    schema = Path(*(["schema"] * 32), "types.xsd")
    (tmp_path / schema).parent.mkdir(parents=True)
    (tmp_path / schema).touch()
    git(tmp_path, "-c", "core.longpaths=true", "add", ".")
    git(tmp_path, "-c", "core.longpaths=true", "-c", "user.name=T", "-c", "user.email=t@example.test", "commit", "-qm", "schema")
    wake = tmp_path / ".claude/wake-home"
    change = Change("wake", str(wake), None, [git(tmp_path, "rev-parse", "HEAD")])
    change.apply()
    assert (wake / schema).is_file()
    change.apply(rollback=True)
    assert not wake.exists()
