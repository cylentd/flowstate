"""Integration tests for the landing queue's transactions on a bare origin."""
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
from uuid import UUID

import pytest

import land_queue_store as store
from land_queue_core import AttemptResult

pytestmark = pytest.mark.usefixtures("minimal_environ")  # No test here may see the real environment.

WINDOWS_ENV = ("SYSTEMROOT", "COMSPEC", "PATHEXT")  # Windows Python and Git cannot start without these.


@pytest.fixture(scope="module")
def minimal_environ(tmp_path_factory):
    """Replace the process environment with a built one for a whole module, so no subprocess, assertion or
    traceback ever holds the real environment. Yields the built mapping. Never print the real one."""
    git = shutil.which("git")
    built = {"PATH": os.pathsep.join(filter(None, [git and str(Path(git).parent), os.defpath])),
             "HOME": str(tmp_path_factory.mktemp("home"))}
    built.update({name: os.environ[name] for name in ("TMPDIR", *WINDOWS_ENV) if name in os.environ})
    with pytest.MonkeyPatch.context() as patch:
        for name in list(os.environ):
            patch.delenv(name)
        for name, value in built.items():
            patch.setenv(name, value)
        yield dict(built)


@pytest.fixture(scope="module")
def isolated_git(minimal_environ):
    env = {
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_AUTHOR_DATE": "2026-12-16T00:00:00Z",
        "GIT_COMMITTER_DATE": "2026-12-16T00:00:00Z",
    }
    with pytest.MonkeyPatch.context() as patch:
        for name, value in env.items():
            patch.setenv(name, value)
        yield


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, timeout=20,
    ).stdout.strip()


@pytest.fixture(scope="module")
def seed(tmp_path_factory, isolated_git):
    root = tmp_path_factory.mktemp("queue-seed")
    builder, observer = root / "builder", root / "observer"
    git(root, "init", "--bare", "--initial-branch=main", "origin.git")
    git(root, "init", str(builder))
    git(builder, "remote", "add", "origin", "../origin.git")
    git(builder, "commit", "--allow-empty", "-m", "Base")
    git(builder, "push", "origin", "HEAD:refs/heads/main")
    git(builder, "commit", "--allow-empty", "-m", "Reviewed change")
    git(root, "init", str(observer))
    git(observer, "remote", "add", "origin", "../origin.git")
    return root


@pytest.fixture
def repos(tmp_path, seed):
    shutil.copytree(seed, tmp_path, dirs_exist_ok=True)
    return tmp_path / "origin.git", tmp_path / "builder", tmp_path / "observer"


@pytest.fixture
def ticket(repos):
    _, builder, _ = repos
    patch_id = "a" * 40
    return {
        "version": 1, "ticket_id": "client", "created_at": "1900-01-01T00:00:00Z", "lead": "lead",
        "head": git(builder, "rev-parse", "HEAD"), "base": git(builder, "rev-parse", "HEAD^"),
        "patch_id": patch_id, "diff_sha256": "e" * 64, "scope": "demo-app",
        "builder_attempt": "1764-u4-f", "review_attempt": "1764-u4-r", "builder_provider": "claude",
        "verdict": {"verdict": "pass", "provider": "codex", "patch_id": patch_id, "by": "reviewer"},
    }


def test_enqueue_orders_using_store_time_and_assigns_ids(repos, ticket, monkeypatch):
    origin, builder, observer = repos
    times = iter(datetime(2026, 12, 16, minute=minute, tzinfo=timezone.utc) for minute in (0, 1))
    monkeypatch.setattr(store, "_utc_now", lambda: next(times))
    queue = store.LandQueueStore(builder)

    queue.enqueue("t3/feature", dict(ticket, head=ticket["base"], lead="first", created_at="2099-01-01T00:00:00Z"))
    queue.enqueue("t3/feature", dict(ticket, lead="second"))
    listed = [entry.ticket for entry in store.LandQueueStore(observer).list_pending()]

    assert [item["lead"] for item in listed] == ["first", "second"]
    assert [item["created_at"] for item in listed] == ["2026-12-16T00:00:00Z", "2026-12-16T00:01:00Z"]
    assert len({item["ticket_id"] for item in listed} - {"client"}) == 2
    assert git(origin, "rev-parse", "refs/heads/t3/feature") == ticket["head"]


