"""Test, check and land the task branch from this worktree."""
import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "testsched"))

import land_github
import land_worktree
from testsched import stack
from testsched.gitproc import using_process_runner

TIMING_SCRIPTS = REPO / "shared/skills/testing/scripts"
TIMER = TIMING_SCRIPTS / "land_run.py"
OFF_VALUES = {"off", "0", "false", "no"}  # The existing LOADGATE fallback spellings.
INTERRUPTED = 130  # magic-ok: conventional shell status for SIGINT.
CI_PYTHON = (3, 13)  # The python-version in .github/workflows/platform.yml. test_land_python.py compares them.
CI_PYTHON_NAME = ".".join(map(str, CI_PYTHON))
CI_LAUNCHERS = ([f"python{CI_PYTHON_NAME}"], ["py", f"-{CI_PYTHON_NAME}"])


def find_ci_python(launchers=CI_LAUNCHERS):
    """Return the path of an installed CI Python that can run the tests, or None."""
    for name, *options in launchers:
        # Windows does not add .exe to a name like python3.13, so start the resolved path.
        path = shutil.which(name)
        if path is None:
            continue
        try:
            probe = subprocess.run([path, *options, "-c", "import pytest, sys, xdist; print(sys.executable)"],
                                   capture_output=True, text=True)
        except OSError:  # Installed but broken. Try the next one.
            continue
        if probe.returncode == 0:
            return probe.stdout.strip()
    return None


def switch_python(argv, version=sys.version_info[:2], find=find_ci_python):
    """Rerun this script under CI's Python when `version` is older. None means carry on in this process."""
    if version >= CI_PYTHON:
        return None
    current = ".".join(map(str, version))
    python = find()
    if python is None:
        print(f"land: Python {CI_PYTHON_NAME} with pytest and pytest-xdist was not found. Continuing on {current}, "
              "where some suites can fail", file=sys.stderr, flush=True)
        return None
    print(f"land: switching from Python {current} to {python}", file=sys.stderr, flush=True)
    command = [python, str(Path(__file__).resolve()), *argv]
    if os.name != "nt":
        os.execv(python, command)
    # Windows has no real exec: the caller would see this process exit while the land still ran.
    process = subprocess.Popen(command)
    while True:
        try:
            return process.wait()
        except KeyboardInterrupt:
            continue  # Ctrl+C reaches the child too. Wait while it records the interrupted land.


def fallback(args, env, stage):
    """Run the full fallback checks in order."""
    if not args.yes:
        print("The fallback requires consent for every diff. Ask Owner, then re-run with --yes (-Yes).",
              file=sys.stderr)
        return 1
    skill = Path(env.get("TESTING_SKILL") or TIMING_SCRIPTS)
    steps = (
        ("testing", "tests", [sys.executable, "-m", "pytest", "testsched/tests", "-q", "-p", "no:cacheprovider"]),
        ("suites", "suites", [sys.executable, "scripts/run_suites.py"]),
        ("land gate", "gate", [sys.executable, str(skill / "land_gate.py"), "--base", "origin/main"]),
    )
    for label, name, command in steps:
        display = subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)
        print(f"{label}\n  {display}", flush=True)
        if args.dry_run:
            continue
        stage(name)
        code = subprocess.run(command, cwd=REPO, env=env).returncode
        if code:
            print(f"{label} failed ({code}) -- nothing landed", file=sys.stderr)
            return code
    return 0


def github_request(*args, cwd):
    result = subprocess.run(["gh", *args], cwd=cwd, env=dict(os.environ, GH_PROMPT_DISABLED="1"),
                            encoding="utf-8", capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"GitHub CLI exited {result.returncode}")
    return json.loads(result.stdout)


