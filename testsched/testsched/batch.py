"""Batch land (SPEC 12): land up to 4 one-commit branches with one test run, one build and one push.
`result = batch.land(repo, [("b1", wt1), ("b2", wt2)], yes={"b2"})`

The steps are SPEC 12's table, each printed as one line. Each tree lands with its own `.testsched.json`,
except `test`, `test_full`, `test_skip`, `quiet`, `dirty_ok`, `docs_only` and the base's `branch_checks`,
which come from origin/<base> (a branch may add checks). The top's test runs on a loadgate `land` claim's workers.
Never removes a worktree. A batch's state is
`<LOADGATE_HOME>/tests/batches/<id>.json`; a dead lander's stays `running` until `reap()` marks it
`abandoned`, with nothing pushed (one atomic `git land`). A dry run prints the plan and writes no state.
Result: {id, landed:[{branch, sha}], ejected:[{branch, reason, failing, log, check?, exit?}], requeue:[branch],
flaky:[id], main, exit}. `check` (the failed command) and `exit` (its code) are set only for a `branch check`
eject. Exit 0 all landed, 10 some, 1 none, 2 queue timeout."""
import collections
import contextlib
import os
import re
import time
from pathlib import Path

from loadgate import procs, state
from testsched import approval, eject_report, landtime, postland, queue, repoconf, runcost, runner, stack
from testsched.batchstate import batches_dir, read_batch, reap  # noqa: F401  (read_batch: batch's public API)
from testsched.gitproc import (git_land, git_raw, run, say, status_lines, testing_scripts,
                             using_process_runner)

MAX_BRANCHES = 4          # accepted 2026-10-07
MAX_RESTACKS = 3          # main moving more often than this inside the queue: give up, requeue
RETRY_EXITS = (2, 3)      # git land: origin/main moved (push race, or HEAD lacks it)
EXIT_ALL, EXIT_SOME, EXIT_NONE, EXIT_QUEUE = 0, 10, 1, 2
_FAILED = re.compile(r"^(?:FAILED|ERROR) (\S+)", re.M)
_PYTHON = re.compile(r"(?:python|pypy)(?:[0-9]+(?:\.[0-9]+)*)?|py")
LAND_TIMER = Path(__file__).resolve().parents[2] / "shared/skills/testing/scripts/land_run.py"
MAX_FAILURE_LABEL_BYTES = 64  # ASCII suite label, without command arguments or paths.
MAX_FAILURE_LINES = 3  # Canonical error labels in output order, without message text.
_SUITE_LABEL = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]*")
_ERROR_LABEL = re.compile(r"(?:E +|(?:FAILED|ERROR) \S+ - )?"
                          r"(AssertionError|ImportError|ModuleNotFoundError|TypeError|ValueError|RuntimeError)"
                          r"(?=:|$)")
_SHELL_ERROR = re.compile(r"(?:error\b|npm (?:err!|error)(?:\s|$))", re.IGNORECASE)
CheckFailure = collections.namedtuple("CheckFailure", "command code output")
clock = time.monotonic    # land time's clock, a seam for tests


def failed_ids(output):
    """Test ids from pytest's short summary (`FAILED <id> - ...`), in order, once each."""
    return list(dict.fromkeys(_FAILED.findall(output or "")))


def _failure_suite(program, args, fallback):
    label = fallback
    if program in ("npm", "pnpm", "yarn", "bun") and args[:1] == ("run",):
        label = next(iter(args[1:]), fallback)
    elif args and args[0].endswith((".py", ".sh", ".ps1")):
        label = os.path.basename(args[0])
    return label if len(label) <= MAX_FAILURE_LABEL_BYTES and _SUITE_LABEL.fullmatch(label) else fallback


def _failure_lines(output):
    # Exception messages, tracebacks and shell errors can quote arbitrary environment values.
    lines = []
    for raw in output.splitlines():
        line = raw.lstrip()
        match = _ERROR_LABEL.match(line)
        if not match and not _SHELL_ERROR.match(line):
            continue
        label = match[1] if match else "Error"
        if label not in lines:
            lines.append(label)
        if len(lines) == MAX_FAILURE_LINES:
            break
    return lines or ["Command failed"]


