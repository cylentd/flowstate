"""Offline landing safety tests using real Git and a disposable remote."""
from types import SimpleNamespace

import pytest

from test_land import (STRICT_PROTECTION, checkout, fallback_checkout, git, github_fixture, isolated,
                       land, land_entry, pre_push_hooks, scratch, sha)


@pytest.mark.parametrize(("actions", "protection", "mode"), [
    (False, None, "--prepare-pr"), (True, None, "--open-pr"),
    (False, STRICT_PROTECTION, "--open-pr"),
])
def test_explicit_pr_refuses_without_host_freshness(github_fixture, actions, protection, mode):
    origin, _, calls = github_fixture
    calls.actions, calls.protection = actions, protection
    base = sha(origin, "main")

    assert land_entry.main([mode, "--yes"]) == 1
    assert sha(origin, "main") == base
    assert git(origin, "branch", "--list", "task").stdout == ""


@pytest.mark.parametrize("actions", [False, True])
def test_default_uses_direct_ff_when_host_has_no_requirements(github_fixture, actions):
    origin, worktree, calls = github_fixture
    calls.actions, calls.protection = actions, None
    head = sha(worktree)

    assert land_entry.main(["--yes"]) == 0
    assert sha(origin, "main") == head
    assert git(origin, "branch", "--list", "task").stdout == ""


PLAN_403 = "gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)"


def test_default_lands_directly_when_plan_has_no_rulesets(github_fixture):
    origin, worktree, calls = github_fixture
    calls.protection, calls.rules = None, PLAN_403
    head = sha(worktree)

    assert land_entry.main(["--yes"]) == 0
    assert sha(origin, "main") == head


def test_plan_403_does_not_hide_classic_protection(github_fixture):
    origin, _, calls = github_fixture
    calls.protection, calls.rules = {"required_pull_request_reviews": {}}, PLAN_403
    base = sha(origin, "main")

    assert land_entry.main(["--yes"]) == 1
    assert sha(origin, "main") == base


@pytest.mark.parametrize("message", [
    "gh: API rate limit exceeded (HTTP 403)", "gh: Not Found (HTTP 404)",
    "gh: API rate limit exceeded. Upgrade to GitHub Pro for more (HTTP 403)"])
def test_default_refuses_other_rules_lookup_failures(github_fixture, message):
    origin, _, calls = github_fixture
    calls.protection, calls.rules = None, message
    base = sha(origin, "main")

    assert land_entry.main(["--yes"]) == 1
    assert sha(origin, "main") == base


@pytest.mark.parametrize(("actions", "protection", "rules"), [
    (None, None, []),
    (False, STRICT_PROTECTION, []),
    (True, {"required_status_checks": {"strict": False, "contexts": ["build"]}}, []),
    (True, {"required_pull_request_reviews": {"required_approving_review_count": 1}}, []),
    (True, None, [{"type": "merge_queue"}]),
])
def test_default_refuses_unknown_or_required_host_policy(github_fixture, actions, protection, rules):
    origin, _, calls = github_fixture
    calls.actions, calls.protection, calls.rules = actions, protection, rules
    base = sha(origin, "main")

    assert land_entry.main(["--yes"]) == 1
    assert sha(origin, "main") == base
    assert git(origin, "branch", "--list", "task").stdout == ""


@pytest.mark.parametrize(("host_state", "exit_code"), [("CLEAN", 0), ("BLOCKED", 2), ("BEHIND", 2)])
def test_admin_exempt_protection_still_waits_for_a_clean_pr(github_fixture, host_state, exit_code):
    origin, _, calls = github_fixture
    calls.protection = {**STRICT_PROTECTION, "enforce_admins": {"enabled": False}}
    calls.state = host_state
    base = sha(origin, "main")

    assert land_entry.main(["--yes"]) == exit_code
    assert (sha(origin, "main") == base) is (exit_code == 2)


@pytest.mark.parametrize(("bypass", "exit_code"), [({}, 1), ({"bypass_actors": []}, 0)])
def test_strict_ruleset_requires_visible_empty_bypass_list(github_fixture, bypass, exit_code):
    _, _, calls = github_fixture
    calls.protection = None
    calls.rules = [{"type": "required_status_checks", "ruleset_id": 7, "parameters": {
        "strict_required_status_checks_policy": True, "required_status_checks": [{"context": "build"}]}}]
    calls.ruleset = bypass

    assert land_entry.main(["--yes", "--open-pr"]) == exit_code
    assert any("POST" in call for call in calls) is (exit_code == 0)


def test_pr_head_cannot_contain_unpublished_commits_between_head_and_checked_base(github_fixture):
    origin, worktree, _ = github_fixture
    git(worktree, "commit", "--allow-empty", "-qm", "extra task commit")

    assert land_entry.main(["--yes", "--open-pr"]) == 1
    assert git(origin, "branch", "--list", "task").stdout == ""


def test_pr_merge_with_wrong_first_parent_is_refused(github_fixture, capsys):
    origin, worktree, calls = github_fixture
    calls.merge_parent = sha(worktree)

    assert land_entry.main(["--yes"]) == 1
    assert "first parent differs from the verified base" in capsys.readouterr().err
    assert sha(worktree.parent / "main") != sha(origin, "main")