def test_branch_rewind_rejects_the_entire_enqueue(repos, ticket):
    origin, builder, observer = repos
    git(builder, "push", "origin", "HEAD:refs/heads/t3/feature")
    older = dict(ticket, head=ticket["base"])

    with pytest.raises(store.QueueStoreError, match="non-fast-forward"):
        store.LandQueueStore(builder).enqueue("t3/feature", older)

    assert git(origin, "rev-parse", "refs/heads/t3/feature") == ticket["head"]
    assert store.LandQueueStore(observer).list_pending() == []


def test_runners_race_for_one_claim(repos, ticket, monkeypatch):
    _, builder, observer = repos
    queues = [store.LandQueueStore(builder, runner_id="first"), store.LandQueueStore(observer, runner_id="second")]
    entry = queues[0].enqueue("t3/feature", ticket)
    updates = synchronize_pushes(monkeypatch)
    queues[1].list_pending()

    with ThreadPoolExecutor(max_workers=2) as runners:
        claims = list(runners.map(lambda queue: queue.claim(entry), queues))

    assert len(set(updates)) == 2
    assert sorted(result is not None for result in claims) == [False, True]
    assert queues[0].list_pending() == []


@pytest.mark.parametrize(("outcome", "destination"), [
    (AttemptResult.LANDED, "done"), (AttemptResult.CONFLICT, "bounced"),
])
def test_finish_publishes_terminal_result(repos, ticket, outcome, destination):
    origin, builder, observer = repos
    queue = store.LandQueueStore(builder)
    entry = queue.enqueue("t3/feature", ticket)
    claim = queue.claim(entry)

    queue.finish(claim, outcome)

    reference = f"refs/land-result/{destination}/{entry.ticket['ticket_id']}"
    assert git(origin, "cat-file", "-t", reference) == "commit"
    assert store.LandQueueStore(observer).list_results() == [{"ticket": entry.ticket, "outcome": outcome.value}]
    assert queue.claim(entry) is None


def test_finish_records_the_timeout_cleanup_in_the_result(repos, ticket):
    _, builder, observer = repos
    queue = store.LandQueueStore(builder)
    claim = queue.claim(queue.enqueue("t3/feature", ticket))
    cleanup = {"worktree": "/runner-land-queue/t", "branch": "land-queue/t", "stopped": [41],
               "survivors": [{"pid": 42, "reason": "owner unproven"}]}

    queue.finish(claim, AttemptResult.OUTCOME_UNKNOWN, cleanup)

    result, = store.LandQueueStore(observer).list_results()
    assert result == {"ticket": claim.ticket, "outcome": "outcome_unknown", "timeout": cleanup}


def test_ticket_id_cannot_be_reused_after_finish(repos, ticket, monkeypatch):
    _, builder, _ = repos
    fixed = datetime(2026, 12, 16, tzinfo=timezone.utc)
    monkeypatch.setattr(store, "uuid4", lambda: UUID(int=1))
    monkeypatch.setattr(store, "_utc_now", lambda: fixed)
    queue = store.LandQueueStore(builder)
    entry = queue.enqueue("t3/feature", ticket)
    queue.finish(queue.claim(entry), AttemptResult.LANDED)

    with pytest.raises(store.QueueStoreError, match="already issued"):
        queue.enqueue("t3/feature", ticket)

    assert queue.list_pending() == []