def _record_failure(wt, argv, fallback, output):
    """Send only bounded labels to the timer through the caller's process environment."""
    executable = os.path.basename(argv[0])
    program = executable.removesuffix(".exe")
    args = argv[1:]
    is_pytest = program == "pytest" or (_PYTHON.fullmatch(program) and args[:2] == ("-m", "pytest"))
    suite = "pytest" if is_pytest else _failure_suite(os.path.splitext(executable)[0], args, fallback)
    if LAND_TIMER.is_file():
        code, warning = run(["python", str(LAND_TIMER), "test-failure", suite,
                             *_failure_lines(output)], wt)
        if code or warning:
            say("land timing: could not record test failure receipt")


def record_test_failure(bt, wt, _failing, output):
    """Record suite diagnostics with the scheduled caller's existing argument order."""
    conf = bt.conf_of(wt)
    command, suite = (conf.test_full, "test_full") if bt.full else (conf.test, "test")
    _record_failure(wt, command.argv, suite, output)


class Batch:
    """One batch's decisions and its state file."""

    def __init__(self, repo, conf, branches, full, yes, ensure, land_fn, base, lg=None):
        self.repo, self.conf, self.full, self.yes = str(repo), conf, full, yes
        self.ensure, self.land_fn, self.base, self.lg = ensure, land_fn, base, lg
        self.branches = [stack.Branch(*b) for b in branches]
        self.id = f"{queue.ticks(queue.utcnow()):020d}-{os.getpid()}"
        self.landed, self.ejected, self.requeue, self.flaky = [], [], [], []
        self.quiet, self.ignored, self.error, self.main = {}, {}, None, None
        self.docs_only, self.timing = set(), landtime.Timing()
        self.approved = None    # approval.Approved: publish that commit unchanged or nothing
        self.logs = state.home_path() / "tests" / "batches" / self.id

    def conf_of(self, wt):
        """The caller's config, else `wt`'s own `.testsched.json` (else the main checkout's) with
        `quiet`, `docs_only` and the checks taken from origin/<base>, so a branch can add a check but cannot weaken
        its own gate."""
        return self.conf or repoconf.load_gated(wt, self.repo, f"origin/{self.base}")

    def skips_tests(self, names):
        """True when there are branches and each one is docs only: the batch has no test step."""
        names = set(names)
        return bool(names) and names <= self.docs_only

    def save(self, status="running", stage=""):
        rec = {"id": self.id, "pid": os.getpid(), "created": procs.created(os.getpid()), "status": status,
               "stage": stage, "repo": self.repo, "branches": [b.name for b in self.branches]}
        if status != "running":
            rec["result"] = self.result()
        state.atomic_write(batches_dir() / f"{self.id}.json", rec)
        if stage:
            say(stage)

    def wants_yes(self, name):
        return self.yes is True or (not isinstance(self.yes, bool) and name in self.yes)

    def eject(self, name, reason, failing=(), output="", check=None):
        """`check` is the CheckFailure of a failed branch check: its command, exit code and output tail print."""
        self.logs.mkdir(parents=True, exist_ok=True)
        log = self.logs / f"{re.sub(r'[^A-Za-z0-9_.-]+', '-', name)}.log"
        log.write_text(f"$ {check.command}\nexit code {check.code}\n{check.output}" if check else output or "",
                       encoding="utf-8")
        entry = {"branch": name, "reason": reason, "failing": list(failing), "log": str(log)}
        if check:
            entry.update(check=check.command, exit=check.code)
        self.ejected.append(entry)
        state.event("eject", batch=self.id, branch=name, reason=reason, failing=list(failing))
        eject_report.report(name, reason, failing, check, log)

    def values(self, wt, *, base=None):
        code, out = git_raw(wt, "rev-parse", "HEAD")
        return {"base": base or f"origin/{self.base}", "sha": out.strip() if code == 0 else None,
                "testing_scripts": testing_scripts()}

    def record_fallback(self, source, reason, paths=(), detail="", *, emit=True):
        entry = {"source": source, "reason": reason, "paths": list(paths),
                 **({"detail": detail} if detail else {})}
        if not self.timing.record_fallback(entry):
            return
        state.event("full_suite_fallback", batch=self.id, source=source, reason=reason, paths=list(paths))
        if emit:
            say(landtime.format_fallback(reason, paths, detail))

    def result(self):
        if not self.landed:
            code = EXIT_QUEUE if self.error == "queue timeout" else EXIT_NONE
        else:
            code = EXIT_ALL if not (self.ejected or self.requeue) else EXIT_SOME
        return {"id": self.id, "landed": self.landed, "ejected": self.ejected, "requeue": self.requeue,
                "flaky": self.flaky, "fallbacks": list(self.timing.fallbacks), "main": self.main, "exit": code,
                **({"error": self.error} if self.error else {})}