@pytest.fixture
def host_merged(github_fixture):
    origin, worktree, _ = github_fixture
    head = sha(worktree)
    assert land_entry.main(["--yes"]) == 0
    return worktree, head, sha(origin, "main")


@pytest.mark.parametrize("switch", ["branch", "head"])
def test_verify_merge_rejects_switched_checkout_before_hooks(host_merged, monkeypatch, switch):
    worktree, head, merged = host_merged
    if switch == "branch":
        git(worktree, "switch", "-c", "other")
    else:
        git(worktree, "commit", "--allow-empty", "-qm", "different head")
    def unexpected(*args):
        pytest.fail("ran after-land from the wrong checkout")
    monkeypatch.setattr(land_entry.land_worktree, "after_landing", unexpected)
    args = SimpleNamespace(verify_merge=merged, expected_head=head, expected_branch="task", yes=True, dry_run=False)

    with pytest.raises(ValueError, match="verified branch or head"):
        land_entry.checked_land(args, {}, lambda _: None)


@pytest.mark.parametrize("state", ["clean", "dirty", "diverged"])
def test_pr_refreshes_only_clean_fast_forwardable_main(github_fixture, state):
    origin, worktree, _ = github_fixture
    main = worktree.parent / "main"
    if state == "dirty":
        (main / "check.py").write_text("# local edit\n", encoding="utf-8")
    if state == "diverged":
        git(main, "commit", "--allow-empty", "-qm", "local main commit")
    before = sha(main)

    assert land_entry.main(["--yes"]) == 0
    assert sha(main) == (sha(origin, "main") if state == "clean" else before)
    assert (main / "check.py").read_text(encoding="utf-8").startswith("# local edit") is (state == "dirty")


def test_untracked_files_do_not_block_the_live_fast_forward(github_fixture, capsys):
    origin, worktree, _ = github_fixture
    main = worktree.parent / "main"
    (main / "untracked").touch()

    assert land_entry.main(["--yes"]) == 0
    assert sha(main) == sha(origin, "main")
    assert (main / "untracked").exists()
    assert "LIVE CHECKOUT BEHIND" not in capsys.readouterr().out


@pytest.mark.parametrize(("state", "reason"), [
    ("tracked", "tracked changes"), ("detour", "not on main"), ("diverged", "diverged"),
])
def test_skipped_live_fast_forward_prints_one_loud_line(github_fixture, capsys, state, reason):
    _, worktree, _ = github_fixture
    main = worktree.parent / "main"
    if state == "tracked":
        (main / "check.py").write_text("# local edit\n", encoding="utf-8")
    if state == "detour":
        git(main, "switch", "-qc", "detour")
    if state == "diverged":
        git(main, "commit", "--allow-empty", "-qm", "local main commit")

    assert land_entry.main(["--yes"]) == 0
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("LIVE CHECKOUT BEHIND:")]
    assert len(lines) == 1
    assert str(main) in lines[0] and "1 commit" in lines[0] and reason in lines[0]


def test_live_checkout_behind_counts_only_missing_commits(github_fixture):
    _, worktree, _ = github_fixture
    main = worktree.parent / "main"

    assert land_entry.land_worktree.live_checkout_behind(main, "origin/main") == 0
    assert land_entry.main(["--yes"]) == 0
    git(main, "reset", "-q", "--hard", "HEAD~1")
    assert land_entry.land_worktree.live_checkout_behind(main, "origin/main") == 1
    git(main, "reset", "-q", "--hard", "origin/main")
    git(main, "commit", "--allow-empty", "-qm", "ahead")
    assert land_entry.land_worktree.live_checkout_behind(main, "origin/main") == 0


def test_live_checkout_behind_refuses_a_root_that_is_not_a_git_repo(tmp_path, capsys):
    plain = tmp_path / "plain"
    plain.mkdir()

    with pytest.raises(ValueError, match="not a git repo"):
        land_entry.land_worktree.live_checkout_behind(plain, "origin/main")
    land_entry.land_worktree.report_live_checkout(plain, "abc123", None)
    out = capsys.readouterr().out
    assert out.startswith("LIVE CHECKOUT BEHIND:") and "cannot be compared" in out and "abc123" in out


def test_live_checkout_behind_refuses_a_repo_without_the_ref(github_fixture):
    _, worktree, _ = github_fixture
    main = worktree.parent / "main"

    with pytest.raises(ValueError, match="unknown ref"):
        land_entry.land_worktree.live_checkout_behind(main, "origin/missing")


@pytest.fixture
def ancestor_race(scratch, monkeypatch):
    origin, _, worktree = scratch
    parent = sha(worktree)
    git(worktree, "push", "-q", "origin", "HEAD:refs/heads/rival")
    git(worktree, "commit", "--allow-empty", "-qm", "final task change")
    advance = worktree.parent / "advance_after_fetch.py"
    advance.write_text(
        "from pathlib import Path\nimport subprocess\n"
        f"marker = Path({str(advance.with_suffix('.ran'))!r})\n"
        "if not marker.exists():\n"
        f"    subprocess.run(['git', '-C', {str(origin)!r}, 'update-ref', 'refs/heads/main', {parent!r}], check=True)\n"
        "    marker.touch()\n", encoding="utf-8")
    monkeypatch.setenv("STALE_BASE", str(advance))
    return origin, worktree, parent


