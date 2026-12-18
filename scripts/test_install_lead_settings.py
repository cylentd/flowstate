"""Verify the Lead and wake installer profiles in disposable checkouts."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from install_layout import plan_profiles
from install_transaction import Plan, apply
from test_install_portable import home, repo, run_install

ROOT = Path(__file__).resolve().parents[1]
DENY = ["PowerShell", "Workflow", "ScheduleWakeup", "ReportFindings",
        "Agent(claude)", "Agent(general-purpose)", "Agent(statusline-setup)",
        "Agent(web-fetch)", "Agent(impeccable:impeccable-asset-producer)",
        "Agent(impeccable:impeccable-documenter)", "Agent(impeccable:impeccable-finish-reviewer)",
        "Agent(impeccable:impeccable-manual-edit-applier)"]
EXPLORE_PLAN_OFF = "CLAUDE_CODE_DISABLE_EXPLORE_PLAN_AGENTS"
DISCORD = "discord@claude-plugins-official"
# Skills a Lead never runs itself (its designer and writer workers run in worktrees, which keep them).
LEAD_NAME_ONLY = ["agent-browser", "frontend-design", "unslop", "design-kit", "humanizer",
                  "writing-hygiene", "web-design-guidelines", "impeccable:impeccable", "claude-api",
                  "claude-approvals", "schedule", "workflow-authoring",
                  "anthropic-skills:artifact-emulator", "fewer-permission-prompts", "update-config"]
SKILLS = {name: "name-only" for name in LEAD_NAME_ONLY}


def run_section(repo, check=False):
    plan = Plan()
    plan_profiles(plan, ROOT, repo.parent, repo)
    if not check:
        apply(plan)
    return plan


def test_fragment_denies_exactly_the_trimmed_tools():
    fragment = json.loads((ROOT / "claude/lead-settings.local.json").read_bytes())
    assert fragment["permissions"]["deny"] == DENY
    assert fragment["env"]["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert fragment["env"][EXPLORE_PLAN_OFF] == "1"
    assert fragment["enabledPlugins"] == {DISCORD: False}
    assert fragment["skillOverrides"] == SKILLS


def test_land_command_is_generic_and_one_simple_command():
    doc = (ROOT / "claude/lead-settings.md").read_text(encoding="utf-8")
    landing = (ROOT / "shared/landing.md").read_text(encoding="utf-8")
    section = landing.split("## Run the existing landing command\n", 1)[1].split("\n## ", 1)[0]
    blocks = re.findall(r"```text\n(.+?)\n```", section, re.S)
    assert len(blocks) == 1
    command = blocks[0]
    assert "<worktree>" in command
    assert "<FLOWSTATE_HOME>/shared/landing.md" in doc and "bounded_land.py" not in doc
    assert not re.search(r"t3-[0-9a-f]{8}", doc), "doc must not name a one-off worktree"
    assert "bounded_land.py run --repo" in command and command.endswith("-- python scripts/land.py --yes")
    sys.path.insert(0, str(ROOT / "shared/hooks"))
    import compound_check
    concrete = command.replace("<worktree>", ROOT.as_posix())
    assert compound_check.check(concrete) == []


def test_installer_never_expands_a_stray_env_folder():
    assert "%SystemDrive%" not in (ROOT / "scripts/lead_settings.py").read_text(encoding="utf-8")
    assert "%SystemDrive%" not in (ROOT / "install.py").read_text(encoding="utf-8-sig")


def test_merge_and_rerun_keep_local_settings(tmp_path):
    settings = tmp_path / ".claude/settings.local.json"
    settings.parent.mkdir()
    local = {"permissions": {"allow": ["Read"], "deny": ["Edit", "Workflow"]}, "other": [1],
             "env": {"LOCAL": "yes"}, "enabledPlugins": {DISCORD: True, "other": True}}
    settings.write_text(json.dumps(local), encoding="utf-8")
    init_repo(tmp_path)
    assert run_section(tmp_path).changes
    data = json.loads(settings.read_bytes())
    assert data == {"permissions": {"allow": ["Read"], "deny": ["Edit", "Workflow", *[v for v in DENY if v != "Workflow"]]},
                    "other": [1], "env": {"LOCAL": "yes", "ENABLE_CLAUDEAI_MCP_SERVERS": "false", EXPLORE_PLAN_OFF: "1"},
                    "enabledPlugins": {DISCORD: False, "other": True}, "skillOverrides": SKILLS}
    before = settings.stat().st_mtime_ns
    assert not run_section(tmp_path).changes
    assert settings.stat().st_mtime_ns == before


@pytest.mark.parametrize("owner", [".t3", ".claude"])
def test_worktrees_refused(tmp_path, owner):
    repo = tmp_path / owner / "worktrees/repo/t3-worker"
    repo.mkdir(parents=True)
    with pytest.raises(ValueError, match="refusing worktree target"):
        run_section(repo)
    assert not (repo / ".claude").exists()


def test_check_states_do_not_write(tmp_path):
    init_repo(tmp_path)
    settings = tmp_path / ".claude/settings.local.json"
    missing = run_section(tmp_path, check=True)
    assert missing.problems == 1 and missing.changes[0].before is None
    assert not settings.parent.exists()
    assert run_section(tmp_path).changes
    assert run_section(tmp_path, check=True).problems == 0
    settings.write_bytes(b'{}')
    drifted = run_section(tmp_path, check=True)
    assert drifted.problems == 1 and drifted.changes[0].before is not None
    assert settings.read_bytes() == b'{}'


def test_check_reports_the_lead_core_file(home, repo):
    result = run_install(home, "--check")
    assert re.search(r"^OK  lead-core present \d+ chars$", result.stdout, re.M), result.stdout


WAKE_ENV = {"CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
WAKE_ARGS = ["worktree", "add", "--detach", ".claude/wake-home", "origin/main"]


def load_installer():
    import importlib.util
    spec = importlib.util.spec_from_file_location("lead_settings_under_test", ROOT / "scripts/lead_settings.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fake_git(repo, calls):
    def git(args):
        calls.append(args)
        (repo / ".claude/wake-home").mkdir(parents=True)
    return git


def wake_settings(repo):
    return json.loads((repo / ".claude/wake-home/.claude/settings.local.json").read_bytes())


def test_wake_fragment_holds_exactly_the_two_env_keys():
    assert json.loads((ROOT / "claude/wake-settings.local.json").read_bytes()) == {"env": WAKE_ENV}


def test_wake_creates_the_home_detached_from_origin_main_and_merges_both_fragments(tmp_path):
    calls = []
    state = load_installer().sync_wake(tmp_path, False, git=fake_git(tmp_path, calls))
    assert (state, calls) == ("present", [WAKE_ARGS])
    lead = json.loads((ROOT / "claude/lead-settings.local.json").read_bytes())
    data = wake_settings(tmp_path)
    assert data["permissions"] == lead["permissions"]
    assert data["env"] == {**lead["env"], **WAKE_ENV}


def test_wake_accepts_an_existing_home_and_keeps_its_local_settings(tmp_path):
    settings = tmp_path / ".claude/wake-home/.claude/settings.local.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({"env": {"LOCAL": "yes"}, "permissions": {"deny": ["PowerShell"]}}), encoding="utf-8")
    calls = []
    installer = load_installer()
    assert installer.sync_wake(tmp_path, False, git=fake_git(tmp_path, calls)) == "present"
    assert calls == []
    data = wake_settings(tmp_path)
    assert data["env"]["LOCAL"] == "yes" and data["env"]["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
    assert data["permissions"]["deny"].count("PowerShell") == 1 and "Workflow" in data["permissions"]["deny"]
    before = settings.stat().st_mtime_ns
    assert installer.sync_wake(tmp_path, False, git=fake_git(tmp_path, calls)) == "present"
    assert settings.stat().st_mtime_ns == before


def test_wake_check_reports_missing_drifted_present_without_writing(tmp_path):
    installer = load_installer()
    calls = []
    assert installer.sync_wake(tmp_path, True, git=fake_git(tmp_path, calls)) == "missing"
    assert calls == [] and not (tmp_path / ".claude").exists()
    installer.sync_wake(tmp_path, False, git=fake_git(tmp_path, calls))
    assert installer.sync_wake(tmp_path, True, git=fake_git(tmp_path, calls)) == "present"
    settings = tmp_path / ".claude/wake-home/.claude/settings.local.json"
    settings.write_bytes(b"{}")
    assert installer.sync_wake(tmp_path, True, git=fake_git(tmp_path, calls)) == "drifted"
    assert settings.read_bytes() == b"{}"
    settings.unlink()
    assert installer.sync_wake(tmp_path, True, git=fake_git(tmp_path, calls)) == "missing"


@pytest.mark.parametrize("parts", [(".claude", "worktrees", "t3-x"), (".t3", "worktrees", "t3-x"),
                                   (".claude", "wake-home")])
def test_wake_refuses_worktree_and_wake_home_repos(tmp_path, parts):
    repo = tmp_path.joinpath(*parts)
    repo.mkdir(parents=True)
    calls = []
    with pytest.raises(ValueError, match="refusing"):
        load_installer().sync_wake(repo, False, git=fake_git(repo, calls))
    assert calls == []


def init_repo(path):
    subprocess.run(["git", "-C", str(path), "init", "-q"], check=True, capture_output=True)


def make_origin_repo(path):
    path.mkdir(exist_ok=True)
    git = ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run([*git, "init", "-q"], check=True, capture_output=True)
    empty_tree = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # git's well-known empty tree object id
    commit = subprocess.run([*git, "commit-tree", empty_tree, "-m", "x"], check=True,
                            capture_output=True, text=True).stdout.strip()
    subprocess.run([*git, "update-ref", "refs/remotes/origin/main", commit], check=True, capture_output=True)


def test_wake_cli_makes_a_real_detached_worktree_at_origin_main(tmp_path):
    repo = tmp_path / "repo"
    make_origin_repo(repo)
    result = subprocess.run([sys.executable, str(ROOT / "scripts/lead_settings.py"), str(repo), "--wake"],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "present"
    home = repo / ".claude/wake-home"
    head = subprocess.run(["git", "-C", str(home), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    origin = subprocess.run(["git", "-C", str(repo), "rev-parse", "origin/main"], capture_output=True, text=True).stdout
    assert head == origin
    branch = subprocess.run(["git", "-C", str(home), "symbolic-ref", "-q", "HEAD"], capture_output=True)
    assert branch.returncode != 0, "wake home must be detached"
    assert wake_settings(repo)["env"]["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"


def test_git_work_and_tidy_skip_the_wake_home():
    work = (ROOT / "scripts/work.ps1").read_text(encoding="utf-8-sig")
    assert r'EndsWith("\.claude\wake-home"' in work
    assert ".claude/wake-home" in (ROOT / "shared/skills/tidy/SKILL.md").read_text(encoding="utf-8")


def test_installer_reports_the_wake_home_under_the_wake_label(home, repo):
    make_origin_repo(repo)
    missing = run_install(home, "--check")
    assert f"FIX wake {repo}" in missing.stdout, missing.stdout + missing.stderr
    assert not (repo / ".claude/wake-home").exists()
    installed = run_install(home)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    assert wake_settings(repo)["env"]["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
    again = run_install(home, "--check")
    assert f"OK  wake {repo}" in again.stdout


def test_malformed_settings_are_reported_without_stopping_junction_repair(home, repo):
    settings = repo / ".claude/settings.local.json"
    settings.parent.mkdir()
    malformed = b'{"permissions":'
    settings.write_bytes(malformed)
    result = run_install(home)
    assert result.returncode == 0, result.stderr
    assert f"{settings} drifted" in result.stdout
    assert "FIX link" in result.stdout
    assert (home / ".claude/hooks").resolve() == (repo / "claude/hooks").resolve()
    assert settings.read_bytes() == malformed