# ---- step 1: guards ----

def guard(bt, branch):
    """Why `branch` may not land, or None; records whether its diff is all quiet."""
    name, wt = branch
    if name == bt.base:
        return "is the base branch"
    if not os.path.isdir(wt):
        return "no worktree"
    code, head = git_raw(wt, "rev-parse", "--abbrev-ref", "HEAD")
    if code != 0 or head.strip() != name:
        return f"worktree is on {head.strip() or '?'}, not {name}"
    others = {stack.git(wt, "rev-parse", b.name)[1] for b in bt.branches if b.name != name}
    code, out = git_raw(wt, "rev-list", f"origin/{bt.base}..{name}")
    own = [c for c in out.split() if c not in others]
    if code != 0 or len(own) != 1:
        return "not one commit"
    try:
        conf = bt.conf_of(wt)
    except (repoconf.ConfigError, OSError) as exc:
        return f"bad {repoconf.FILENAME}: {exc}"
    lines = [ln for ln in status_lines(wt) if ln.strip()]
    if conf.unfinished(lines):
        return "uncommitted changes"
    bt.ignored[name] = len(lines)
    code, paths = git_raw(wt, "diff", "--name-only", "--no-renames", "-z", f"{name}~1", name)
    if code != 0:
        return "cannot read changed paths"
    names = list(filter(None, paths.split("\0")))
    bt.quiet[name] = conf.all_quiet(names)
    if not bt.full and conf.is_docs_only(names):
        bt.docs_only.add(name)
    if not bt.quiet[name] and not bt.wants_yes(name):
        return "needs --yes"
    return None


def branch_check(bt, branch, parent, *, scheduled=False):
    """Check a branch's own commit against its immediate parent in the proposed stack."""
    started = clock()
    conf = bt.conf_of(branch.worktree)
    bt.docs_only.discard(branch.name)
    code, paths = git_raw(branch.worktree, "diff", "--name-only", "--no-renames", "-z", parent, "HEAD")
    if code != 0:
        bt.eject(branch.name, "cannot read changed paths", output=paths)
        return False
    if not bt.full and conf.is_docs_only(list(filter(None, paths.split("\0")))):
        bt.docs_only.add(branch.name)
    for cmd in conf.docs_checks if branch.name in bt.docs_only else conf.branch_checks:
        step_started = clock()
        code, out = run(cmd.render(**bt.values(branch.worktree, base=parent)), branch.worktree,
                        {runner.FULL_ENV: "1"} if bt.full else None)
        bt.timing.step(cmd.argv, clock() - step_started)
        if not bt.full:
            for entry in landtime.parse_fallbacks(out, f"branch_check:{landtime.label(cmd.argv)}"):
                bt.record_fallback(entry["source"], entry["reason"], entry["paths"], entry.get("detail", ""))
        if code != 0:
            if scheduled or os.environ.get("AGENT_LAND_RUN"):
                _record_failure(branch.worktree, cmd.argv, "branch_check", out)
            bt.eject(branch.name, "branch check", check=CheckFailure(" ".join(cmd.argv), code, out))
            bt.timing.checks_s += clock() - started
            return False
    bt.timing.checks_s += clock() - started
    return True