def test_direct_rechecks_when_remote_advances_to_task_parent_after_final_fetch(ancestor_race):
    origin, worktree, parent = ancestor_race
    result = land(worktree, "--direct", "--yes")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "push rejected -- origin/main moved" in result.stdout
    assert sha(origin, "main^") == parent


def test_disabled_scheduler_lands_without_importing_psutil(fallback_checkout, monkeypatch):
    origin, _, worktree = fallback_checkout
    head = sha(worktree)
    (worktree.parent / "psutil.py").write_text("raise ImportError('psutil is unavailable')", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(worktree.parent))

    result = land(worktree, "--direct", "--yes")

    assert result.returncode == 0, result.stdout + result.stderr
    assert sha(origin, "main") == head


def test_pr_runs_checks_only_on_the_parent_validated_head(github_fixture, monkeypatch, capsys):
    origin, worktree, _ = github_fixture
    runner = land_entry.land_worktree
    original_git = runner.git
    def move_after_read(repo, *args):
        result = original_git(repo, *args)
        if args[:3] == ("show", "-s", "--format=%P"):
            git(worktree, "commit", "--allow-empty", "-qm", "unvalidated second commit")
        return result
    monkeypatch.setattr(runner, "git", move_after_read)

    assert land_entry.main(["--yes", "--open-pr"]) == 1
    assert "verified head moved" in capsys.readouterr().err
    assert git(origin, "branch", "--list", "task").stdout == ""


@pytest.fixture
def standalone(github_fixture, monkeypatch):
    origin, worktree, _ = github_fixture
    runner = land_entry.land_worktree
    monkeypatch.setattr(runner, "scheduled_checks", lambda *_: 0)
    return origin, worktree, runner


@pytest.mark.parametrize("flags", [[], ["--direct"]], ids=["pr", "direct"])
def test_standalone_hooks_see_the_verified_branch_and_head(standalone, monkeypatch, flags):
    origin, worktree, runner = standalone
    head = sha(worktree)
    seen = []
    def observe(bt, branch, merged):
        seen.append((git(worktree, "branch", "--show-current").stdout.strip(), sha(worktree), merged))
    monkeypatch.setattr(runner, "after_landing", observe)

    assert land_entry.main(["--yes", *flags]) == 0
    assert seen == [("task", head, sha(origin, "main"))]


@pytest.mark.parametrize("flags", [[], ["--direct"]], ids=["pr", "direct"])
def test_standalone_rechecks_checkout_after_installed_main_refresh(standalone, monkeypatch, flags, capsys):
    origin, worktree, runner = standalone
    refresh = runner.refresh_installed_main
    def refresh_and_switch(root, merged):
        refresh(root, merged)
        git(worktree, "switch", "-qc", "other")
    monkeypatch.setattr(runner, "refresh_installed_main", refresh_and_switch)
    monkeypatch.setattr(runner, "after_landing", lambda *_: pytest.fail("ran after-land on another branch"))

    assert land_entry.main(["--yes", *flags]) == 1
    assert "verified branch or head" in capsys.readouterr().err
    assert sha(worktree.parent / "main") == sha(origin, "main")


def test_direct_retry_refuses_a_concurrent_local_commit(standalone, monkeypatch, capsys):
    origin, worktree, runner = standalone
    git(worktree, "push", "-q", "origin", "HEAD:refs/heads/rival")
    original_raw = runner.git_raw
    def race(repo, *args, **env):
        if args[:1] != ("-c",):
            return original_raw(repo, *args, **env)
        git(origin, "update-ref", "refs/heads/main", "refs/heads/rival")
        git(worktree, "commit", "--allow-empty", "-qm", "concurrent local commit")
        return runner.PUSH_RACE, "simulated loss of the checked-base push"
    monkeypatch.setattr(runner, "git_raw", race)

    assert land_entry.main(["--yes", "--direct"]) == 1
    assert "verified branch or head" in capsys.readouterr().err
    assert sha(origin, "main") == sha(worktree, "HEAD^")


def test_direct_shell_refuses_a_branch_switch_after_its_stale_check(scratch, monkeypatch):
    origin, _, worktree = scratch
    head, base = sha(worktree), sha(origin, "main")
    switch = worktree.parent / "switch.py"
    switch.write_text("import subprocess\nsubprocess.run(['git', 'switch', '-qc', 'other'], check=True)\n",
                      encoding="utf-8")
    monkeypatch.setenv("STALE_BASE", str(switch))

    result = land(worktree, "--direct", "--yes")

    assert result.returncode != 0, result.stdout
    assert "verified branch or head" in result.stdout + result.stderr
    assert (sha(origin, "main"), sha(worktree, "task")) == (base, head)
