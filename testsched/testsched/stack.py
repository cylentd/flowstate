"""Stack one-commit branches into one chain, restack it, and bisect it (SPEC 12 steps 3, 5, 6).

Each branch sits in its own worktree with one commit on top of origin/main (step 1's guard). Stacking
rebases branch i onto branch i-1's tip,
`git -C <wt_i> rebase --no-update-refs --onto <tip_{i-1}> <b_i>~1 <b_i>` (a global rebase.updateRefs
would move stacked branches), so branch i's tree is main + 1..i and the top's HEAD holds every lower
branch's exact commit: one `git land` from the top pushes them all, one commit per branch, in order.

Restacking after main moved is the same call: each branch's `~1` is still the lower branch's old tip,
so `--onto` the new tip carries exactly one commit per branch.

`merge=ours` in .gitattributes is ignored unless the driver is defined, so `stack` defines it
(as worker-app's land.ps1 does): a generated file never ejects a branch.
"""
import os
import subprocess
from collections import namedtuple
from pathlib import Path

from testsched.gitproc import run, run_process, say, testing_scripts

Branch = namedtuple("Branch", "name worktree")
Stacked = namedtuple("Stacked", "branch worktree sha")
Ejected = namedtuple("Ejected", "branch worktree reason paths detail")
Result = namedtuple("Result", "stacked ejected base")


def git(worktree, *args):
    """Run git in `worktree`; returns (exit code, stdout, stderr), never raises on a git failure."""
    env = dict(os.environ, GIT_EDITOR="true", GIT_TERMINAL_PROMPT="0")
    try:
        out = run_process(["git", "-C", str(worktree), *args], default=subprocess.run, capture_output=True,
                             encoding="utf-8", errors="replace",
                             env=env, stdin=subprocess.DEVNULL)
    except OSError as exc:
        return 128, "", str(exc)
    return out.returncode, (out.stdout or "").strip(), (out.stderr or "").strip()