def prepare(bt, branches):
    """Step 1: evaluate every guard before any rebase can move a sibling's ref."""
    passed = []
    for b in branches:
        bt.docs_only.discard(b.name)
        why = guard(bt, b)
        if why:
            bt.eject(b.name, why)
        else:
            passed.append(b)
    return passed


# ---- steps 3-5: stack, test the top, bisect ----

def test_argv(bt, wt):
    """The repo's test (or test_full) for `wt`'s tree, placeholders filled, before `-n`."""
    conf = bt.conf_of(wt)
    return (conf.test_full if bt.full else conf.test).render(**bt.values(wt))


def timed_argv(argv, workers):
    """`argv` on `workers`, asking pytest for its slowest tests. Any other runner is left as it is."""
    durations = [f"--durations={landtime.SLOWEST_SHOWN}"] if runner.runs_pytest(argv) else []
    return runner.with_workers(argv, workers) + durations


def test_tree(bt, wt):
    """(passed, failing ids, output): the repo's test on a loadgate `land` claim's workers (pytest gets
    `-n <granted>`, which overrides addopts), failed ids rerun once serially."""
    argv = test_argv(bt, wt)
    claim, workers = runner.claim_workers("land", f"batch {bt.id}", lg=bt.lg) if runner.runs_pytest(argv) \
        else (None, 0)
    try:
        with runcost.Cost("land", claim, f"batch {bt.id}", argv[:1], bt.lg) as cost:
            started = clock()     # after the claim: waiting for workers is not test time
            code, out = run(timed_argv(argv, workers), wt)
            bt.timing.tested(clock() - started, out)
            cost.code, cost.tests = code, runcost.count_tests(out)
    finally:
        if claim:
            claim.release()     # the serial rerun below is one worker
    if code == 0:
        return True, [], out
    ids = failed_ids(out)
    if not ids:
        return False, [], out
    started = clock()
    code2, out2 = run(runner.with_workers(argv, 0) + ids, wt, {"TESTSCHED_SERIAL": "1"})
    bt.timing.tested(clock() - started, out2)
    if code2 == 0:
        bt.flaky.extend(i for i in ids if i not in bt.flaky)
        state.event("flaky", batch=bt.id, ids=ids, worktree=str(wt))
        say(f"flaky: {', '.join(ids)} failed, then passed serially")
        return True, [], out
    return False, failed_ids(out2) or ids, out + "\n--- serial rerun ---\n" + out2


def diff_skips_tests(bt, wt):
    """True when the repo's `test_skip` exits 0 on `wt`, with its reason said. A `--full` land never asks, nor
    does a diff that changes the command's own file: the key comes from the base, the file it runs does not."""
    skip = bt.conf_of(wt).test_skip
    if bt.full or skip is None:
        return False
    argv = skip.render(**bt.values(wt))
    code, out = git_raw(wt, "diff", "--no-renames", "--name-only", f"origin/{bt.base}...HEAD")
    own = sorted(set(out.splitlines()) & set(argv))
    if code != 0 or own:
        say(f"test_skip not asked: this diff changes {', '.join(own) or 'an unknown set of files'}")
        reason = "test_skip_self_change" if own else "test_skip_diff_failed"
        detail = (f"diff changes test_skip command: {', '.join(own)}" if own
                  else "cannot read changed paths for test_skip")
        bt.record_fallback("test_skip", reason, own, detail)
        return False
    code, out = run(argv, wt)
    say(out.strip())
    if code != 0:
        parsed = landtime.parse_fallbacks(out, "test_skip")
        for entry in parsed:
            bt.record_fallback(entry["source"], entry["reason"], entry["paths"],
                               entry.get("detail", ""), emit=False)
        if not parsed and code != 1:
            bt.record_fallback("test_skip", "test_skip_error", (), f"test_skip exited {code}")
    return code == 0