def test_claim_and_finish_use_the_persisted_ticket(repos, ticket):
    _, builder, _ = repos
    queue = store.LandQueueStore(builder)
    entry = queue.enqueue("t3/feature", ticket)
    entry.ticket["lead"] = "edited after enqueue"

    claim = queue.claim(entry)
    observed_lead = claim.ticket["lead"]
    claim.ticket["lead"] = "edited after claim"
    queue.finish(claim, AttemptResult.LANDED)

    assert (observed_lead, queue.list_results()[0]["ticket"]["lead"]) == ("lead", "lead")


def synchronize_pushes(monkeypatch):
    gate = Barrier(2)
    updates_seen = []
    push = store.LandQueueStore._push

    def concurrent_push(queue, leases, *updates):
        if not gate.broken and len(updates_seen) < 2:
            updates_seen.append(updates[-1].split(":", 1)[0])
            gate.wait(timeout=20)
        return push(queue, leases, *updates)

    monkeypatch.setattr(store.LandQueueStore, "_push", concurrent_push)
    return updates_seen


@pytest.mark.parametrize("branch", ["main", "feature", "t3/default"])
def test_enqueue_refuses_nonwork_and_default_branches(repos, ticket, branch):
    origin, builder, _ = repos
    git(builder, "push", "origin", "HEAD^:refs/heads/t3/default")
    git(origin, "symbolic-ref", "HEAD", "refs/heads/t3/default")

    with pytest.raises(ValueError, match="work branch|default branch"):
        store.LandQueueStore(builder).enqueue(branch, ticket)

    assert git(origin, "rev-parse", "HEAD") == ticket["base"]


@pytest.mark.parametrize("branch", [
    "t3/x:refs/heads/main", "t3/../main", "t3/x^", "t3/x main", "t3/x\nrefs/heads/main", "t3/+x:main",
])
def test_enqueue_refuses_refspec_trick_branch_names(repos, ticket, branch):
    origin, builder, observer = repos

    with pytest.raises((ValueError, store.QueueStoreError)):
        store.LandQueueStore(builder).enqueue(branch, ticket)

    assert git(origin, "rev-parse", "refs/heads/main") == ticket["base"]
    assert store.LandQueueStore(observer).list_pending() == []


def test_malformed_claimed_and_result_refs_are_skipped_and_reported(repos, ticket, caplog):
    origin, builder, _ = repos
    queue = store.LandQueueStore(builder)
    claim = queue.claim(queue.enqueue("t3/feature", ticket))
    finished = queue.claim(queue.enqueue("t3/other", dict(ticket, head=ticket["base"])))
    queue.finish(finished, AttemptResult.LANDED)
    git(origin, "update-ref", "refs/land-queue/claimed/junk", ticket["head"])
    git(origin, "update-ref", "refs/land-result/done/junk", ticket["head"])

    assert queue.list_claimed() == [claim]
    assert queue.list_results() == [{"ticket": finished.ticket, "outcome": "landed"}]
    assert "refs/land-queue/claimed/junk" in caplog.text
    assert "refs/land-result/done/junk" in caplog.text


def test_concurrent_enqueue_of_same_head_returns_same_pending_ticket(repos, ticket, monkeypatch):
    _, builder, observer = repos
    queues = [store.LandQueueStore(builder), store.LandQueueStore(observer)]
    git(builder, "push", "origin", "HEAD:refs/heads/t3/feature")
    git(observer, "fetch", "origin", "refs/heads/t3/feature")
    synchronize_pushes(monkeypatch)

    with ThreadPoolExecutor(max_workers=2) as runners:
        entries = list(runners.map(lambda queue: queue.enqueue("t3/feature", ticket), queues))

    assert entries == queues[0].list_pending() * 2
    assert len(queues[0].list_pending()) == 1


def test_enqueue_of_a_claimed_head_returns_the_claimed_ticket(repos, ticket):
    origin, builder, _ = repos
    queue = store.LandQueueStore(builder)
    entry = queue.enqueue("t3/feature", ticket)
    queue.claim(entry)

    again = queue.enqueue("t3/feature", ticket)

    assert again.ticket["ticket_id"] == entry.ticket["ticket_id"]
    assert queue.list_pending() == []
    assert git(origin, "for-each-ref", "--format=%(refname)", "refs/land-queue/state/").splitlines() == [
        f"refs/land-queue/state/{entry.ticket['ticket_id']}"]


