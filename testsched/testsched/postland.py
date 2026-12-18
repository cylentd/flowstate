"""What a batch does after `git land` pushed (#878, split out of batch.py): tidy the lower branches, run the
`record` and `after_land` commands, put requeued branches back on main.
`postland.tidy(bt, landed)`, `postland.after(bt, landed)`, `postland.normalise_requeued(bt)`; `bt` is the batch."""
from loadgate import state
from testsched import postland_state, stack
from testsched.gitproc import git_raw, run, say, start_detached, status_lines, testing_scripts
import os
import pathlib
import sys


def tidy(bt, landed):
    """Lower branches: detach their worktree and delete the ref (git land did the top)."""
    for item in landed[:-1]:
        for args in (("checkout", "--quiet", "--detach"), ("branch", "-d", item["branch"])):
            code, out = git_raw(item["worktree"], *args)
            if code != 0:
                say(f"warning: git {args[0]} for {item['branch']} failed: {out.strip()[:200]}")


def _install_target(bt, landed):
    """Return `(target_sha, install_cwd)` matching the landed revision even if the primary checkout is dirty."""
    top_wt = landed[-1]["worktree"]
    landed_sha = landed[-1]["sha"]
    if bt.main:
        code, head = git_raw(bt.repo, "rev-parse", "HEAD")
        if code == 0 and head.strip() == bt.main and not status_lines(bt.repo):
            return bt.main, bt.repo
    return landed_sha, top_wt


def _is_primary_checkout(cwd):
    """True when `cwd` is the persistent primary checkout rather than a transient linked worktree."""
    code_dir, git_dir = git_raw(cwd, "rev-parse", "--path-format=absolute", "--git-dir")
    code_common, common_dir = git_raw(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if code_dir != 0 or code_common != 0 or not git_dir.strip() or not common_dir.strip():
        return False
    try:
        return pathlib.Path(git_dir.strip()).resolve() == pathlib.Path(common_dir.strip()).resolve()
    except OSError:
        return False


def _detached_env():
    pkg_root = str(pathlib.Path(__file__).resolve().parents[1])
    existing = os.environ.get("PYTHONPATH", "")
    paths = [p for p in existing.split(os.pathsep) if p]
    if pkg_root not in paths:
        paths.insert(0, pkg_root)
    return {"PYTHONPATH": os.pathsep.join(paths)}


def after(bt, landed, *, entry_point="batch"):
    """`record` per landed branch, `after_land` once (the top tree's config, now main's); failures warn."""
    if not landed:
        return
    conf = bt.conf_of(landed[-1]["worktree"])
    for item in landed:
        state.event("land", batch=bt.id, branch=item["branch"], sha=item["sha"])
        if conf.record:
            code, _ = run(conf.record.render(base=f"origin/{bt.base}", sha=item["sha"],
                                             testing_scripts=testing_scripts()), bt.repo)
            if code != 0:
                say(f"warning: record for {item['branch']} exited {code}")
    cmd = conf.after_land
    if not cmd:
        return
    target_sha, install_cwd = _install_target(bt, landed)
    argv = cmd.render(base=f"origin/{bt.base}", sha=target_sha, testing_scripts=testing_scripts())
    if cmd.detached and _is_primary_checkout(install_cwd):
        wrapper = [sys.executable, "-m", "testsched.postland_state",
                   "--repo", str(bt.repo), "--cwd", str(install_cwd),
                   "--sha", target_sha, "--entry-point", f"{entry_point}:detached",
                   "--", *argv]
        start_detached(wrapper, install_cwd, bt.logs / "after_land.log",
                       extra_env=_detached_env(), strip_env=postland_state.LOCK_ENV_VARS)
        return
    result = postland_state.run_serialized_install(
        bt.repo,
        target_sha,
        lambda lease: run(argv, install_cwd, extra_env=lease.child_env()),
        entry_point=entry_point,
    )
    if result.ran and result.exit_code != 0:
        say(f"warning: after_land exited {result.exit_code}")


def normalise_requeued(bt):
    """Put each requeued branch back to one commit on the current main, so its next batch's guards pass."""
    by_name = {b.name: b for b in bt.branches}
    for name in bt.requeue:
        got = stack.rebase_onto(by_name[name], bt.main)
        if isinstance(got, stack.Ejected):
            say(f"warning: {name} stays stacked ({got.reason}); it needs a rebase by hand")