def approved_stack(bt, branch):
    """The pinned branch where it already is: its review and checks, never a rebase."""
    item = stack.Stacked(branch.name, branch.worktree, bt.approved.head)
    failure = stack.verify([item], bt.approved.base)
    passed = not failure and branch_check(bt, branch, bt.approved.base)
    return stack.Result([item] if passed else [], [failure] if failure else [], bt.approved.base)


def stack_and_test(bt, branches, main_sha):
    """Steps 3-5 on `branches`: the Stacked prefix that passed, and the main sha it sits on."""
    bt.save(stage=f"stack and check {len(branches)} branch(es)")
    res = approved_stack(bt, branches[0]) if bt.approved else stack.stack(
        branches, base=main_sha, check=lambda branch, parent: branch_check(bt, branch, parent))
    for e in res.ejected:
        bt.eject(e.branch, e.reason, e.paths, e.detail)
    stacked = res.stacked
    if not stacked:
        return [], res.base
    if bt.skips_tests(s.branch for s in stacked):
        say("every branch is docs only: no tests")
        bt.timing.no_tests = True
        return stacked, res.base
    if diff_skips_tests(bt, stacked[-1].worktree):
        return stacked, res.base
    bt.save(stage=f"testing top {stacked[-1].branch} ({len(stacked)} stacked)")
    runs = {len(stacked): test_tree(bt, stacked[-1].worktree)}
    if runs[len(stacked)][0]:
        return stacked, res.base

    def probe(m):
        bt.save(stage=f"bisect: testing {stacked[m - 1].branch} (prefix 1..{m})")
        runs[m] = test_tree(bt, stacked[m - 1].worktree)
        return runs[m][0]

    m = stack.first_failing(len(stacked), probe)
    keep, bad, rest = stack.split(stacked, m)
    if os.environ.get("AGENT_LAND_RUN"):
        record_test_failure(bt, bad.worktree, runs[m][1], runs[m][2])
    bt.eject(bad.branch, "tests", runs[m][1], runs[m][2])
    bt.requeue.extend(s.branch for s in rest)
    return keep, res.base


# ---- step 7: build, fold ----

def build_fold(bt, landable):
    """Build on the top worktree and amend its commit with what the build changed. False on failure."""
    if all(bt.quiet.get(s.branch, False) for s in landable):
        say("every branch is quiet: no build")
        return True
    top = landable[-1].worktree
    conf = bt.conf_of(top)
    before = set(status_lines(top))
    steps = [c for c in (conf.pre_build,) if c]
    if bt.ensure is None and conf.build:
        steps.append(conf.build)
    for cmd in steps:
        code, out = run(cmd.render(**bt.values(top)), top)
        if code != 0:
            bt.error = f"{' '.join(cmd.argv)} failed ({code}): {out.strip()[-500:]}"
            return False
    if bt.ensure is not None:
        say(f"build: {bt.ensure(top)}")
    return fold(bt, top, before)


def freeze_fold(bt, top):
    """Update and fold tests/.frozen.json after checks and reviews pass. False on failure."""
    if not os.path.exists(os.path.join(top, ".testing.json")):
        return True
    before = set(status_lines(top))
    code, out = run(["python", os.path.join(testing_scripts(), "freeze.py"), "--repo", top, "--update"], top)
    if code != 0:
        bt.error = f"freeze --update failed ({code}): {out.strip()[-500:]}"
        return False
    extra = [p for p in changed_paths(top, before) if p != "tests/.frozen.json"]
    if extra:
        bt.error = f"freeze --update changed unexpected path(s): {', '.join(extra)}"
        return False
    return fold(bt, top, before)


def land_folds(bt, top, shas, base_sha):
    """Fold generated land-only artifacts after checks and reviews pass; return the updated chain or []."""
    if not freeze_fold(bt, top.worktree):
        return []
    flag_slow_lands(bt, top.worktree)
    final = [*shas[:-1], stack.rev(top.worktree, "HEAD")]
    if stack.chain(top.worktree, base_sha) != final:
        bt.error = "the proposed chain changed after land folds"
        return []
    return final