def test_finished_head_can_be_enqueued_again(repos, ticket):
    _, builder, _ = repos
    queue = store.LandQueueStore(builder)
    entry = queue.enqueue("t3/feature", ticket)
    queue.finish(queue.claim(entry), AttemptResult.GATE_FAILURE)

    again = queue.enqueue("t3/feature", ticket)

    assert again.ticket["ticket_id"] != entry.ticket["ticket_id"]
    assert queue.list_pending() == [again]


def test_reclaim_only_transfers_stale_claim_and_revokes_old_owner(repos, ticket, monkeypatch):
    _, builder, _ = repos
    first = store.LandQueueStore(builder, runner_id="first")
    second = store.LandQueueStore(builder, runner_id="second")
    now = datetime(2026, 12, 16, tzinfo=timezone.utc)
    monkeypatch.setattr(store, "_utc_now", lambda: now)
    claim = first.claim(first.enqueue("t3/feature", ticket))
    assert second.list_claimed() == [claim]
    assert second.reclaim(timedelta(minutes=5)) is None
    now += timedelta(minutes=6)
    reclaimed = second.reclaim(timedelta(minutes=5))
    assert (reclaimed.runner_id, reclaimed.claimed_at, second.list_claimed()) == ("second", now, [reclaimed])
    with pytest.raises(store.QueueStoreError, match="stale info"):
        first.finish(claim, AttemptResult.LANDED)
    second.finish(reclaimed, AttemptResult.LANDED)


def test_claim_recovers_its_own_commit_after_lost_push_reply(repos, ticket, monkeypatch):
    _, builder, _ = repos
    queue = store.LandQueueStore(builder)
    entry = queue.enqueue("t3/feature", ticket)
    push = queue._push

    def lose_reply(*args):
        queue._checked(push(*args))
        raise store.QueueStoreError("reply lost")

    monkeypatch.setattr(queue, "_push", lose_reply)
    claim = queue.claim(entry)

    assert queue.list_claimed() == [claim]
    assert claim.ticket == entry.ticket


def test_malformed_pending_ref_is_reported_without_hiding_good_ticket(repos, ticket, caplog):
    origin, builder, _ = repos
    queue = store.LandQueueStore(builder)
    entry = queue.enqueue("t3/feature", ticket)
    git(origin, "update-ref", "refs/land-queue/bad.name", ticket["head"])

    assert queue.list_pending() == [entry]
    assert queue.claim(entry).ticket == entry.ticket
    assert "refs/land-queue/bad.name" in caplog.text


def test_finish_twice_yields_one_result_and_rejects_conflicting_finish(repos, ticket):
    _, builder, _ = repos
    queue = store.LandQueueStore(builder)
    claim = queue.claim(queue.enqueue("t3/feature", ticket))

    queue.finish(claim, AttemptResult.CONFLICT)
    queue.finish(claim, AttemptResult.CONFLICT)

    with pytest.raises(store.QueueStoreError, match="stale info"):
        queue.finish(claim, AttemptResult.GATE_FAILURE)
    assert queue.list_results() == [{"ticket": claim.ticket, "outcome": "conflict"}]
    assert queue.list_claimed() == []


def test_listed_claim_cannot_be_finished_by_another_runner(repos, ticket):
    _, builder, _ = repos
    owner = store.LandQueueStore(builder, runner_id="owner")
    observer = store.LandQueueStore(builder, runner_id="observer")
    claim = owner.claim(owner.enqueue("t3/feature", ticket))
    listed, = observer.list_claimed()

    with pytest.raises(store.QueueStoreError, match="another runner's claim"):
        observer.finish(listed, AttemptResult.LANDED)

    assert owner.list_claimed() == [claim]