def rev(worktree, ref):
    code, out, err = git(worktree, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if code != 0 or not out:
        raise ValueError(f"cannot resolve {ref} in {worktree}: {err or 'no such commit'}")
    return out


def ensure_ours_driver(worktree):
    """Define `merge.ours.driver` when unset, so `merge=ours` paths settle a rebase silently."""
    code, out, _ = git(worktree, "config", "--local", "--get", "merge.ours.driver")
    if code == 0 and out:
        return False
    git(worktree, "config", "--local", "merge.ours.driver", "true")
    return True


def _abort(worktree):
    """Leave the worktree as it was before a failed rebase. Abort is a no-op error when none runs."""
    git(worktree, "rebase", "--abort")


def _conflicts(worktree):
    code, out, _ = git(worktree, "diff", "--name-only", "--diff-filter=U")
    return sorted(out.splitlines()) if code == 0 and out else []


def review_transition(branch, tip, policy_base, *, check_only=False):
    """Read review policy from the published base, even when the target parent is a sibling."""
    name, worktree = branch
    code, config, _ = git(worktree, "ls-tree", policy_base, "--", ".testing.json")
    if code != 0:
        return 2, "cannot read testing policy at rebase target"
    if not config:
        return None
    script = Path(testing_scripts()) / "verdict_rebase.py"
    if not script.is_file():
        script = Path(__file__).resolve().parents[2] / "shared/skills/testing/scripts/verdict_rebase.py"
    argv = ["python", str(script.resolve()), "--repo", ".", "--base", tip, "--branch", name,
            "--policy-base", policy_base]
    return run([*argv, "--check-only"] if check_only else argv, worktree)


def rebase_onto(branch, tip, *, policy_base=None):
    """Rebase `branch`'s one commit onto `tip`. Returns its new sha, or an Ejected."""
    name, wt = branch
    if not os.path.isdir(wt):
        return Ejected(name, wt, "rebase", [], f"no worktree at {wt}")
    reviewed = review_transition(branch, tip, policy_base) if policy_base is not None else None
    if reviewed is None:
        code, out, err = git(wt, "rebase", "--no-update-refs", "--onto", tip, f"{name}~1", name)
    else:
        code, out = reviewed
        err = ""
        if code not in (0, 1):
            say(f"{name}: {out.strip()}")
            return Ejected(name, wt, "review carry", [], out)
        if code == 0 and out:
            say(out.strip())
    if code == 0:
        return rev(wt, "HEAD")
    paths = _conflicts(wt)
    _abort(wt)
    reason = "conflict" if paths else "rebase"
    return Ejected(name, wt, reason, paths, (err or out)[-2000:])


def stack(branches, base="origin/main", *, check=None):
    """Step 3: stack `branches` (in order) on `base`. A branch that fails to rebase is ejected and
    the rest stack on the last good tip. Returns Result(stacked, ejected, base_sha)."""
    branches = [Branch(*b) for b in branches]
    if not branches:
        raise ValueError("nothing to stack")
    anchor = next((b.worktree for b in branches if os.path.isdir(b.worktree)), None)
    if anchor is None:
        raise ValueError("no branch worktree exists")
    base_sha = rev(anchor, base)
    ensure_ours_driver(anchor)
    tip, stacked, ejected = base_sha, [], []
    for branch in branches:
        got = rebase_onto(branch, tip, policy_base=base_sha if check else None)
        if isinstance(got, Ejected):
            ejected.append(got)
            continue
        if check and not check(branch, tip):
            continue
        tip = got
        stacked.append(Stacked(branch.name, branch.worktree, got))
    return Result(stacked, ejected, base_sha)


def chain(worktree, base="origin/main"):
    """The commits HEAD holds over `base`, oldest first: what one `git land` from here pushes."""
    code, out, err = git(worktree, "rev-list", "--reverse", f"{base}..HEAD")
    if code != 0:
        raise ValueError(f"rev-list failed in {worktree}: {err}")
    return out.splitlines()


def verify(stacked, base):
    """Confirm each checked worktree and its review still match the proposed Git chain."""
    parent = base
    for item in stacked:
        if rev(item.worktree, "HEAD") != item.sha:
            return Ejected(item.branch, item.worktree, "changed head", [], "HEAD changed after branch checks")
        branch = Branch(item.branch, item.worktree)
        result = review_transition(branch, parent, base, check_only=True)
        if result and result[0]:
            return Ejected(item.branch, item.worktree, "review carry", [], result[1])
        parent = item.sha
    top = stacked[-1]
    if chain(top.worktree, base) != [item.sha for item in stacked]:
        return Ejected(top.branch, top.worktree, "changed head", [], "the proposed chain changed after checks")
    return None


def fetch(worktree, remote="origin", branch="main"):
    """Step 6: fetch `remote/branch` and return its sha."""
    code, _, err = git(worktree, "fetch", "--quiet", remote, branch)
    if code != 0:
        raise RuntimeError(f"fetch {remote} {branch} failed: {err}")
    return rev(worktree, f"{remote}/{branch}")


def main_moved(worktree, seen, remote="origin", branch="main"):
    """Step 6: True when `remote/branch`, freshly fetched, is no longer the sha the stack sits on."""
    return fetch(worktree, remote, branch) != seen


def first_failing(k, test, known_top_fails=True):
    """Step 5: the smallest m in 1..k whose prefix 1..m fails, by binary search.

    `test(m)` runs the tests on stack worktree m (tree = main + 1..m) and returns True on a pass.
    Failure is assumed monotone: a failing prefix stays failing as branches are added. With
    `known_top_fails` (step 4 already saw the top fail) the top is not re-run: ceil(log2 k) calls.
    Otherwise the top is tested first, one more call, and None means it passed.
    """
    if k < 1:
        raise ValueError("k must be at least 1")
    if not known_top_fails and test(k):
        return None
    lo, hi = 1, k  # invariant: prefix hi fails; every prefix below lo passes
    while lo < hi:
        mid = (lo + hi) // 2
        if test(mid):
            lo = mid + 1
        else:
            hi = mid
    return lo


def split(items, m):
    """Step 5's outcome: land 1..m-1, eject m, requeue m+1..k."""
    if not 1 <= m <= len(items):
        raise ValueError(f"m={m} is outside 1..{len(items)}")
    return list(items[:m - 1]), items[m - 1], list(items[m:])