def changed_paths(top, before):
    return [ln[3:] for ln in status_lines(top) if ln not in before]  # magic-ok: git status --porcelain "XY " prefix


def fold(bt, top, before):
    changed = changed_paths(top, before)
    if not changed:
        say("build output unchanged: nothing to fold")
        return True
    if bt.approved:
        bt.error = f"the approved head cannot be amended; generated change(s) left in {top}: {', '.join(changed)}"
        return False
    for args in (("add", "-A", "--", *changed), ("commit", "--quiet", "--amend", "--no-edit")):
        code, out = git_raw(top, *args)
        if code != 0:
            bt.error = f"fold: git {args[0]} failed: {out.strip()[-500:]}"
            return False
    say(f"folded {len(changed)} built path(s) into the top commit")
    return True


def flag_slow_lands(bt, top):
    """On the third land over target in a row, add one TODO item to the top commit. Time never refuses a
    land: when the fold fails the item is dropped and the land goes on."""
    streak = [] if bt.timing.no_tests else landtime.over_streak(bt.repo, bt.timing.total)
    before = set(status_lines(top))
    if not streak or not landtime.add_todo(top, streak):
        return
    if fold(bt, top, before):
        say(f"land time: {landtime.STREAK} lands in a row over target, TODO item added")
        return
    say(f"warning: land time: TODO item dropped: {bt.error}")
    bt.error = None
    git_raw(top, "reset", "--quiet", "--", landtime.TODO_FILE)
    if git_raw(top, "cat-file", "-e", f"HEAD:{landtime.TODO_FILE}")[0] == 0:
        git_raw(top, "checkout", "--", landtime.TODO_FILE)
        return
    with contextlib.suppress(OSError):     # the item made the file: it goes with the item
        os.remove(os.path.join(top, landtime.TODO_FILE))


# ---- steps 6-8: queue, build, push ----

def check_fold(bt, landable, base_sha):
    """A build amendment needs fresh checks and any tests required on the amended tree."""
    top = landable[-1]
    parent = landable[-2].sha if len(landable) > 1 else base_sha
    if not branch_check(bt, stack.Branch(top.branch, top.worktree), parent):
        return False
    if bt.skips_tests(item.branch for item in landable) or diff_skips_tests(bt, top.worktree):
        return True
    passed, failing, output = test_tree(bt, top.worktree)
    if not passed:
        if os.environ.get("AGENT_LAND_RUN"):
            record_test_failure(bt, top.worktree, failing, output)
        bt.eject(top.branch, "tests", failing, output)
    return passed


def checked_chain(bt, landable, base_sha, head):
    top = landable[-1]
    final = [*landable[:-1], top._replace(sha=head)]
    failure = stack.verify(final, base_sha)
    if not failure and head != top.sha:
        if not check_fold(bt, final, base_sha):
            return []
        failure = stack.verify(final, base_sha)
    if failure:
        bt.eject(failure.branch, failure.reason, failure.paths, failure.detail)
        return []
    return [item.sha for item in final]


