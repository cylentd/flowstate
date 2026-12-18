"""Preflight and monitor an existing landing command; never replace its required checks.

Use from any task worktree, in Projects, Github, or elsewhere:
python bounded_land.py run --repo PATH -- powershell -File scripts/land.ps1 -Yes
The caller must already have permission for the exact command. This tool grants none.
"""
import argparse
import signal
import subprocess
import sys
from pathlib import Path
from time import monotonic as clock

import land_recovery
import land_run
import land_slot
from constants_landing import CANCELLATION_GRACE_SECONDS, CHECKPOINT_SECONDS, INTERRUPTED_EXIT_CODE
from git_metadata_guard import add_builder_attempt, verify_builder_metadata
from process_tree import OwnedProcess, release_tree, spawn_owned, stop_tree


class Checkpoint:
    def __init__(self, *, require_registration=False):
        self.started = clock()
        self.deadline = self.started + CHECKPOINT_SECONDS
        self.state = None
        self.require_registration = require_registration
        self.interrupted = False

    def remaining(self):
        return max(0, self.deadline - clock())

    def report(self, label, command, process):
        elapsed = clock() - self.started
        print(f"landing checkpoint: {elapsed:.0f}s; phase={label}; PID={process.pid}", flush=True)
        print(f"  Required command has not completed: {subprocess.list2cmdline(command)}", flush=True)
        print("  Next: inspect the command output for the blocker; do not start optional cleanup.", flush=True)
        print("  No gate is waived; a running command is not a passing check or a completed land.", flush=True)
        self.deadline = clock() + CHECKPOINT_SECONDS


def git_output(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], text=True, capture_output=True, check=True)
    return result.stdout.strip()


def start_process(command, repo, state=None, require_registration=False):
    if state is not None:
        child = land_run.child_path(state)
        child.unlink(missing_ok=True)
        launcher = Path(__file__).with_name("land_launch.py").resolve()
        # The launcher uses our runtime, while the command still inherits the caller's environment.
        command = [sys.executable, "-E", str(launcher), str(state), *command]
    elif require_registration:
        raise OSError("could not start landing without a recovery journal")
    return spawn_owned(command, cwd=repo)


def stop_process(process):
    stop_tree(process, CANCELLATION_GRACE_SECONDS)


def run_step(label, command, repo, checkpoint):
    print(f"landing phase: {label}: {subprocess.list2cmdline(command)}", flush=True)
    process = start_process(command, repo, checkpoint.state, checkpoint.require_registration)
    completed = False
    try:
        if isinstance(process, OwnedProcess):
            land_recovery.track_child(checkpoint.state, process.pid)
        while True:
            try:
                code = process.wait(timeout=checkpoint.remaining())
                if code == 0:
                    release_tree(process)
                    completed = True
                return code
            except subprocess.TimeoutExpired:
                checkpoint.report(label, command, process)
    except KeyboardInterrupt:
        checkpoint.interrupted = True
        completed = True
        print(f"landing interrupted; stopping owned process tree PID={process.pid}.", flush=True)
        try:
            stop_process(process)
        finally:
            print(f"Landing outcome is unknown (owned PID={process.pid}); verify repository and remote refs before retrying.", flush=True)
        return INTERRUPTED_EXIT_CODE
    finally:
        if not completed:
            stop_tree(process)


def protected_branches(repo, base):
    refs = [git_output(repo, "rev-parse", "--symbolic-full-name", base)]
    refs.append(git_output(repo, "for-each-ref", "--format=%(symref)", "refs/remotes/origin/HEAD"))
    names = {"main", "master"}
    for ref in refs:
        if ref.startswith("refs/heads/"):
            names.add(ref.removeprefix("refs/heads/"))
        elif ref.startswith("refs/remotes/"):
            names.add(ref.removeprefix("refs/remotes/").split("/", 1)[-1])
    return names


def preflight(repo, base, checkpoint):
    branch = git_output(repo, "branch", "--show-current")
    if not branch or branch in {"main", "master"} or branch in protected_branches(repo, base):
        print("landing blocked: use the approved task branch in its own worktree.", flush=True)
        return 1
    if git_output(repo, "status", "--porcelain"):
        print("landing blocked: uncommitted work; finish the scoped changes before landing.", flush=True)
        return 1
    git_output(repo, "rev-parse", "--verify", base)
    print(f"landing scope: {branch}, base={base}; no optional improvements during this run.", flush=True)
    print("Repository checks, approval rules, rebase handling and final review still apply.", flush=True)
    configured = git_output(repo, "ls-tree", "--name-only", base, "--", ".testing.json")
    if not configured:
        print("No base .testing.json: no shared-gate pass claimed; keep the repository landing checks.", flush=True)
        return 0
    gate = Path(__file__).with_name("land_gate.py")
    return run_step("early land gate", [sys.executable, str(gate), "--base", base], repo, checkpoint)


def land(repo, base, command):
    if not command:
        raise ValueError("An explicit repository landing command is required; approval is never inferred.")
    checkpoint = Checkpoint(require_registration=True)
    with land_run.warn_on_error():
        land_recovery.reconcile()
    with land_run.recording(repo, recovery_log=land_run.log_path().resolve()) as state:
        checkpoint.state = state
        outcome = land_run.FAILED
        try:
            result = preflight(repo, base, checkpoint)
            if not result:
                land_run.mark(state, "repository landing")
                with land_slot.holding(repo):
                    result = run_step("repository landing", command, repo, checkpoint)
            if not result:
                outcome = land_run.OK
            elif result == INTERRUPTED_EXIT_CODE or result < 0:
                outcome = land_run.KILLED
            return result
        except KeyboardInterrupt:
            outcome = land_run.KILLED
            print("Landing interrupted; verify repository and remote refs before retrying.", flush=True)
            return INTERRUPTED_EXIT_CODE
        finally:
            land_recovery.finish(state, land_run.KILLED if checkpoint.interrupted else outcome)


def interrupt(signum, frame):
    raise KeyboardInterrupt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["preflight", "run", "reconcile"])
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--base", default="origin/main")
    add_builder_attempt(parser)
    args_list = list(sys.argv[1:] if argv is None else argv)
    separator = args_list.index("--") if "--" in args_list else len(args_list)
    args = parser.parse_args(args_list[:separator])
    command = args_list[separator + 1:]
    try:
        if args.mode == "reconcile":
            if command:
                parser.error("reconcile does not execute a repository landing command")
            land_recovery.reconcile()
            return 0
        print(verify_builder_metadata(args.repo, args.builder_attempt))
        if args.mode == "preflight":
            if command:
                parser.error("preflight does not execute a repository landing command")
            return preflight(args.repo.resolve(), args.base, Checkpoint())
        return land(args.repo.resolve(), args.base, command)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        print(f"landing blocked: {error}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(INTERRUPTED_EXIT_CODE)
