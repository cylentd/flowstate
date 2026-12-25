"""Landing entry-point tests. All Git and timing state is confined to each test's temp tree."""
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import land as land_entry

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared/skills/testing/scripts"))
import verdict  # noqa: E402
POWERSHELL = shutil.which("powershell") or shutil.which("pwsh")
RUNNERS = ["python", "powershell"] if POWERSHELL else ["python"]
CONFIG = {
    "test": ["python", "check.py"], "test_full": ["python", "check.py"],
    "branch_checks": [["python", "check.py"]], "quiet": ["docs/*"], "dirty_ok": [],
    "pre_build": None, "build": None, "after_land": None, "record": None,
    "env": [], "never_cache": [], "declared": {},
}
BRANCH_CHECK = """\
import os, sys
from pathlib import Path
assert os.environ["LAND_VIA"] == "land.py"
assert Path(os.environ["LAND_PYTHON"]).samefile(sys.executable)
assert Path(os.environ["AGENT_LAND_RUN"]).is_file()
assert Path(os.environ["AGENT_LAND_TIMER"]).name == "land_run.py"
sys.exit(7 if Path("reject.txt").exists() else 0)
"""
FALLBACK_GATE = """\
import sys
from pathlib import Path
assert sys.argv[1:] == ["--base", "origin/main"]
sys.exit(7 if Path("reject.txt").exists() else 0)
"""
STRICT_PROTECTION = {"required_status_checks": {"strict": True, "contexts": ["build"]},
                     "enforce_admins": {"enabled": True}}
# Windows subprocess overhead under run_suites.py contention reaches ~46-66s, exceeding 60s.
LAND_TIMEOUT_S = 180


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    for key in ("HOME", "USERPROFILE", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(key, str(tmp_path / key))
    for key in ("AGENT_LAND_RUN", "AGENT_LAND_TIMER", "AGENT_LAND_LANE", "LAND_VIA", "TESTING_SKILL",
                "LOADGATE", "TESTSCHED", "TW_SLOTS", "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS"):
        monkeypatch.delenv(key, raising=False)
    for key, path in {"GIT_CONFIG_GLOBAL": "gitconfig", "LOADGATE_HOME": "loadgate",
                      "AGENT_LAND_HOME": "land home", "AGENT_TIMELOG": "timing/lands.jsonl"}.items():
        monkeypatch.setenv(key, str(tmp_path / path))
    for key in ("GIT_CONFIG_NOSYSTEM", "PYTHONDONTWRITEBYTECODE"):
        monkeypatch.setenv(key, "1")
    return tmp_path


REPO_LOCATION_VARS = {"GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                      "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX"}


def git(cwd, *args, check=True):
    env = {k: v for k, v in os.environ.items() if k not in REPO_LOCATION_VARS}
    result = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, encoding="utf-8", timeout=30)
    if check and result.returncode:
        raise RuntimeError(result.stderr)
    return result


def test_git_helper_ignores_inherited_repo_location_variables(isolated, monkeypatch):
    repo = isolated / "own"
    git(isolated, "init", "-q", str(repo))
    monkeypatch.setenv("GIT_DIR", str(isolated / "decoy"))
    assert Path(git(repo, "rev-parse", "--absolute-git-dir").stdout.strip()) == repo / ".git"


@pytest.fixture
def pre_push_hooks(isolated):
    hooks = isolated / "hooks"
    hooks.mkdir()
    hook = Path(shutil.copy2(ROOT / "git-hooks/pre-push", hooks / "pre-push"))
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR)
    return hooks


def test_git_can_execute_the_copied_pre_push_hook(isolated, pre_push_hooks):
    git(isolated, "init", "-q")
    git(isolated, "config", "core.hooksPath", pre_push_hooks.as_posix())

    result = git(isolated, "hook", "run", "pre-push", check=False)

    assert result.returncode == 0, result.stderr


