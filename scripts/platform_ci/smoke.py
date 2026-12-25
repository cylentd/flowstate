"""Exercise a clean install and land through its installed entry points."""

import json
import os
from pathlib import Path
import shlex
import sys

from flowstate_platform.folder_links import inspect
from stale_base import CLOCK_ENV, ENFORCE_FROM, EXIT_REFUSED

FIXTURE_GATE = """\
from pathlib import Path
import sys
rejected = Path('reject-platform-ci.txt').exists()
(Path.home() / 'platform-fixture-gate.txt').write_text('rejected' if rejected else 'accepted', encoding='utf-8')
sys.exit(7 if rejected else 0)
"""
CI_BRANCH = "platform-ci-fixture"
STALE_ALIAS = "!git show main:scripts/timelog.py | python"  # An older install's alias, which a reinstall replaces.
EXECUTABLE_MODE = 0o755


def installed_hook(command, hooks):
    argv = shlex.split(command)
    expected = hooks / "lead-core.py"
    if len(argv) != 2 or Path(argv[1]) != expected or not expected.is_file():
        raise ValueError(f"installed lead-core hook did not point to {expected}: {command}")
    return argv


def verify_land(expected, observed):
    for name in ("remote main", "local main", "detached HEAD", "branch"):
        wanted = "" if name == "branch" else expected
        if observed.get(name) != wanted:
            raise ValueError(f"{name}: expected {wanted!r}, got {observed.get(name)!r}")


def seed_checkout(run, root, home, scratch):
    origin = scratch / "github.com origin.git"  # Trigger the real pre-push rule through a local path.
    repo = home / "Projects" / "flowstate"
    repo.parent.mkdir(parents=True)
    run("git", "init", "--bare", "--initial-branch=main", str(origin))
    run("git", "clone", "--no-local", "--no-tags", "--single-branch", str(root), str(repo))
    run("git", "switch", "-C", "main", "HEAD", cwd=repo)
    run("git", "remote", "set-url", "origin", str(origin), cwd=repo)
    run("git", "config", "remote.origin.fetch", "+refs/heads/main:refs/remotes/origin/main", cwd=repo)
    gate = ["python", "platform-fixture-gate.py"]
    test = ["python", "-c", "from pathlib import Path; assert Path('accepted-platform-ci.txt').is_file()"]
    (repo / "platform-fixture-gate.py").write_text(FIXTURE_GATE, encoding="utf-8")
    config = repo / ".testsched.json"
    settings = json.loads(config.read_bytes())
    settings.pop("test_skip", None)
    settings.pop("docs_only", None)
    settings.update(test=test, test_full=test, branch_checks=[gate], after_land=None)
    config.write_text(json.dumps(settings), encoding="utf-8")
    # The fixture changes no tests. Freeze the seed so landing has no generated diff to fold.
    run(sys.executable, "shared/skills/testing/scripts/freeze.py", "--update", cwd=repo)
    commit(run, repo, "platform-fixture-gate.py", ".testsched.json", "tests/.frozen.json")
    run("git", "push", "--set-upstream", "origin", "main", cwd=repo)
    return repo, origin


def commit(run, repo, *files):
    run("git", "add", "--", *files, cwd=repo)
    run("git", "commit", "-m", "Platform CI fixture", cwd=repo)


def require_output(output, fragment):
    if fragment not in output:
        raise ValueError(f"missing output {fragment!r}")


