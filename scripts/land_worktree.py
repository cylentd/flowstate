"""Verify a single Flowstate task worktree and land its pinned revision."""
from dataclasses import dataclass
from pathlib import Path
import re

from testsched import postland_state, stack
from testsched.gitproc import git_raw, run

BASE = "main"
BASE_REF = f"origin/{BASE}"
MAX_ATTEMPTS = 2  # Initial direct push and one reconciliation, as in the existing runner.
PUSH_RACE = 2  # git-land.sh's non-fast-forward exit.
STALE_BASE = 3  # git-land.sh fetched a base the checked head does not contain.


@dataclass(frozen=True)
class LandedSource:
    branch: str
    head: str
    merged: str
    direct: bool = False


def git(repo, *args, **env):
    code, output = git_raw(repo, *args, **env)
    if code:
        raise ValueError(f"git {' '.join(args)} failed: {output.strip()}")
    return output.strip()


def clean_branch(repo):
    branch = git(repo, "branch", "--show-current")
    git_dir = git(repo, "rev-parse", "--path-format=absolute", "--git-dir")
    common_dir = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not branch or branch in {BASE, "master"} or Path(git_dir) == Path(common_dir):
        raise ValueError("use a task branch in a linked worktree")
    if has_local_changes(repo):
        raise ValueError("finish or abort the in-progress Git operation and commit any changes")
    return branch


def in_progress_operation(repo):
    return any(
        Path(git(repo, "rev-parse", "--path-format=absolute", "--git-path", marker)).exists()
        for marker in ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "sequencer")
    )


def has_local_changes(repo):
    return bool(git(repo, "status", "--porcelain", "--untracked-files=all")) or in_progress_operation(repo)


def has_tracked_changes(repo):
    """Dirtiness that blocks a fast-forward. Untracked files never do; git itself refuses an overwrite."""
    return bool(git(repo, "status", "--porcelain", "--untracked-files=no")) or in_progress_operation(repo)


def require_checkout(repo, branch, head):
    if clean_branch(repo) != branch or stack.rev(repo, "HEAD") != head:
        raise ValueError("the checkout no longer matches the verified branch or head")


def ancestor(repo, older, newer):
    code, output = git_raw(repo, "merge-base", "--is-ancestor", older, newer)
    if code not in (0, 1):
        raise ValueError(output.strip())
    return code == 0


def snapshot(repo, branch, base):
    if clean_branch(repo) != branch or stack.rev(repo, BASE_REF) != base:
        raise ValueError("the verified branch or base moved. Reverify before landing")
    return stack.rev(repo, "HEAD")


def require_snapshot(repo, branch, base, head):
    if snapshot(repo, branch, base) != head:
        raise ValueError("the verified head moved during checks. Reverify before landing")


def stale_base_status(repo):
    code, output = run(["python", "scripts/stale_base.py", "--base", BASE], repo)
    if output:
        print(output.strip(), flush=True)
    return code


def check_worktree(repo, checks, stage, branch, base, head):
    require_snapshot(repo, branch, base, head)
    status = checks()
    if status:
        return status
    stage("stale base")
    require_snapshot(repo, branch, base, head)
    code = stale_base_status(repo)
    if code:
        return code
    require_snapshot(repo, branch, base, head)
    return 0


def configure_checks(bt, branch):
    conf = bt.conf_of(branch.worktree)
    if conf.pre_build or conf.build:
        raise ValueError("this landing configuration requires a build and fold before verification")
    names = git(branch.worktree, "diff", "--name-only", "--no-renames", f"{BASE_REF}...HEAD").splitlines()
    bt.docs_only.clear()
    if not bt.yes and not conf.all_quiet(names):
        raise ValueError("the diff needs --yes")
    if conf.is_docs_only(names):
        bt.docs_only.add(branch.name)
    return conf


def scheduled_plan(bt, branch):
    from testsched import batch

    conf = configure_checks(bt, branch)
    for command in conf.docs_checks if bt.docs_only else conf.branch_checks:
        print("check", *command.render(**bt.values(branch.worktree)))
    if not bt.docs_only:
        print("test", *batch.test_argv(bt, branch.worktree))


def scheduled_checks(bt, branch):
    from testsched import batch

    configure_checks(bt, branch)
    if not batch.branch_check(bt, branch, BASE_REF, scheduled=True):
        ejected = bt.ejected[-1]
        log = Path(ejected["log"]).read_text(encoding="utf-8", errors="replace") if ejected.get("log") else ""
        if "check" in ejected:
            print(f"branch check {ejected['check']}: exit code {ejected['exit']}\n{log}", flush=True)
        else:
            print(f"branch check failed: {ejected.get('reason', 'unknown')}\n{log}", flush=True)
        return 1
    if not bt.docs_only and not batch.diff_skips_tests(bt, branch.worktree):
        passed, failing, output = batch.test_tree(bt, branch.worktree)
        if not passed:
            batch.record_test_failure(bt, branch.worktree, failing, output)
            print(output, flush=True)
            return 1
    return 0