def land_source(args, branch, checks, stage):
    if args.direct:
        return land_worktree.direct(REPO, branch, checks, stage)
    name = land_github.repository(REPO)
    api = land_github.api_for(REPO, name, github_request)
    reason = land_github.direct_reason(api)
    if reason:
        if args.prepare_pr or args.open_pr or args.merge_method:
            raise ValueError(f"{reason}. Use the default landing command for the unprotected base")
        print(f"{reason}. Using a verified direct fast-forward", flush=True)
        return land_worktree.direct(REPO, branch, checks, stage,
                                    before_push=lambda: land_github.require_direct_policy(api))
    code, base, head = land_worktree.prepare_pr(REPO, branch, checks, stage, squash_commits=args.prepare_pr)
    if code:
        return code, None
    if args.prepare_pr:
        land_github.require_pr_policy(api)
        land_worktree.require_snapshot(REPO, branch, base, head)
    print(json.dumps({"verified_branch": branch, "base": base, "head": head}), flush=True)
    if args.prepare_pr:
        return 0, None
    stage("pull request")
    code, merged = land_github.land_pr(REPO, branch, base, head, args.merge_method, github_request,
                                      name=name, open_only=args.open_pr)
    return code, land_worktree.LandedSource(branch, head, merged) if merged else None


def verify_host_merge(args, bt, branch):
    land_worktree.require_checkout(REPO, args.expected_branch, args.expected_head)
    tree = land_worktree.git(REPO, "rev-parse", f"{args.expected_head}^{{tree}}")
    oid = args.verify_merge or land_worktree.locate_merge(REPO, args.expected_base, tree)
    merged = land_worktree.verify_remote(REPO, oid, tree, args.expected_base)
    landed = land_worktree.LandedSource(args.expected_branch, args.expected_head, merged)
    land_worktree.complete_landing(bt.repo, bt, branch, landed)


def _resolve_remote_target(args, env):
    remote_tests = getattr(args, "remote_tests", None)
    if remote_tests is None and not env.get("LAND_REMOTE_TESTS", "").strip():
        return None
    import remote_test_offload
    return remote_test_offload.resolve_target(remote_tests, env)


def _run_remote_checks(env, stage, target, *, full):
    import remote_test_offload
    skill = Path(env.get("TESTING_SKILL") or TIMING_SCRIPTS)
    stage("gate")
    gate = [sys.executable, str(skill / "land_gate.py"), "--base", land_worktree.BASE_REF]
    code = subprocess.run(gate, cwd=REPO, env=env).returncode
    if code:
        print(f"land gate failed ({code}) -- nothing landed", file=sys.stderr)
        return code
    stage("remote-tests")
    base_sha = land_worktree.git(REPO, "rev-parse", land_worktree.BASE_REF)
    head_sha = land_worktree.git(REPO, "rev-parse", "HEAD")
    return remote_test_offload.run_remote_suites(REPO, target, base_sha, head_sha, full=full)


def checked_land(args, env, stage):
    branch_name = land_worktree.clean_branch(REPO)
    use_fallback = env.get("LOADGATE", "").strip().lower() in OFF_VALUES
    remote_target = _resolve_remote_target(args, env)
    if use_fallback and not args.yes:
        return fallback(args, env, stage)
    branch = stack.Branch(branch_name, REPO)
    root = Path(land_worktree.git(REPO, "rev-parse", "--path-format=absolute", "--git-common-dir")).parent
    bt = None
    if not use_fallback or args.verify_merge is not None:
        from testsched.batch import Batch
        bt = Batch(root, None, [branch], False, args.yes, None, None, land_worktree.BASE)

    def checks():
        if remote_target is not None:
            if bt is not None:
                land_worktree.configure_checks(bt, branch)
            return _run_remote_checks(env, stage, remote_target, full=use_fallback)
        if use_fallback:
            return fallback(args, env, stage)
        stage("testsched")
        return land_worktree.scheduled_checks(bt, branch)

    if args.dry_run:
        if remote_target is not None:
            if bt is not None:
                land_worktree.configure_checks(bt, branch)
            print(f"remote-tests {remote_target.host} ({remote_target.repo_dir}): land_gate.py (local) + remote suites")
        elif use_fallback and (code := checks()):
            return code
        elif not use_fallback and args.verify_merge is None:
            land_worktree.scheduled_plan(bt, branch)
        print("landing")
        if args.verify_merge is not None:
            print("Would fetch main and verify the merged object")
        else:
            target = ("push directly to main" if args.direct else "check GitHub policy for the landing route")
            print(f"Would verify the worktree and {target}")
        return 0
    if args.verify_merge is not None:
        verify_host_merge(args, bt, branch)
        return 0
    code, landed = land_source(args, branch_name, checks, stage)
    if landed:
        land_worktree.complete_landing(root, bt, branch, landed)
        if landed.direct:
            land_worktree.finish_direct(REPO, landed)
    return code