def check_install(run, repo, home):
    installer = [sys.executable, str(repo / "install.py"), "--user-home", str(home)]
    require_output(run(*installer, "--check", expect=1), "problem(s)")
    first = run(*installer, "--extras", "all")
    guard = ("SKIP Windows guard status in an isolated home" if os.name == "nt"
             else "UNSUPPORTED Windows guard status requires Windows")
    require_output(first, guard)
    settings = home / ".claude/settings.json"
    before = settings.read_bytes(), settings.stat().st_mtime_ns
    require_output(run(*installer, "--check"), "0 problem(s)")
    run(*installer)
    require_output(run(*installer, "--check"), "0 problem(s)")
    if (settings.read_bytes(), settings.stat().st_mtime_ns) != before:
        raise ValueError("reinstall rewrote Claude settings")
    if (home / ".flowstate/personal-jobs").exists():
        raise ValueError("fresh install created a personal job bundle")
    check_drift(run, installer, repo)
    check_hooks(run, repo, home)
    check_launchers(run, repo, home)
    return guard


def check_drift(run, installer, repo):
    run("git", "config", "--global", "alias.timelog", STALE_ALIAS, cwd=repo)
    require_output(run(*installer, "--check", expect=1), "FIX gitconf")
    if run("git", "config", "--get", "alias.timelog", cwd=repo).strip() != STALE_ALIAS:
        raise ValueError("check changed the drifted alias")
    run(*installer)
    require_output(run(*installer, "--check"), "0 problem(s)")
    require_output(run("git", "timelog", "--runs", cwd=repo), "no land log at")


def check_hooks(run, repo, home):
    hooks = home / ".claude/hooks"
    if not inspect(hooks).points_to(repo / "claude/hooks"):
        raise ValueError("Claude hooks directory is not linked to the checkout")
    configured = run("git", "config", "--path", "--get", "core.hooksPath", cwd=repo).strip()
    if Path(configured) != repo / "git-hooks":
        raise ValueError(f"unexpected Git hook directory: {configured}")
    check_pre_commit(run, repo)
    settings = json.loads((home / ".claude/settings.json").read_bytes())
    hooks_config = settings["hooks"]["UserPromptSubmit"][0]["hooks"]
    command = hooks_config[0]["command"]
    argv = installed_hook(command, hooks)
    output = run(*argv, stdin='{"prompt": "ticket-wake demo"}')
    if output != (repo / "claude/lead-core.md").read_text(encoding="utf-8"):
        raise ValueError("installed hook did not emit the checkout's Lead rules")


def check_pre_commit(run, repo):
    entry = run("git", "ls-tree", "HEAD", "git-hooks/pre-commit", cwd=repo)
    if not entry.startswith("100755 blob "):
        raise ValueError(f"installed pre-commit is not executable in Git: {entry.strip()}")
    before = sha(run, repo, "HEAD")
    output = run("git", "commit", "--allow-empty", "-m", "Platform CI main guard", cwd=repo, expect=1)
    require_output(output, "pre-commit: refusing to commit directly on 'main'.")
    if sha(run, repo, "HEAD") != before:
        raise ValueError("pre-commit refusal moved main HEAD")


def check_launchers(run, repo, home):
    fake_bin = home / "fixture-bin"
    fake_bin.mkdir()
    if os.name == "nt":
        (fake_bin / "claude.cmd").write_text('@echo off\necho %CLAUDE_CONDUCTOR_PATH%\necho %*\n',
                                             encoding="utf-8")
        (home / "Github").mkdir(exist_ok=True)
        setup = f". '{(home / '.flowstate/env.ps1').as_posix()}'"
        output = run("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                     f"{setup}; & claude-conductor.cmd flowstate",
                     path_prefix=fake_bin)
        launcher_output(output, repo)
    else:
        fake = fake_bin / "claude"
        fake.write_text('#!/bin/sh\nprintf "%s\\n" "$CLAUDE_CONDUCTOR_PATH" "$@"\n', encoding="utf-8")
        fake.chmod(EXECUTABLE_MODE)
        output = run("bash", "-c", '. "$HOME/.profile"; claude-conductor flowstate --label "two words"',
                     path_prefix=fake_bin)
        launcher_output(output, repo)
        if output.splitlines()[-3:] != ["--label", "two words", "/lead greet"]:
            raise ValueError("launcher lost Claude argument boundaries")