def rebase_branch(repo, branch, base, head):
    reviewed = None
    if git(repo, "rev-list", "--count", f"{base}..{head}") == "1":
        reviewed = stack.review_transition(stack.Branch(branch, repo), base, base)
    if reviewed is None:
        git(repo, "rebase", "--no-update-refs", base)
        return
    code, output = reviewed
    if code:
        raise ValueError(output.strip() or f"rebase onto {base} failed")
    if output.strip():
        print(output.strip(), flush=True)


def direct(repo, branch, checks, stage, before_push=None):
    head = stack.rev(repo, "HEAD")
    stage("fetch")
    base = stack.fetch(repo, branch=BASE)
    for _ in range(MAX_ATTEMPTS):
        require_snapshot(repo, branch, base, head)
        if not ancestor(repo, base, head):
            stage("rebase")
            require_snapshot(repo, branch, base, head)
            rebase_branch(repo, branch, base, head)
            head = snapshot(repo, branch, base)
        if head == base:
            raise ValueError("the task has no commit above the remote base")
        status = check_worktree(repo, checks, stage, branch, base, head)
        if status:
            return status, None
        if before_push:
            before_push()
        stage("landing")
        require_checkout(repo, branch, head)
        # Run the verified variant from this checkout even before its alias is installed.
        alias = "alias.land-verified=!env -u GIT_DIR -u GIT_WORK_TREE -u GIT_PREFIX bash scripts/git-land.sh"
        code, output = git_raw(repo, "-c", alias,
                               "land-verified", "--checked-head", head,
                               "--checked-base", base, "--verified-branch", branch, BASE)
        print(output.strip(), flush=True)
        if code == 0:
            break
        if code not in (PUSH_RACE, STALE_BASE):
            return code, None
        stage("fetch")
        observed = stack.fetch(repo, branch=BASE)
        require_checkout(repo, branch, head)
        if observed == base:
            return code, None
        if ancestor(repo, head, observed):
            break
        base = observed
    else:
        raise ValueError("remote main kept moving. The verified task branch remains available")
    return 0, LandedSource(branch, head, verify_remote(repo, head), direct=True)


def needs_squash(repo, base, head):
    return git(repo, "show", "-s", "--format=%P", head) != base and ancestor(repo, base, head)


def require_unpushed(repo, branch, base):
    """Refuse when the squash could reach origin only by force: its branch holds commits outside base."""
    listed = git(repo, "ls-remote", "origin", f"refs/heads/{branch}").split()
    if not listed:
        return
    remote = listed[0]
    known = git_raw(repo, "cat-file", "-e", f"{remote}^{{commit}}")[0] == 0
    if not known or not ancestor(repo, remote, base):
        raise ValueError(f"origin/{branch} is already pushed, and squashing it would need a force push. "
                         f"Run `git switch -c {branch}-squashed`, prepare the PR from that branch "
                         "and close the old PR")


def squash_message(repo, base, head):
    """Every commit message, oldest first, with all their trailers gathered into one final block."""
    bodies, trailers = [], {}
    for commit in git(repo, "rev-list", "--reverse", "--topo-order", f"{base}..{head}").splitlines():
        body, block, found = (git(repo, "show", "-s", f"--format={fmt}", commit)
                              for fmt in ("%B", "%(trailers)", "%(trailers:only)"))
        if block == found:  # A pure trailer block moves to the end; a mixed one also stays in place.
            body = body.removesuffix(block).strip()
        bodies.append(body)
        # Split before each unindented line, so a trailer keeps its continuation lines.
        trailers.update(dict.fromkeys(filter(None, re.split(r"\n(?!\s)", found.strip()))))
    return "\n\n".join(filter(None, [*bodies, "\n".join(trailers)])) + "\n"


def squash(repo, branch, base, head):
    """Replace base..head with one commit of the same tree. The old head stays under a local ref."""
    require_unpushed(repo, branch, base)
    signed = git_raw(repo, "config", "--bool", "commit.gpgsign")[1].strip() == "true"
    squashed = git(repo, "commit-tree", *(["-S"] if signed else []), f"{head}^{{tree}}", "-p", base,
                   "-m", squash_message(repo, base, head))
    kept = f"refs/flowstate/pre-squash/{head}"
    git(repo, "update-ref", kept, head)
    require_checkout(repo, branch, head)
    git(repo, "update-ref", "-m", "land: squash for PR", f"refs/heads/{branch}", squashed, head)
    print(f"Squashed {branch} into {squashed}. Previous head: {head} (kept at {kept})", flush=True)
    return squashed


def prepare_pr(repo, branch, checks, stage, squash_commits=False):
    stage("fetch")
    base = stack.fetch(repo, branch=BASE)
    head = snapshot(repo, branch, base)
    if squash_commits and needs_squash(repo, base, head):
        stage("stale base")  # Before the rewrite: the guard finds a stale squash by its original commit.
        status = stale_base_status(repo)
        if status:
            return status, base, head
        head = squash(repo, branch, base, head)
    if git(repo, "show", "-s", "--format=%P", head) != base:
        raise ValueError("the PR needs one commit directly on origin/main. Update and reverify the task branch")
    status = check_worktree(repo, checks, stage, branch, base, head)
    return status, base, head