def run(args, env, stage):
    def with_land_env(command, **kwargs):
        kwargs["env"] = dict(env, **{k: v for k, v in kwargs.get("env", {}).items() if os.environ.get(k) != v})
        return subprocess.run(command, **kwargs)

    with using_process_runner(with_land_env):
        return checked_land(args, env, stage)


def timed(args, env):
    sys.path.insert(0, str(TIMING_SCRIPTS))
    try:
        import land_run
    finally:
        sys.path.pop(0)

    previous = env.pop(land_run.RUN_ENV, None)
    env.pop(land_run.TIMER_ENV, None)
    inherited = Path(previous) if previous else None
    if inherited and (land_run.refusal(inherited, REPO) or not land_run.inherited(inherited)):
        inherited = None
    owned = None if inherited else land_run.begin(REPO, owner=os.getpid())
    path = inherited or owned
    if path:
        env.update({land_run.RUN_ENV: path.as_posix(), land_run.TIMER_ENV: TIMER.as_posix()})
    outcome = land_run.FAILED
    try:
        code = run(args, env, lambda name: land_run.mark(path, name))
        if code == 0:
            outcome = land_run.OK
        return code
    except KeyboardInterrupt:
        outcome = land_run.KILLED
        raise
    finally:
        land_run.finish(owned, outcome)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--dry-run", action="store_true", help="print the plan without changing anything")
    parser.add_argument("--yes", action="store_true", help="confirm landing a diff that requires consent")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--direct", action="store_true", help="rebase, gate and push directly to main")
    mode.add_argument("--prepare-pr", action="store_true", help="verify source for a host-managed GitHub PR")
    mode.add_argument("--open-pr", action="store_true", help="verify and open the PR for host-managed merge")
    mode.add_argument("--verify-merge", metavar="SHA", nargs="?", const="",
                      help="verify the host's merge, using --expected-base when the host omits its SHA")
    parser.add_argument("--expected-head", metavar="SHA", help="the verified PR head for --verify-merge")
    parser.add_argument("--expected-base", metavar="SHA", help="the verified PR base for --verify-merge")
    parser.add_argument("--expected-branch", help="the verified task branch for --verify-merge")
    parser.add_argument("--merge-method", choices=land_github.MERGE_METHODS, help="the repository's GitHub merge method")
    parser.add_argument("--remote-tests", nargs="?", const="auto", default=None, metavar="HOST",
                        help="offload heavy test suites to a remote host (e.g. Mac mini) via SSH")
    args = parser.parse_args(argv)
    if args.verify_merge is not None and not all((args.expected_head, args.expected_base, args.expected_branch,
                                                  args.yes)):
        parser.error("--verify-merge requires --expected-branch, --expected-base, --expected-head and --yes")
    env = dict(os.environ, LAND_VIA="land.py", LAND_PYTHON=Path(sys.executable).as_posix())
    try:
        if args.dry_run:
            return run(args, env, lambda name: None)
        return timed(args, env)
    except (ImportError, OSError, RuntimeError, ValueError, KeyError) as error:
        print(f"land: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("land: interrupted", file=sys.stderr)
        return INTERRUPTED


if __name__ == "__main__":
    switched = switch_python(sys.argv[1:])
    sys.exit(main() if switched is None else switched)