def push_loop(bt, landable, base_sha):
    """Inside the queue: restack when main moved, build, fold, git land. The landed list, or []."""
    retried, restacks = False, 0
    while landable:
        top = landable[-1]
        if stack.main_moved(top.worktree, base_sha, branch=bt.base):
            restacks += 1
            if restacks > MAX_RESTACKS:
                bt.error = f"origin/{bt.base} moved {restacks} times inside the queue"
                break
            bt.save(stage=f"origin/{bt.base} moved: restacking {len(landable)} branch(es)")
            updated = stack.rev(top.worktree, f"origin/{bt.base}")
            ready = prepare(bt, [stack.Branch(s.branch, s.worktree) for s in landable])
            landable, base_sha = stack_and_test(bt, ready, updated) if ready else ([], updated)
            continue
        bt.save(stage="build and fold")
        unfolded = stack.rev(top.worktree, "HEAD")
        if unfolded != top.sha:
            bt.error = "the proposed head changed after branch checks or tests"
            break
        if not build_fold(bt, landable):
            git_raw(top.worktree, "reset", "--quiet", "--hard", unfolded)
            break
        shas = checked_chain(bt, landable, base_sha, stack.rev(top.worktree, "HEAD"))
        if not shas:
            break
        shas = land_folds(bt, top, shas, base_sha)
        if not shas:
            git_raw(top.worktree, "reset", "--quiet", "--hard", unfolded)
            break
        bt.save(stage=f"git land from {top.branch}")
        code = (git_land(top.worktree, checked_head=shas[-1], checked_base=base_sha) if bt.land_fn is git_land
                else bt.land_fn(top.worktree))
        if code == 0:
            return [{"branch": s.branch, "sha": sha, "worktree": s.worktree} for s, sha in zip(landable, shas)]
        git_raw(top.worktree, "reset", "--quiet", "--hard", unfolded)    # a requeued branch carries no build
        if code in RETRY_EXITS and not retried:
            retried = True
            say(f"git land exit {code}: origin/{bt.base} moved, once more from the queue")
            continue
        bt.error = f"git land exit {code}: nothing landed"
        break
    ejected = {entry["branch"] for entry in bt.ejected}
    bt.requeue.extend(s.branch for s in landable if s.branch not in ejected)
    return []


def push_pinned(bt, landable, base_sha):
    """push_loop for an approved pair: no restack, retry, reset or requeue. The pair is rechecked after
    every step, and `git land --verified-branch` checks it at the push."""
    top = landable[-1]
    branch = stack.Branch(top.branch, top.worktree)
    steps = (lambda: build_fold(bt, landable),
             lambda: bool(checked_chain(bt, landable, base_sha, top.sha)),
             lambda: freeze_fold(bt, top.worktree))
    why = approval.drift(bt.approved, branch, bt.base)
    for step in steps:
        if why:
            break
        passed = step()
        why = approval.drift(bt.approved, branch, bt.base) or (
            None if passed else bt.error or "a required step failed")
    if not why:
        bt.save(stage=f"git land from {top.branch}")
        code = bt.land_fn(top.worktree, checked_head=top.sha, checked_base=base_sha, verified_branch=top.branch,
                          require_update=True)
        why = f"git land exit {code}: nothing landed" if code else None
    if why:
        if not any(entry["branch"] == top.branch for entry in bt.ejected):
            bt.eject(top.branch, why)
        return []
    approval.tidy(bt.repo, branch, top.sha, bt.base)
    return [{"branch": top.branch, "sha": top.sha, "worktree": top.worktree}]


def queue_and_push(bt, landable, base_sha):
    try:
        ticket = queue.enter(bt.repo, f"batch {bt.id}", say=say)
    except TimeoutError as exc:
        bt.error = "queue timeout"
        say(str(exc))
        bt.requeue.extend(s.branch for s in landable if not bt.approved)
        return []
    try:
        return (push_pinned if bt.approved else push_loop)(bt, landable, base_sha)
    finally:
        queue.leave(ticket)


def dry_plan(bt):
    """`plan` lines, in order: guards, live gate, test argv with `-n`, git land, after_land. A branch that
    would eject says why, and the plan for the rest (or, with none left, the last) still prints."""
    passing = []
    for b in bt.branches:
        why = guard(bt, b)
        n = bt.ignored.get(b.name)
        say(f"plan guard {b.name}: " + (f"would eject ({why})" if why else "pass (" + (
            "quiet" if bt.quiet[b.name] else "not quiet, --yes given") + "; "
            + (f"dirty_ok ignores {n} path(s))" if n else "nothing uncommitted)")))
        passing += [] if why else [b]
    if bt.approved:
        why = approval.drift(bt.approved, bt.branches[0], bt.base, fetch=False)
        say("plan approved pair: " + (f"would refuse ({why})" if why else "match"))
        passing = [] if why else passing
    top = (passing or bt.branches)[-1].worktree
    workers, fits = runner.preview_workers("land", lg=bt.lg)
    say("plan live gate: land " + ("fits" if fits["ok"] else "short on " + ", ".join(fits["waiting_on"]))
        + f", {workers} workers")
    try:
        conf, argv = bt.conf_of(top), runner.with_workers(test_argv(bt, top), workers)
    except (repoconf.ConfigError, OSError) as exc:
        conf, argv = None, [f"none ({exc})"]
    after_land = conf and conf.after_land and conf.after_land.render(**dict(bt.values(top), sha="<sha>"))
    docs = bt.skips_tests(b.name for b in passing)
    test = "test: none, every branch is docs only" if docs else "test: " + " ".join(argv)
    if not docs and conf and conf.test_skip and not bt.full:
        test += " (test_skip evaluated during land)"
    for line in (test, f"git land: from {top}", "after_land: " + (" ".join(after_land) if after_land else "none")):
        say(f"plan {line}")
    return passing


