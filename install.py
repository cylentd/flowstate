#!/usr/bin/env python3
"""Install Flowstate's linked user configuration from a canonical checkout, or take it back out."""

import argparse
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))

from install_entrypoints import git_config, git_config_path, launch_environment, remove_environment, sync_git
from install_extras import (TEXT, agreed, ask_extras, at_terminal, choose, parse_extras, save_choice, show,
                            show_next_steps)
from install_gitignore import apply_template, plan_gitignore
from install_jobs import install_options, remove_jobs, settle_jobs
from install_layout import (SHARED_LINKS, STATE_FOLDERS, WEB_SERVER, already_installed, archive, known_roots,
                            lead_core_status, plan_house_rules, plan_links, plan_profiles, remove_codex, remove_links,
                            remove_stubs, report_windows_guards, select_repo)
from install_settings import capture, remove_settings, sync_settings
from install_transaction import Plan, apply, installer_lock, json_bytes, read_file, rollback
from repo_home import repo_home

JOURNAL = ".flowstate/install-upgrade.json"
CONFIG = ".flowstate/config.json"


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Inspect the install without changing it.")
    mode.add_argument("--capture", action="store_true", help="Capture Claude settings and statusline to the checkout.")
    mode.add_argument("--uninstall", action="store_true",
                      help="Take out what installs added and put back what they replaced.")
    mode.add_argument("--upgrade-from", type=Path, help="Archive a separate pre-upgrade checkout before installing.")
    mode.add_argument("--rollback", action="store_true", help="Reverse the last upgrade, keeping the personal archive.")
    parser.add_argument("--extras", type=parse_extras, metavar="PARTS",
                        help="The optional parts to have: all, none, or any of rules,git-hooks,jobs. "
                             "Later installs keep the choice.")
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
    if args.extras is not None and (args.capture or args.rollback or args.uninstall):
        parser.error("--extras applies to an install or --check")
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


def plan_config(plan, home, extras, save):
    """Create Flowstate's config, or save this machine's choice in it. Otherwise it stays as it is."""
    config = home / CONFIG
    data = read_file(config)
    if data is None:
        build = runpy.run_path(str(ROOT / "shared/skills/flowstate/install.py"))
        data = json_bytes(build["build_config"](build["parse"](["--config-only"])))
    plan.file("flowstate", config, save_choice(data, extras) if save else data)


def plan_install(plan, home, repo, git_dir, previous, isolated, extras):
    rules = "rules" in extras
    plan_links(plan, home, repo, previous, SHARED_LINKS)
    plan_house_rules(plan, ROOT, home, repo, previous, rules)
    sync_settings(plan, repo, home)
    plan_gitignore(plan, home, repo)
    git_config(plan, home, repo, git_dir, isolated, known_roots(home, repo, previous), hooks="git-hooks" in extras)
    launch_environment(plan, home, repo, isolated)
    plan_profiles(plan, ROOT, home, repo)
    if rules:
        report_windows_guards(ROOT, isolated)
    core = lead_core_status(ROOT)
    plan.report("lead-core", core.startswith("present "), core)


