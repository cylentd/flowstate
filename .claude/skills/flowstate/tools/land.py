#!/usr/bin/env python3
"""Land the current branch on the base by fast-forward, only with a current review PASS and QA evidence.

    land.py [--repo PATH] [--base origin/main] [--check "<command>"]... [--dry-run]

Refuses, and changes nothing, when: the fetch fails, the worktree has uncommitted changes, the
branch has nothing to land, the branch is not a fast-forward of the base (rebase first), the
review verdict for the exact diff is missing, failed or stale, the QA record for it is missing,
failed or stale (both via verdict.py), or a --check command fails.
Otherwise it pushes HEAD to the base branch without force, fetches again and confirms the base
now points at HEAD. Exit 0 landed (or would land, with --dry-run), 1 refused, 2 error.
"""
import argparse
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import verdict  # noqa: E402

EXIT_OK, EXIT_REFUSED, EXIT_ERROR = 0, 1, 2


class Refused(Exception):
    pass


def run_git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def git_out(root, *args):
    done = run_git(root, *args)
    if done.returncode:
        raise verdict.VerdictError(f"git {args[0]} failed: {(done.stderr or done.stdout).strip()}")
    return done.stdout.strip()


def split_base(base):
    remote, sep, branch = base.partition("/")
    if not sep or not branch:
        raise verdict.VerdictError(f"--base must be <remote>/<branch>, got '{base}'")
    return remote, branch


def preflight(root, base):
    """Raise Refused unless the branch is clean, ahead of base, and a fast-forward of it."""
    remote, _ = split_base(base)
    git_out(root, "fetch", "--quiet", remote)
    if git_out(root, "status", "--porcelain"):
        raise Refused("the worktree has uncommitted changes; commit or remove them first")
    head, tip = git_out(root, "rev-parse", "HEAD"), git_out(root, "rev-parse", base)
    if head == tip:
        raise Refused(f"nothing to land: HEAD is {base}")
    if run_git(root, "merge-base", "--is-ancestor", base, "HEAD").returncode:
        raise Refused(f"not a fast-forward of {base}; rebase onto {base}, then re-review")
    return head


def run_checks(root, commands):
    for command in commands:
        # A check is a command line from the person landing, like a CI step, so the shell parses it.
        done = subprocess.run(command, shell=True, cwd=root, capture_output=True, text=True)
        if done.returncode:
            tail = (done.stdout + done.stderr).strip().splitlines()[-1:] or [""]
            raise Refused(f"check failed ({done.returncode}): {command}: {tail[0]}")
        print(f"check passed: {command}")


def land(root, base, checks, dry_run):
    head = preflight(root, base)
    for gate in (verdict.check, verdict.qa_check):
        code, lines = gate(root, base)
        if code:
            raise Refused("\n".join(lines))
        print(lines[0])
    run_checks(root, checks)
    remote, branch = split_base(base)
    if dry_run:
        print(f"would land {head[:verdict.SHORT_SHA]} on {base}")
        return
    git_out(root, "push", "--quiet", remote, f"HEAD:refs/heads/{branch}")
    git_out(root, "fetch", "--quiet", remote)
    if git_out(root, "rev-parse", base) != head:
        raise verdict.VerdictError(f"pushed, but {base} does not point at {head}")
    print(f"landed {head[:verdict.SHORT_SHA]} on {base}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=".")
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--check", action="append", default=[], help="a command that must exit 0; repeatable")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        land(args.repo, args.base, args.check, args.dry_run)
    except Refused as exc:
        print(f"land refused: {exc}")
        return EXIT_REFUSED
    except verdict.VerdictError as exc:
        print(f"land: {exc}", file=sys.stderr)
        return EXIT_ERROR
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