def launcher_output(output, repo):
    if Path(output.splitlines()[0]) != repo:
        raise ValueError(f"launcher resolved the wrong checkout: {output}")
    require_output(output, "/lead greet")


def exercise_land(run, repo, origin, scratch, home):
    worktree = scratch / "land worktree"
    run("git", "worktree", "add", "-b", CI_BRANCH, str(worktree), "main", cwd=repo)
    reject = worktree / "reject-platform-ci.txt"
    reject.write_text("fixture gate must reject me\n", encoding="utf-8")
    commit(run, worktree, reject.name)
    before = sha(run, origin, "main")
    require_output(run("git", "push", "origin", "HEAD:main", cwd=worktree, expect=1),
                   "pre-push: this repo lands through scripts/land.py")
    land = [sys.executable, "scripts/land.py", "--direct", "--yes"]
    output = run(*land, cwd=worktree, expect=1, queued_land=True)
    require_output(output, "exit code 7")
    receipt = home / "platform-fixture-gate.txt"
    require_output(receipt.read_text(encoding="utf-8"), "rejected")
    if sha(run, origin, "main") != before:
        raise ValueError("failed gate moved the remote main")
    run("git", "rm", reject.name, cwd=worktree)
    accepted = worktree / "accepted-platform-ci.txt"
    accepted.write_text("fixture gate must accept me\n", encoding="utf-8")
    run("git", "add", "--", accepted.name, cwd=worktree)
    run("git", "commit", "--amend", "--no-edit", cwd=worktree)
    expected = sha(run, worktree, "HEAD")
    output = run(*land, cwd=worktree, queued_land=True)
    if "landing without the stale-base check" in output or "stale-base check could not run" in output:
        raise ValueError("installed land skipped the stale-base guard")
    require_output(receipt.read_text(encoding="utf-8"), "accepted")
    run("git", "symbolic-ref", "--quiet", "HEAD", cwd=worktree, expect=1)
    observed = {"remote main": sha(run, origin, "main"), "local main": sha(run, repo, "main"),
                "detached HEAD": sha(run, worktree, "HEAD"),
                "branch": run("git", "branch", "--list", CI_BRANCH, cwd=repo).strip()}
    verify_land(expected, observed)
    stale_guard_remote = check_stale_guard(run, worktree, origin, before, expected)
    return {"rejected_remote": before, "expected": expected, **observed, "stale_guard_remote": stale_guard_remote}


def check_stale_guard(run, worktree, origin, before, landed):
    branch = "platform-ci-stale"
    run("git", "switch", "-c", branch, before, cwd=worktree)
    changed = worktree / "stale-platform-ci.txt"
    changed.write_text("stale fixture change\n", encoding="utf-8")
    commit(run, worktree, changed.name)
    run("git", "reset", "--soft", "origin/main", cwd=worktree)
    run("git", "commit", "-m", "Stale platform fixture squash", cwd=worktree)
    output = run("git", "land", "main", cwd=worktree, expect=EXIT_REFUSED,
                 extra_env={CLOCK_ENV: ENFORCE_FROM.isoformat()})
    require_output(output, "stale-base: refusing the land")
    observed = sha(run, origin, "main")
    if observed != landed:
        raise ValueError("stale-base guard moved the remote main")
    return observed


def check_uninstall(run, repo, home):
    uninstaller = [sys.executable, str(repo / "install.py"), "--user-home", str(home), "--uninstall"]
    run(*uninstaller)
    installed = (".claude/settings.json", ".claude/hooks", ".claude/CLAUDE.md", ".codex/AGENTS.md", ".gitconfig")
    left = [name for name in installed if (home / name).exists()]
    if left:
        raise ValueError(f"uninstall left {', '.join(left)}")
    require_output(run(*uninstaller), "Nothing to remove.")


def sha(run, repo, ref):
    return run("git", "rev-parse", "--verify", ref, cwd=repo).strip()