def verify_strategy(home, rules):
    script = home / ".agents/skills/testing/scripts/policy_check.py"
    command = [sys.executable, "-B", str(script), "--home", str(home)]
    result = subprocess.run(command if rules else [*command, "--skip-codex"],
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


def upgrade_record(home):
    recorded = read_file(home / JOURNAL)
    record = json.loads(recorded) if recorded else None
    if record and not record.get("complete"):
        raise ValueError("upgrade interrupted; run --rollback before continuing")
    return record


def ask_first(home, repo, previous):
    """Ask for each optional part, unless a folder in use would stop the install anyway."""
    with redirect_stdout(io.StringIO()):
        plan_links(Plan(), home, repo, previous, SHARED_LINKS)
    return ask_extras()


def report_check(plan, repo, verify, jobs):
    report_live_checkout(plan, repo)
    settle_jobs(plan, ROOT, check=True, **jobs)
    if plan.problems == 0 and not verify():
        plan.problems += 1
    print(f"{plan.problems} problem(s)")
    return int(bool(plan.problems))


def apply_upgrade(plan, record, metadata, archive_config, verify):
    """Archive the older checkout, then apply the plan with a record --rollback can reverse. False when it fails."""
    if record and (any(record.get(key) != value for key, value in metadata.items()) or plan.changes):
        raise ValueError("a different upgrade has already been recorded; run --rollback first")
    home, previous, repo = (Path(metadata[key]) for key in ("home", "previous", "repo"))
    print(f"Archived {archive(home, previous, repo, ROOT, archive_config)}")
    if record:
        return verify()
    apply(plan, home / JOURNAL, metadata, verify)
    return True


def run_install(args, home, isolated):
    options = install_options(home)
    previous = args.upgrade_from.absolute() if args.upgrade_from else None
    repo, git_dir = select_repo(home, previous, args.repo)
    record = upgrade_record(home)
    existing = previous is not None or already_installed(home, known_roots(home, repo))
    undecided = not existing or not (home / CONFIG).is_file()  # A deleted config takes the choice with it.
    guided = undecided and not args.check and args.extras is None and at_terminal()
    extras, decided = choose(args.extras, options.get("extras"), existing,
                             (lambda: ask_first(home, repo, previous)) if guided else None, args.all_jobs)
    jobs = dict(wanted="jobs" in extras, decided=decided, isolated=isolated,
                all_jobs=args.all_jobs or options.get("allJobs", False),
                preserve_disabled_jobs=tuple(options.get("preserveDisabledJobs", ())))

    def verify():
        return verify_strategy(home, "rules" in extras)

    plan = Plan()
    plan.report("extras", True, ", ".join(extras) or "none")
    plan_config(plan, home, extras, decided)  # First, so an interrupted install still knows what was left out.
    plan_install(plan, home, repo, git_dir, previous, isolated, extras)
    if args.check:
        return report_check(plan, repo, verify, jobs)
    if guided and not agreed(TEXT["confirm"]):
        show("declined")
        return 1
    metadata = dict(home=str(home), isolated=isolated, previous=str(previous), repo=str(repo))
    if previous is None:
        apply(plan, verify=verify)
    elif not apply_upgrade(plan, record, metadata, args.archive_config, verify):
        return 1
    if not settle_jobs(plan, ROOT, check=False, **jobs):
        return 1
    if not existing:
        show_next_steps(extras)
    return 0


def run_capture(args, home):
    repo, _ = select_repo(home, None, args.repo)
    upgrade_record(home)
    plan = Plan()
    capture(plan, repo, home)
    apply(plan)
    return 0


def plan_uninstall(plan, home, roots, isolated):
    """Settings go first and links last, because a hook whose file is gone blocks every tool call."""
    remove_settings(plan, ROOT, home)
    remove_stubs(plan, home, roots)
    remove_codex(plan, home)
    plan.file("gitignore", home / ".flowstate/gitignore", None)
    sync_git(plan, git_config_path(home, isolated), home, roots, {})
    remove_environment(plan, home, roots, isolated)
    plan.file("upgrade", home / JOURNAL, None)
    remove_links(plan, home, roots)


def show_leftovers(home):
    """Name the folders an uninstall leaves: records, logs and this checkout."""
    show("removed")
    print("\n".join(f"  {path}" for path in (*(home / name for name in STATE_FOLDERS), ROOT) if path.is_dir()))
    if (home / WEB_SERVER).is_dir():
        show("web-server")


def run_uninstall(args, home, isolated):
    upgrade_record(home)
    install_options(home)  # Refuse a config that can't be read before anything is planned.
    plan = Plan()
    plan_uninstall(plan, home, known_roots(home, (args.repo or repo_home(home)).resolve(), ROOT), isolated)
    remove_jobs(plan, ROOT, check=True, isolated=isolated)
    if not plan.problems:
        show("nothing-to-remove")
        return 0
    if (config := read_file(home / CONFIG)) is not None:
        plan.file("flowstate", home / CONFIG, save_choice(config, ()))  # Another install starts without the extras.
    if at_terminal() and not agreed(TEXT["confirm"]):
        show("declined")
        return 1
    apply(plan)
    if not remove_jobs(plan, ROOT, check=False, isolated=isolated):
        return 1
    show_leftovers(home)
    return 0


def run(args, home, isolated):
    if args.rollback:
        rollback(home / JOURNAL, home=home, isolated=isolated)
        print("Rolled back installer changes. Personal archive retained.")
        return 0
    if args.capture:
        return run_capture(args, home)
    return (run_uninstall if args.uninstall else run_install)(args, home, isolated)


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
            return run(args, home, isolated)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"install: {getattr(error, 'stderr', None) or error}", file=sys.stderr)
        if args.check:
            print("1 problem(s)")
        return 1


if __name__ == "__main__":
    sys.exit(main())
