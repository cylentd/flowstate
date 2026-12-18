"""One-at-a-time jobs with a latest-only pending sha (SPEC 8, 13): the after-land run's lock, generalised.

State is `tests/coalesce/<repo id>/<name>/` under the loadgate home: `running.json` (pid, sha, started, since),
`pending.json` (the one sha to run next) and a `.lock` around every read-modify-write. A running record whose
process is gone, or whose pid now belongs to a newer process, is a dead runner and is replaced.

    submit(repo, "postland", sha, work=run_suite)   # "run" (work ran, each pending sha after it) or "pending"
"""
import os
import re
import time

from loadgate import procs, state

RUNNING, PENDING = "running.json", "pending.json"


def decide(running, alive):
    """"run" when no run lives (no record, or its process is gone), else "pending"."""
    return "pending" if running and alive(running) else "run"


def next_sha(pending, done):
    """The sha to run after `done`: the pending one, unless there is none or it is the one just run."""
    return pending if pending and pending != done else None


def job_dir(repo, name):
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(name)).strip("-.") or "job"
    d = state.home() / "tests" / "coalesce" / state.repo_id(repo) / safe
    d.mkdir(parents=True, exist_ok=True)
    return d


def _alive(record):
    return isinstance(record, dict) and procs.alive(record.get("pid"), record.get("started"))


def _write_running(d, sha, pid):
    state.atomic_write(d / RUNNING, {"pid": pid, "sha": sha, "started": procs.created(pid), "since": time.time()})


def _unlink(d, *names):
    for n in names:
        (d / n).unlink(missing_ok=True)


def submit(repo, name, sha, work=None, pid=None, lock_wait=state.LOCK_WAIT_S):
    """"pending" when a live run holds the job (`sha` is recorded as the one to run next, replacing any
    earlier pending sha); else "run": this process now holds it. With `work`, a "run" calls work(sha), then
    work on each pending sha the run left behind (the latest only), and frees the job; a crash clears it.
    TimeoutError when the lock stays busy: nothing was recorded."""
    d, pid = job_dir(repo, name), pid or os.getpid()
    with state.lock(d, wait=lock_wait):
        running = state.read_json(d / RUNNING)
        if decide(running, _alive) == "pending":
            state.atomic_write(d / PENDING, {"sha": sha})
            return "pending"
        _unlink(d, PENDING)    # a dead runner's pending sha is older than this one
        _write_running(d, sha, pid)
    if work:
        _loop(repo, name, sha, work, pid, lock_wait)
    return "run"


def _loop(repo, name, sha, work, pid, lock_wait):
    try:
        while sha:
            work(sha)
            sha = advance(repo, name, sha, pid=pid, lock_wait=lock_wait)
    except BaseException:
        clear(repo, name, lock_wait=lock_wait)
        raise


def advance(repo, name, done, pid=None, lock_wait=state.LOCK_WAIT_S):
    """After a run on `done`: the pending sha to run next (it becomes the running one, the pending record
    cleared), or None and the job freed."""
    d = job_dir(repo, name)
    with state.lock(d, wait=lock_wait):
        pending = (state.read_json(d / PENDING) or {}).get("sha")
        _unlink(d, PENDING)
        nxt = next_sha(pending, done)
        if nxt:
            _write_running(d, nxt, pid or os.getpid())
        else:
            _unlink(d, RUNNING)
        return nxt


def clear(repo, name, lock_wait=state.LOCK_WAIT_S):
    """Delete the running and pending records, under the lock when it can be had and without it when it stays busy."""
    d = job_dir(repo, name)
    try:
        with state.lock(d, wait=lock_wait):
            _unlink(d, RUNNING, PENDING)
    except TimeoutError:
        _unlink(d, RUNNING, PENDING)
