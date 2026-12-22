#!/usr/bin/env python3
"""Install Flowstate's linked user configuration from a canonical checkout."""

import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))

from install_entrypoints import git_config, launch_environment
from install_gitignore import apply_template, plan_gitignore
from install_jobs import configured_jobs, sync_jobs
from install_layout import archive, plan_codex, plan_links, plan_profiles, plan_stubs, report_capabilities, select_repo
from install_settings import capture, sync_settings
from install_transaction import Plan, apply, installer_lock, json_bytes, read_file, rollback

JOURNAL = "install-upgrade.json"


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Inspect the install without changing it.")
    mode.add_argument("--capture", action="store_true", help="Capture Claude settings and statusline to the checkout.")
    mode.add_argument("--upgrade-from", type=Path, help="Archive a separate pre-upgrade checkout before installing.")
    mode.add_argument("--rollback", action="store_true", help="Reverse the last upgrade, keeping the personal archive.")
    parser.add_argument("--archive-config", action="append", default=[], metavar="NAME=PATH",
                        help="Include an explicit local config or task XML file in the upgrade archive.")
    parser.add_argument("--user-home", type=Path, help="Use an isolated home and avoid Windows user-registry writes.")
    parser.add_argument("--repo", type=Path, help="Select a canonical checkout outside the usual locations.")
    parser.add_argument("--all-jobs", action="store_true",
                        help="Register every job in scripts/jobs.ps1, personal ones included.")
    parser.add_argument("--gitignore-template", type=Path, metavar="REPO",
                        help="Add Flowstate's templates/gitignore lines to REPO/.gitignore (append-only), then exit.")
    args = parser.parse_args(argv)
    if args.archive_config and args.upgrade_from is None:
        parser.error("--archive-config requires --upgrade-from")
    return args


def windows_profile():
    import ctypes

    CSIDL_PROFILE = 0x0028
    MAX_PATH = 260
    buffer = ctypes.create_unicode_buffer(MAX_PATH)
    status = ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_PROFILE, None, 0, buffer)
    return Path(buffer.value).resolve() if status == 0 else None


def isolate_git(home):
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_CONFIG_COUNT", "XDG_CONFIG_HOME"):
        os.environ.pop(name, None)
    os.environ.update(HOME=str(home), USERPROFILE=str(home), GIT_CONFIG_NOSYSTEM="1")
    configured = os.environ.get("GIT_CONFIG_GLOBAL")
    if not configured or not Path(configured).absolute().is_relative_to(home):
        os.environ["GIT_CONFIG_GLOBAL"] = str(home / ".gitconfig")


def plan_install(plan, home, repo, git_dir, previous, isolated):
    plan_links(plan, home, repo, previous)
    plan_stubs(plan, home, repo, previous)
    sync_settings(plan, repo, home)
    plan_gitignore(plan, home, repo)
    git_config(plan, home, repo, git_dir, isolated)
    launch_environment(plan, home, repo, isolated)
    config = home / ".flowstate/config.json"
    old = read_file(config)
    if old is None:
        build = runpy.run_path(str(ROOT / "shared/skills/flowstate/install.py"))
        defaults = build["build_config"](build["parse"](["--config-only"]))
        plan.file("flowstate", config, json_bytes(defaults))
    else:
        plan.report("flowstate", True, config)
    plan_codex(plan, ROOT, home)
    plan_profiles(plan, ROOT, home, repo)
    core = report_capabilities(ROOT, home, isolated)
    plan.report("lead-core", core.startswith("present "), core)


def verify_strategy(home):
    script = home / ".agents/skills/testing/scripts/policy_check.py"
    result = subprocess.run([sys.executable, "-B", str(script), "--home", str(home)],
                            capture_output=True, text=True, encoding="utf-8")
    print(f"{'OK ' if result.returncode == 0 else 'FIX'} strategy {result.stdout.strip() or result.stderr.strip()}")
    return result.returncode == 0


def report_live_checkout(plan, repo):
    """Fail when the primary checkout lags the local origin/main ref, so landed guards are not live."""
    sys.path.insert(0, str(ROOT / "testsched"))
    from land_worktree import BASE_REF, live_checkout_behind

    try:
        behind = live_checkout_behind(repo, BASE_REF)
    except ValueError as error:
        plan.report("live-checkout", False, str(error))
        print(f"    fix: git -C {repo} fetch origin (needs a git repo with a {BASE_REF} ref)")
        return
    detail = f"{repo} is {behind} commit(s) behind {BASE_REF}" if behind else f"{repo} is level with {BASE_REF}"
    plan.report("live-checkout", not behind, detail)
    if behind:
        print(f"    fix: git -C {repo} merge --ff-only {BASE_REF}")


def run_install(args, home, isolated):
    journal = home / ".flowstate" / JOURNAL
    if args.rollback:
        rollback(journal, home=home, isolated=isolated)
        print("Rolled back installer changes. Personal archive retained.")
        return 0
    all_jobs, preserve_disabled_jobs = (False, ()) if args.capture else configured_jobs(home)
    job_options = dict(all_jobs=args.all_jobs or all_jobs, isolated=isolated,
                       preserve_disabled_jobs=preserve_disabled_jobs)
    previous = args.upgrade_from.absolute() if args.upgrade_from else None
    repo, git_dir = select_repo(home, previous, args.repo)
    plan = Plan()
    recorded = read_file(journal)
    record = json.loads(recorded) if recorded else None
    if record and not record.get("complete"):
        raise ValueError("upgrade interrupted; run --rollback before continuing")
    if args.capture:
        capture(plan, repo, home)
    else:
        plan_install(plan, home, repo, git_dir, previous, isolated)
    if args.check:
        report_live_checkout(plan, repo)
        sync_jobs(plan, ROOT, check=True, **job_options)
        if plan.problems == 0 and not verify_strategy(home):
            plan.problems += 1
        print(f"{plan.problems} problem(s)")
        return int(bool(plan.problems))
    verify = None if args.capture else lambda: verify_strategy(home)
    if previous is not None:
        metadata = dict(home=str(home), isolated=isolated, previous=str(previous), repo=str(repo))
        if record and (any(record.get(key) != value for key, value in metadata.items()) or plan.changes):
            raise ValueError("a different upgrade has already been recorded; run --rollback first")
        print(f"Archived {archive(home, previous, repo, ROOT, args.archive_config)}")
        if not record:
            apply(plan, journal, metadata, verify)
        elif not verify():
            return 1
    else:
        apply(plan, verify=verify)
    if not args.capture and not sync_jobs(plan, ROOT, check=False, **job_options):
        return 1
    return 0


def main(argv=None):
    args = parse(argv)
    home = (args.user_home or Path.home()).resolve()
    isolated = args.user_home is not None or (os.name == "nt" and home != windows_profile())
    if isolated:
        isolate_git(home)
    try:
        if args.gitignore_template:
            apply_template(ROOT, args.gitignore_template.absolute())
            return 0
        if args.check:
            return run_install(args, home, isolated)
        with installer_lock(home / ".flowstate"):
            return run_install(args, home, isolated)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"install: {getattr(error, 'stderr', None) or error}", file=sys.stderr)
        if args.check:
            print("1 problem(s)")
        return 1


if __name__ == "__main__":
    sys.exit(main())