def plan_only(bt):
    """The plan and the result it predicts. Writes nothing: no state record, no reap, no logs."""
    ref = f"origin/{bt.base}"
    bt.main = stack.rev(bt.repo, ref)
    say(f"dry run uses locally fetched {ref}")
    ok = len(dry_plan(bt))
    return dict(bt.result(), exit=EXIT_ALL if ok == len(bt.branches) else EXIT_SOME if ok else EXIT_NONE)


# ---- the whole batch ----

def land(repo, branches, full=False, dry_run=False, yes=False, ensure=None, git_land=git_land, conf=None,
         base="main", lg=None, *, run_process=None, approved=None):
    """Land `branches` [(name, worktree), ...] in order as one batch (SPEC 12). Returns the result dict.

    `yes`: True, or the names allowed to change what readers see. `ensure(worktree)` builds the top
    (build.ensure); None runs the config's `build` command. `git_land(worktree)` returns git land's exit.
    `conf` None: each tree's own config with gating keys from origin/<base>. `lg`: loadgate test doubles.
    `run_process`: optional subprocess.run-compatible runner for synchronous commands in this batch."""
    if len(branches) > MAX_BRANCHES:
        raise ValueError(f"a batch lands at most {MAX_BRANCHES} branches, not {len(branches)}")
    if not branches:
        raise ValueError("nothing to land")
    approval.require_single(approved, [name for name, _ in branches], base)
    bt = Batch(repo, conf, branches, full, yes, ensure, git_land, base, lg)
    bt.approved = approved
    with using_process_runner(run_process):
        return _land(bt, dry_run)


def _land(bt, dry_run):
    if dry_run:
        say(f"batch dry run: {', '.join(b.name for b in bt.branches)}")
        return plan_only(bt)
    reap()
    bt.save(stage=f"batch {bt.id}: {', '.join(b.name for b in bt.branches)}")
    try:
        return run_batch(bt)
    except BaseException as exc:
        bt.error = bt.error or f"{type(exc).__name__}: {exc}"
        bt.save(status="failed")
        raise


def run_batch(bt):
    main_sha = stack.fetch(bt.repo, branch=bt.base)
    moved = bt.approved and approval.drift(bt.approved, bt.branches[0], bt.base)
    if moved:
        bt.eject(bt.branches[0].name, moved)
    ready = [] if moved else prepare(bt, bt.branches)
    landable, base_sha = stack_and_test(bt, ready, main_sha) if ready else ([], main_sha)
    landed = queue_and_push(bt, landable, base_sha) if landable else []
    bt.main = approval.main_after(bt.approved, bt.repo, landed, bt.base)
    bt.landed = [{"branch": x["branch"], "sha": x["sha"]} for x in landed]
    if landed:
        for line in bt.timing.lines():
            say(line)
        landtime.record(bt.repo, [x["branch"] for x in landed], bt.timing)
        postland.tidy(bt, landed)
        postland.after(bt, landed)
    postland.normalise_requeued(bt)
    bt.save(status="done", stage=f"landed {len(landed)}, ejected {len(bt.ejected)}, requeued {len(bt.requeue)}")
    return bt.result()