@pytest.fixture
def checkout(isolated, pre_push_hooks, request):
    origin, main = (isolated / name for name in ("github.com-origin.git", "main"))
    git(isolated, "init", "-q", "--bare", "-b", "main", str(origin))
    git(isolated, "clone", "-q", str(origin), str(main))
    git(main, "config", "user.name", "Land Test")
    git(main, "config", "user.email", "land@example.test")
    git(main, "config", "alias.land", f"!bash '{(ROOT / 'scripts/git-land.sh').as_posix()}'")
    git(main, "config", "core.hooksPath", pre_push_hooks.as_posix())
    config = getattr(request, "param", CONFIG)
    (main / ".testsched.json").write_text(json.dumps(config), encoding="utf-8")
    (main / "check.py").write_text(BRANCH_CHECK, encoding="utf-8")
    git(main, "add", ".")
    git(main, "commit", "-qm", "base")
    git(main, "push", "-q", "origin", "HEAD:main")
    git(main, "fetch", "-q", "origin", "main")
    return origin, main


@pytest.fixture
def scratch(checkout):
    origin, main = checkout
    worktree = main.parent / "task worktree"
    git(main, "worktree", "add", "-qb", "task", str(worktree), "origin/main")
    (worktree / "scripts").mkdir()
    for path in ("scripts/land.py", "scripts/land.ps1", "scripts/land_worktree.py", "scripts/land_github.py",
                 "scripts/git-land.sh", "scripts/stale_base.py"):
        shutil.copy2(ROOT / path, worktree / path)
    shutil.copytree(ROOT / "testsched", worktree / "testsched",
                    ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "tests"))
    shutil.copytree(ROOT / "shared/skills/testing/scripts", worktree / "shared/skills/testing/scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    git(worktree, "add", ".")
    git(worktree, "commit", "-qm", "task")
    return origin, main, worktree


def land(worktree, *args, ps=False, env=None):
    if ps:
        command = [POWERSHELL, "-NoProfile", "-File", str(worktree / "scripts/land.ps1")]
    else:
        command = [sys.executable, str(worktree / "scripts/land.py")]
    return subprocess.run([*command, *args], cwd=worktree.parent, env=env, capture_output=True,
                          encoding="utf-8", errors="replace", timeout=LAND_TIMEOUT_S)


def sha(repo, ref="HEAD"):
    return git(repo, "rev-parse", ref).stdout.strip()


def timing():
    return [json.loads(line) for line in Path(os.environ["AGENT_TIMELOG"]).read_text().splitlines()]


def test_queued_land_runs_the_gate_and_lands_exact_sha(scratch):
    origin, main, worktree = scratch
    expected = sha(worktree)

    result = land(worktree, "--direct", "--yes")

    assert result.returncode == 0, result.stdout + result.stderr
    assert (sha(origin, "main"), sha(main), sha(worktree)) == (expected, expected, expected), result.stdout
    assert git(worktree, "symbolic-ref", "-q", "HEAD", check=False).returncode == 1
    assert git(main, "branch", "--list", "task").stdout == ""
    row, = timing()
    assert (row["result"], set(row["stages"])) == (
        "landed", {"preflight", "fetch", "testsched", "stale base", "landing", "push"}
    )


@pytest.mark.parametrize(("filename", "args", "message"), [
    ("reject.txt", ("--yes",), "exit code 7"),
    ("source.txt", (), "needs --yes"),
])
def test_queued_refusal_keeps_remote_and_records_failure(scratch, filename, args, message):
    origin, _, worktree = scratch
    before = sha(origin, "main")
    (worktree / filename).touch()
    git(worktree, "add", filename)
    git(worktree, "commit", "--amend", "--no-edit", "-q")

    result = land(worktree, "--direct", *args)

    assert (result.returncode, sha(origin, "main")) == (1, before)
    assert message in result.stdout + result.stderr
    row, = timing()
    assert row["result"] == "failed"
    assert row["stage"] in {"fetch", "testsched"}


def test_scheduled_branch_check_failure_records_suite_in_owned_run(scratch):
    _, _, worktree = scratch
    (worktree / "reject.txt").touch()
    git(worktree, "add", "reject.txt")
    git(worktree, "commit", "--amend", "--no-edit", "-q")

    result = land(worktree, "--direct", "--yes")

    assert result.returncode == 1
    row, = timing()
    assert row["failure"] == {"suite": "check.py", "lines": ["Command failed"]}


@pytest.mark.parametrize("checkout", [{**CONFIG, "test": ["python", "suite.py"]}], indirect=True)
def test_scheduled_suite_failure_records_labels_in_owned_run(scratch):
    _, _, worktree = scratch
    (worktree / "suite.py").write_text('raise AssertionError("synthetic-value")\n', encoding="utf-8")
    git(worktree, "add", "suite.py")
    git(worktree, "commit", "--amend", "--no-edit", "-q")

    result = land(worktree, "--direct", "--yes")

    assert result.returncode == 1, result.stdout + result.stderr
    row, = timing()
    assert row.get("failure") == {"suite": "suite.py", "lines": ["AssertionError"]}, result.stdout + result.stderr


@pytest.mark.parametrize("runner", RUNNERS)
def test_fallback_dry_run_prints_steps_without_writing(scratch, monkeypatch, runner):
    origin, _, worktree = scratch
    before = sha(origin, "main")
    monkeypatch.setenv("LOADGATE", " FaLsE ")
    ps = runner == "powershell"
    args = ("-DryRun", "-Yes", "-Direct") if ps else ("--dry-run", "--yes", "--direct")

    result = land(worktree, *args, ps=ps)

    assert result.returncode == 0, result.stdout + result.stderr
    assert all(label in result.stdout.splitlines() for label in ("testing", "suites", "land gate", "landing"))
    assert sha(origin, "main") == before
    assert not Path(os.environ["AGENT_TIMELOG"]).parent.exists()


def test_fallback_requires_explicit_consent_even_for_dry_run(scratch, monkeypatch):
    monkeypatch.setenv("LOADGATE", "off")

    result = land(scratch[2], "--dry-run", "--y")

    assert result.returncode == 2
    assert "unrecognized arguments: --y" in result.stderr


def test_fallback_without_yes_stops_before_tests(scratch, monkeypatch):
    origin, main, worktree = scratch
    head, tracked_base = sha(worktree), sha(worktree, "origin/main")
    git(main, "commit", "--allow-empty", "-qm", "new remote base")
    git(main, "push", "-q", "origin", "HEAD:main")
    git(main, "update-ref", "refs/remotes/origin/main", tracked_base)
    monkeypatch.setenv("LOADGATE", "off")

    result = land(worktree, "--direct")

    assert result.returncode == 1
    assert "re-run with --yes" in result.stderr
    assert (sha(worktree), sha(worktree, "origin/main")) == (head, tracked_base)
    assert sha(origin, "main") == sha(main)
    row, = timing()
    assert (row["result"], row["stage"]) == ("failed", "preflight")


def test_queued_dry_run_keeps_a_fresh_loadgate_home_absent(scratch):
    origin, main, worktree = scratch
    before = (sha(origin, "main"), (main / ".git" / "FETCH_HEAD").stat().st_mtime_ns)

    result = land(worktree, "--direct", "--dry-run", "--yes")

    assert result.returncode == 0, result.stdout + result.stderr
    assert (sha(origin, "main"), (main / ".git" / "FETCH_HEAD").stat().st_mtime_ns) == before
    assert not Path(os.environ["LOADGATE_HOME"]).exists()
    assert not Path(os.environ["AGENT_TIMELOG"]).parent.exists()


@pytest.fixture
def fallback_checkout(scratch, monkeypatch):
    _, _, worktree = scratch
    test = worktree / "testsched/tests/test_sample.py"
    test.parent.mkdir()
    test.write_text("import os\ndef test_timing():\n    assert os.path.isfile(os.environ['AGENT_LAND_RUN'])\n",
                    encoding="utf-8")
    (worktree / "scripts/run_suites.py").write_text(
        "import os\nassert os.environ['LAND_VIA'] == 'land.py'\n", encoding="utf-8")
    skill = worktree.parent / "gate override"
    skill.mkdir()
    (skill / "land_gate.py").write_text(FALLBACK_GATE, encoding="utf-8")
    monkeypatch.setenv("LOADGATE", "off")
    monkeypatch.setenv("TESTING_SKILL", str(skill))
    git(worktree, "add", ".")
    git(worktree, "commit", "--amend", "--no-edit", "-q")
    return scratch


def test_fallback_uses_gate_override_and_lands(fallback_checkout):
    origin, main, worktree = fallback_checkout
    expected = sha(worktree)

    result = land(worktree, "--direct", "--yes")

    assert result.returncode == 0, result.stdout + result.stderr
    assert (sha(origin, "main"), sha(main), sha(worktree)) == (expected, expected, expected)
    row, = timing()
    assert row["result"] == "landed"
    assert set(row["stages"]) == {"preflight", "fetch", "tests", "suites", "gate", "stale base", "landing", "push"}


def test_fallback_preserves_the_gate_exit_and_never_attempts_git(fallback_checkout):
    origin, _, worktree = fallback_checkout
    before = sha(origin, "main")
    (worktree / "reject.txt").touch()
    git(worktree, "add", "reject.txt")
    git(worktree, "commit", "--amend", "--no-edit", "-q")

    result = land(worktree, "--direct", "--yes")

    assert result.returncode == 7, result.stdout + result.stderr
    assert sha(origin, "main") == before
    row, = timing()
    assert (row["result"], row["stage"]) == ("failed", "gate")
    assert "landing" not in result.stdout.splitlines()


@pytest.fixture(params=["empty", "reject", "conflict"])
def racing_origin(scratch, request):  # shape: allow one disposable remote and its push-time rival hook
    origin, main, worktree = scratch
    rival = main.parent / "rival"
    git(main, "clone", "-q", str(origin), str(rival))
    if request.param == "reject":
        (rival / "check.py").write_text("raise SystemExit(9)\n", encoding="utf-8")
    if request.param == "conflict":
        (rival / "scripts").mkdir()
        (rival / "scripts/land.ps1").write_text("Rival edit\n", encoding="utf-8")
    git(rival, "add", ".")
    git(rival, "-c", "user.name=Rival", "-c", "user.email=rival@example.test",
        "commit", "-qm", "Racing change", "--allow-empty")
    script = (
        "#!/usr/bin/env bash\n"
        f'if [ ! -e "{(main.parent / "raced").as_posix()}" ]; then\n'
        f'    touch "{(main.parent / "raced").as_posix()}"\n'
        "    env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_INDEX_FILE -u GIT_PREFIX "
        f'git -C \'{rival.as_posix()}\' push -q origin HEAD:main || exit 1\n'
        "fi\n"
    )
    hook = main.parent / "hooks" / "pre-push"
    hook.write_text(script + hook.read_text(encoding="utf-8").split("\n", 1)[1], encoding="utf-8")
    return origin, worktree, sha(rival), request.param


def test_AC_1329_2_direct_rebases_after_real_push_race(racing_origin):
    origin, worktree, rival, change = racing_origin
    initial = sha(worktree)

    result = land(worktree, "--direct", "--yes")

    rebased = change == "empty"
    output = result.stdout + result.stderr
    assert result.returncode == (0 if rebased else 1), output
    assert sha(origin, "main^" if rebased else "main") == rival
    assert sha(origin, "main") != initial
    assert {"empty": "Verified on origin/main", "reject": "exit code 9", "conflict": "CONFLICT"}[change] in output
    assert "push rejected -- origin/main moved" in output
    assert git(worktree, "diff", "--name-only", "--diff-filter=U").stdout.strip() == (
        "scripts/land.ps1" if change == "conflict" else "")


@pytest.fixture
def github_fixture(scratch, monkeypatch):  # shape: allow fixture transport routing beside its disposable remote
    origin, _, worktree = scratch
    monkeypatch.setattr(land_entry, "REPO", worktree)
    def invoke(*argv, cwd):
        calls.append(argv)
        number = 17
        name = "refs/heads/task"
        head = sha(origin, name) if git(origin, "rev-parse", "--verify", name, check=False).returncode == 0 else None
        pr = dict(number=number, html_url="https://example.test/fixture/pull/17", state="open",
                  draft=False, head={"ref": "task", "sha": head, "repo": {"full_name": "fixture/flowstate"}},
                  base={"ref": "main", "sha": sha(origin, "main")})
        if argv[:2] == ("api", "repos/fixture/flowstate"):
            return dict(allow_merge_commit=False, allow_squash_merge=True, allow_rebase_merge=False)
        if argv[:2] == ("api", "repos/fixture/flowstate/actions/permissions"):
            if calls.actions is None:
                raise ValueError("403 cannot read Actions permissions")
            return {"enabled": calls.actions}
        if argv[:2] == ("api", "repos/fixture/flowstate/branches/main"):
            return {"protected": calls.protection is not None}
        if argv[:2] == ("api", "repos/fixture/flowstate/branches/main/protection"):
            return calls.protection
        if argv[:2] == ("api", "repos/fixture/flowstate/rules/branches/main"):
            if isinstance(calls.rules, str):
                raise ValueError(calls.rules)
            return [calls.rules]
        if argv[:2] == ("api", "repos/fixture/flowstate/rulesets/7"):
            return {"enforcement": "active", **calls.ruleset}
        if argv[:2] == ("api", "repos/fixture/flowstate/pulls"):
            if "POST" in argv:
                return pr
            return [pr] if calls.reuse else []
        if argv[:2] == ("pr", "view"):
            return {"headRefOid": head, "mergeStateStatus": calls.state}
        if argv[:2] == ("api", f"repos/fixture/flowstate/pulls/{number}"):
            return pr
        if argv[:2] == ("api", f"repos/fixture/flowstate/pulls/{number}/merge"):
            if f"sha={head}" not in argv or "merge_method=squash" not in argv:
                raise AssertionError(argv)
            tree = sha(origin, f"{head}^{{tree}}" if not calls.wrong_tree else "main^{tree}")
            merged = git(origin, "-c", "user.name=GitHub", "-c", "user.email=host@example.test",
                         "commit-tree", tree, "-p", calls.merge_parent, "-m", "Squash task").stdout.strip()
            git(origin, "update-ref", "refs/heads/main", merged)
            return {"merged": True, "sha": merged}
        raise AssertionError(argv)

    class Calls(list):
        reuse = False
        state = "CLEAN"
        wrong_tree = False
        actions = True
        protection = STRICT_PROTECTION
        rules = []
        ruleset = {}
        merge_parent = "main"

    calls = Calls()
    monkeypatch.setattr(land_entry, "github_request", invoke, raising=False)
    git(worktree, "remote", "set-url", "origin", "https://github.com/fixture/flowstate.git")
    git(worktree, "config", "url." + origin.as_posix() + ".insteadOf",
        "https://github.com/fixture/flowstate.git")
    return origin, worktree, calls


@pytest.mark.parametrize(("host_state", "expected_code", "merged"), [
    ("CLEAN", 0, True), ("BLOCKED", 2, False), ("UNSTABLE", 2, False),
])
def test_AC_1329_1_pr_uses_required_host_state(github_fixture, host_state, expected_code, merged):
    origin, worktree, calls = github_fixture
    calls.state = host_state
    base, tree = sha(origin, "main"), sha(worktree, "HEAD^{tree}")

    result = land_entry.main(["--yes"])

    assert result == expected_code
    assert sha(origin, "main^" if merged else "main") == base
    assert (sha(origin, "main^{tree}") == tree) is merged
    assert any("POST" in call for call in calls)


def test_AC_1329_1_required_checks_can_pass_on_the_same_pr(github_fixture):
    origin, worktree, calls = github_fixture
    calls.state = "BLOCKED"
    assert land_entry.main(["--yes"]) == 2
    calls.reuse, calls.state = True, "CLEAN"

    assert land_entry.main(["--yes"]) == 0
    assert sha(origin, "main^{tree}") == sha(worktree, "HEAD^{tree}")
    assert sum("POST" in call for call in calls) == 1


def test_AC_1329_1_mismatched_merge_tree_is_refused(github_fixture, capsys):
    _, _, calls = github_fixture
    calls.wrong_tree = True

    assert land_entry.main(["--yes"]) == 1
    assert "differs from the verified source tree" in capsys.readouterr().err


def test_AC_1329_1_host_merge_is_verified_when_host_omits_sha(github_fixture, capsys):
    origin, worktree, _ = github_fixture
    base, head = sha(origin, "main"), sha(worktree)
    assert land_entry.main(["--open-pr", "--yes"]) == 0
    git(origin, "update-ref", "refs/heads/main", head, base)
    capsys.readouterr()

    assert land_entry.main(["--verify-merge", "--expected-base", base, "--expected-head", head,
                            "--expected-branch", "task", "--yes"]) == 0
    assert f"Verified on origin/main: {head}" in capsys.readouterr().out
    assert sha(worktree.parent / "main") == head


FIRST_TRAILERS = ["Test-Exempt: docs only", "Assertion-Removed: the case moved",
                  "Co-Authored-By: One <one@example.test>"]
SECOND_TRAILERS = ["Test-Tightened: scripts/test_x.py exact value", "Test-Reapproved: scripts/test_y.py renamed",
                   "Co-Authored-By: Two <two@example.test>"]


def commit_file(worktree, name, message):
    (worktree / name).write_text(name, encoding="utf-8")
    git(worktree, "add", name)
    git(worktree, "commit", "-qm", message)
    return sha(worktree)


def two_more_commits(worktree):
    commit_file(worktree, "one.txt", "one\n\nWhy one.\n\n" + "\n".join(FIRST_TRAILERS))
    return commit_file(worktree, "two.txt", "two\n\nWhy two.\n\n" + "\n".join(SECOND_TRAILERS))


def test_prepare_pr_squashes_to_one_commit_with_the_same_tree(github_fixture, capsys):
    origin, worktree, _ = github_fixture
    old, base = two_more_commits(worktree), sha(origin, "main")
    tree = sha(worktree, "HEAD^{tree}")

    assert land_entry.main(["--prepare-pr", "--yes"]) == 0

    assert (sha(worktree, "HEAD^"), sha(worktree, "HEAD^{tree}")) == (base, tree)
    assert git(worktree, "for-each-ref", "--contains", old, "refs/flowstate/pre-squash").stdout
    assert old in capsys.readouterr().out


def test_prepare_pr_squash_keeps_messages_and_trailers(github_fixture):
    _, worktree, _ = github_fixture
    two_more_commits(worktree)

    assert land_entry.main(["--prepare-pr", "--yes"]) == 0

    message = git(worktree, "log", "-1", "--format=%B").stdout
    trailers = git(worktree, "log", "-1", "--format=%(trailers:only)").stdout.strip().split("\n")
    assert trailers == FIRST_TRAILERS + SECOND_TRAILERS
    assert message.startswith("task\n") and "Why one." in message and "Why two." in message


SHARED_REASON = "\n  same reason for both"


def test_prepare_pr_squash_keeps_repeated_continuation_lines(github_fixture):
    _, worktree, _ = github_fixture
    first, second = (f"Test-Tightened: scripts/test_{name}.py{SHARED_REASON}" for name in "xy")
    commit_file(worktree, "one.txt", f"one\n\n{first}")
    commit_file(worktree, "two.txt", f"two\n\n{second}\n{first}")

    assert land_entry.main(["--prepare-pr", "--yes"]) == 0

    trailers = git(worktree, "log", "-1", "--format=%(trailers:only)").stdout.strip()
    assert trailers == f"{first}\n{second}"


def test_prepare_pr_squash_keeps_the_review_verdict_key(github_fixture):
    _, worktree, _ = github_fixture
    two_more_commits(worktree)
    reviewed = verdict.diff_key(worktree, "origin/main")

    assert land_entry.main(["--prepare-pr", "--yes"]) == 0

    assert verdict.diff_key(worktree, "origin/main") == reviewed


def test_prepare_pr_refuses_to_squash_a_pushed_branch(github_fixture, capsys):
    origin, worktree, _ = github_fixture
    old = two_more_commits(worktree)
    git(worktree, "push", "-q", "origin", "HEAD:refs/heads/task")

    assert land_entry.main(["--prepare-pr", "--yes"]) == 1

    assert (sha(worktree), sha(origin, "task")) == (old, old)
    assert "git switch -c task-squashed" in capsys.readouterr().err


def test_prepare_pr_squashes_on_a_new_branch_cut_from_a_pushed_one(github_fixture):
    origin, worktree, _ = github_fixture
    old = two_more_commits(worktree)
    git(worktree, "push", "-q", "origin", "HEAD:refs/heads/task")
    git(worktree, "switch", "-qc", "task-squashed")

    assert land_entry.main(["--prepare-pr", "--yes"]) == 0

    assert (sha(worktree, "HEAD^"), sha(origin, "task")) == (sha(origin, "main"), old)


def test_prepare_pr_checks_for_a_stale_squash_before_squashing(github_fixture):
    _, worktree, _ = github_fixture
    main = worktree.parent / "main"
    commit_file(main, "main-added.txt", "main moves")
    git(main, "push", "-q", "origin", "HEAD:main")
    git(worktree, "fetch", "-q", "origin", "main")
    git(worktree, "reset", "-q", "--soft", "origin/main")
    git(worktree, "commit", "-qm", "stale squash")
    old = commit_file(worktree, "later.txt", "later work")

    assert land_entry.main(["--prepare-pr", "--yes"]) == 5

    assert sha(worktree) == old
