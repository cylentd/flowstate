"""The approved pair (SPEC 12, "Approved pair"): one reviewed commit and the one base it may land on.
`take_env()` reads it once for `ts.py`, `drift()` says why the checkout or remote no longer matches it, and
`tidy()` does the local cleanup `git land --verified-branch` leaves to its caller."""
import os
import re
from collections import namedtuple

from testsched import stack
from testsched.gitproc import git_raw, say

HEAD_ENV, BASE_ENV = "TESTSCHED_APPROVED_HEAD", "TESTSCHED_APPROVED_BASE"
_FULL_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")     # SHA-1 or SHA-256 object ids, never abbreviated
Approved = namedtuple("Approved", "head base")


def from_env(environ):
    """The pair, None when neither variable is set, else ValueError."""
    if HEAD_ENV not in environ and BASE_ENV not in environ:
        return None
    values = [environ.get(name) for name in (HEAD_ENV, BASE_ENV)]
    if not all(value and _FULL_SHA.fullmatch(value) for value in values):
        raise ValueError(f"{HEAD_ENV} and {BASE_ENV} must both be full lowercase commit ids")
    return Approved(*values)


def take_env():
    """The pair, removed from this process so that no child command inherits it."""
    pair = from_env(os.environ)
    for name in (HEAD_ENV, BASE_ENV):
        os.environ.pop(name, None)
    return pair


def require_single(pair, names, base):
    if pair and (base != "main" or len(names) != 1 or names[0] == base):
        raise ValueError("an approved pair lands exactly one task branch on main")


def drift(pair, branch, base="main", *, fetch=True):
    """Why `branch` (name, worktree) or origin/<base> no longer matches the pair, or None."""
    name, worktree = branch
    try:
        remote = stack.fetch(worktree, branch=base) if fetch else stack.rev(worktree, f"origin/{base}")
        head = stack.rev(worktree, "HEAD")
        # [head, parent, ...]: a merge commit lists more than one parent
        lineage = git_raw(worktree, "rev-list", "--parents", "-n", "1", head)[1].split()
    except (RuntimeError, ValueError) as exc:
        return f"cannot verify the approved pair: {exc}"
    checked_out = git_raw(worktree, "rev-parse", "--abbrev-ref", "HEAD")[1].strip()
    if remote != pair.base:
        return f"origin/{base} is {remote}, not the approved base"
    if checked_out != name:
        return f"worktree is on {checked_out or '?'}, not {name}"
    if head != pair.head:
        return f"HEAD is {head}, not the approved head"
    if lineage != [head, pair.base]:
        return "the approved head is not one commit on the approved base"
    return None


def main_after(pair, repo, landed, base="main"):
    """origin/<base> once a batch is over. A pinned run's outcome must survive a remote it cannot reach:
    a refused land does not fetch again, and a failed fetch after a push reports the pushed head."""
    if pair and not landed:
        return stack.rev(repo, f"origin/{base}")
    try:
        return stack.fetch(repo, branch=base)
    except (RuntimeError, ValueError) as exc:
        if not pair:
            raise
        say(f"warning: landed, but the fetch after the push failed: {exc}")
        return landed[-1]["sha"]


def _read(where, *args):
    """git's stripped output, or RuntimeError: an unreadable state is never acted on."""
    code, out = git_raw(where, *args)
    if code != 0:
        raise RuntimeError(f"git {args[0]} failed: {out.strip()[:200]}")
    return out.strip()


def _require_clean(where):
    if _read(where, "status", "--porcelain", "--untracked-files=normal"):
        raise RuntimeError(f"uncommitted changes in {where}")


def _holder(repo, ref):
    """The worktree that has `ref` checked out, or None."""
    path = None
    for line in _read(repo, "worktree", "list", "--porcelain").splitlines():
        key, _, value = line.partition(" ")
        path = value if key == "worktree" else path
        if (key, value) == ("branch", ref):
            return path
    return None


def _advance(repo, base, head):
    """Fast-forward the local <base> to the pushed head, only when nothing of its own would be lost."""
    ref = f"refs/heads/{base}"
    holder = _holder(repo, ref)
    old = _read(repo, "rev-parse", "--verify", "--quiet", ref)
    if git_raw(repo, "merge-base", "--is-ancestor", old, head)[0] != 0:
        raise RuntimeError(f"local {base} is not an ancestor of the landed commit")
    if not holder:
        _read(repo, "update-ref", ref, head, old)    # fails if <base> moved since it was read
        return
    if _read(holder, "rev-parse", "--abbrev-ref", "HEAD") != base:
        raise RuntimeError(f"{holder} is no longer on {base}")
    _require_clean(holder)
    _read(holder, "merge", "--quiet", "--ff-only", "--no-overwrite-ignore", head)


def _retire(worktree, name, head):
    """Detach and delete the task branch, only while it is still exactly what was landed."""
    if _read(worktree, "rev-parse", "--abbrev-ref", "HEAD") != name:
        raise RuntimeError(f"{worktree} is no longer on {name}")
    if _read(worktree, "rev-parse", "HEAD") != head:
        raise RuntimeError(f"{name} has moved past the landed commit")
    _require_clean(worktree)
    _read(worktree, "checkout", "--quiet", "--detach", head)
    _read(worktree, "branch", "-d", name)


def tidy(repo, branch, head, base="main"):
    """After `head` was pushed: move the local <base>, then retire the landed branch. Each step that
    cannot be proven safe is left alone with a warning; the land itself has already succeeded."""
    name, worktree = branch
    for step in (lambda: _advance(repo, base, head), lambda: _retire(worktree, name, head)):
        try:
            step()
        except RuntimeError as exc:
            say(f"warning: landed, but local cleanup was skipped: {exc}")