def verify_remote(repo, merged, expected_tree=None, expected_base=None):
    actual = stack.fetch(repo, branch=BASE)
    if stack.rev(repo, merged) != merged or not ancestor(repo, merged, actual):
        raise ValueError(f"could not verify merged object {merged} on origin/{BASE}")
    if expected_tree and git(repo, "rev-parse", f"{merged}^{{tree}}") != expected_tree:
        raise ValueError(f"remote object {merged} differs from the verified source tree")
    if expected_base:
        if stack.rev(repo, f"{merged}^1") != expected_base:
            raise ValueError(f"remote object {merged}'s first parent differs from the verified base")
        if merged not in git(repo, "rev-list", "--first-parent", f"{expected_base}..{actual}").splitlines():
            raise ValueError(f"remote object {merged} is missing from the first-parent history of {BASE_REF}")
    print(f"Verified on origin/{BASE}: {merged}", flush=True)
    return merged


def locate_merge(repo, base, tree):
    remote = stack.fetch(repo, branch=BASE)
    if stack.rev(repo, base) != base or not ancestor(repo, base, remote):
        raise ValueError("the verified base is missing from the remote main history")
    entries = git(repo, "log", "--first-parent", "--format=%H %T %P", f"{base}..{remote}").splitlines()
    matches = [commit for commit, contents, parent, *_ in map(str.split, entries)
               if parent == base and contents == tree]
    if len(matches) != 1:
        raise ValueError("could not identify a unique merged commit from the verified base and tree")
    return matches[0]


def live_checkout_behind(root, ref):
    """Commits on ref that root's HEAD lacks (0 when level or ahead). Raises ValueError when it cannot compare."""
    code, output = git_raw(root, "rev-list", "--count", f"HEAD..{ref}")
    if code != 0 or not output.strip().isdigit():
        raise ValueError(f"cannot compare {root} with {ref}: unknown ref or not a git repo")
    return int(output.strip())


def fast_forward_skip_reason(root, merged):
    """Why the primary checkout cannot fast-forward to merged, or None when it can or already has it."""
    if git(root, "branch", "--show-current") != BASE:
        return "not on main"
    if has_tracked_changes(root):
        return "tracked changes"
    if ancestor(root, merged, "HEAD"):
        return None
    if not ancestor(root, "HEAD", merged):
        return "diverged"
    return None


def refresh_installed_main(root, merged):
    """Fast-forward the primary checkout under the shared post-land lock. Returns the skip reason or None."""
    try:
        with postland_state.postland_lock(root):
            reason = fast_forward_skip_reason(root, merged)
            if reason or ancestor(root, merged, "HEAD"):
                return reason
            git(root, "merge", "--quiet", "--ff-only", "--no-autostash", "--no-overwrite-ignore", merged)
    except (OSError, RuntimeError, ValueError) as error:
        return f"merge refused: {error}"
    return None


def report_live_checkout(root, merged, reason):
    try:
        behind = live_checkout_behind(root, merged)
    except ValueError as error:
        print(f"LIVE CHECKOUT BEHIND: {root} cannot be compared with the merged commit {merged}: {error}", flush=True)
        return
    if behind:
        reason = reason or "still behind after the fast-forward"
        print(f"LIVE CHECKOUT BEHIND: {root} is {behind} commit(s) behind the merged commit {merged}: {reason}",
              flush=True)


def complete_landing(root, bt, branch, landed):
    require_checkout(branch.worktree, landed.branch, landed.head)
    reason = refresh_installed_main(root, landed.merged)
    report_live_checkout(root, landed.merged, reason)
    require_checkout(branch.worktree, landed.branch, landed.head)
    if bt is None:
        return
    after_landing(bt, branch, landed.merged)


def finish_direct(repo, landed):
    try:
        require_checkout(repo, landed.branch, landed.head)
        git(repo, "checkout", "--quiet", "--detach", landed.head)
    except ValueError as error:
        print(f"Warning: could not detach '{landed.branch}' after landing: {error}", flush=True)
        return
    code, _ = git_raw(repo, "branch", "-d", "--", landed.branch)
    if code:
        print(f"Warning: could not delete '{landed.branch}'", flush=True)


def _primary_ready(repo, merged):
    code, head = git_raw(repo, "rev-parse", "HEAD")
    return code == 0 and head.strip() == merged and not has_local_changes(repo)


def after_landing(bt, branch, merged):
    from testsched import postland

    bt.main = merged
    if not (bt.repo and _primary_ready(bt.repo, merged)):
        bt.repo = branch.worktree
    postland.after(bt, [{"branch": branch.name, "worktree": branch.worktree, "sha": merged}],
                   entry_point="land_worktree")
