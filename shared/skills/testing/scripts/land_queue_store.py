"""Git-backed storage for the shared landing queue."""
import json
import logging
import os
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from secrets import token_hex
from uuid import uuid4

from land_queue_core import OBJECT_ID, UTC_TIMESTAMP, AttemptResult, queue_key, validate_ticket
from process_tree import release_tree, spawn_owned, stop_tree


QUEUE_PREFIX = "refs/land-queue/"
STATE_PREFIX = QUEUE_PREFIX + "state/"
CLAIM_PREFIX = QUEUE_PREFIX + "claimed/"
HEAD_PREFIX = QUEUE_PREFIX + "head/"
RESULT_PREFIX = "refs/land-result/"
WORK_BRANCH_PREFIX = "t3/"
GIT_TIMEOUT = 60  # Bound each local operation or remote round trip.
CLAIM_NONCE_BYTES = 16  # Distinguish attempts from the same runner at the same timestamp.
QUEUE_IDENTITY = "Flowstate land queue"
QUEUE_EMAIL = "land-queue@flowstate.invalid"
LOG = logging.getLogger(__name__)


def _utc_now():
    return datetime.now(timezone.utc)


def _stamp(instant):
    return instant.isoformat().replace("+00:00", "Z")


def _destination(outcome):
    if outcome is AttemptResult.LOST_PUSH_RACE:
        raise ValueError("finish requires a terminal outcome")
    return "done" if outcome is AttemptResult.LANDED else "bounced"


def _skip(ref, exc):
    LOG.warning("Skipping malformed landing queue ref %s: %s", ref, exc)


class QueueStoreError(RuntimeError):
    """A Git operation could not complete."""


@dataclass(frozen=True)
class QueueEntry:
    ticket: dict
    oid: str


@dataclass(frozen=True)
class Claim:
    ticket: dict
    oid: str
    runner_id: str
    claimed_at: datetime


class LandQueueStore:
    """The pending ref is the queue entry. The state ref reserves its ID forever."""

    def __init__(self, repo, *, runner_id=None):
        self.repo = repo
        if runner_id is not None and (not isinstance(runner_id, str) or not runner_id.strip()):
            raise ValueError("runner_id must identify the runner")
        self.runner_id = uuid4().hex if runner_id is None else runner_id

    def _run(self, *args, data=None):
        env = dict(
            os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="", GCM_INTERACTIVE="never",
            GIT_SSH_COMMAND="ssh -o BatchMode=yes", GIT_NO_REPLACE_OBJECTS="1",
            GIT_AUTHOR_NAME=QUEUE_IDENTITY, GIT_AUTHOR_EMAIL=QUEUE_EMAIL,
            GIT_COMMITTER_NAME=QUEUE_IDENTITY, GIT_COMMITTER_EMAIL=QUEUE_EMAIL,
        )
        command = ["git", "-C", str(self.repo), "-c", "credential.interactive=false", *args]
        stdin = subprocess.DEVNULL if data is None else subprocess.PIPE
        try:
            child = spawn_owned(
                command, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            with child.process as process:
                try:
                    payload = None if data is None else data.encode("utf-8")
                    stdout, stderr = process.communicate(payload, timeout=GIT_TIMEOUT)
                except BaseException:
                    stop_tree(child)
                    raise
                release_tree(child)
                return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise QueueStoreError(f"git {args[0]} could not complete: {exc}") from exc

    @staticmethod
    def _checked(result):
        if result.returncode:
            details = (result.stdout + result.stderr).decode("utf-8", errors="replace").rstrip()
            raise QueueStoreError(f"Git failed:\n{details}")
        return result.stdout.decode("utf-8").strip()

    def _git(self, *args, data=None):
        return self._checked(self._run(*args, data=data))

    def _record(self, parent, payload):
        # The parent pins the reviewed commit and binds each record to its predecessor.
        tree = self._git("mktree", data="")
        return self._git("commit-tree", tree, "-p", parent, data=json.dumps(payload, sort_keys=True) + "\n")

    def _refs(self, pattern):
        output = self._git("ls-remote", "--refs", "origin", pattern)
        return {ref: oid for oid, ref in (line.split("\t", 1) for line in output.splitlines())}

    def _fetch_records(self, refs):
        oids = sorted(set(refs.values()))
        if oids:
            self._git(
                "fetch", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules", "--no-auto-maintenance",
                "--refmap=", "--stdin", "origin", data="\n".join(oids) + "\n",
            )

    def _read_record(self, oid):
        if not OBJECT_ID.fullmatch(oid):
            raise QueueStoreError(f"Invalid queue object ID: {oid}")
        try:
            return json.loads(self._git("show", "-s", "--format=%B", oid))
        except json.JSONDecodeError as exc:
            raise QueueStoreError(f"Invalid JSON in queue object {oid}") from exc

    def _read_ticket(self, ticket_id, oid):
        return self._validate_ticket_ref(ticket_id, self._read_record(oid))

    @staticmethod
    def _validate_ticket_ref(ticket_id, ticket):
        validate_ticket(ticket)
        if ticket["ticket_id"] != ticket_id:
            raise QueueStoreError(f"Ticket does not match its ref: {ticket_id}")
        return ticket

    def _read_claim(self, ticket_id, oid):
        record = self._read_record(oid)
        ticket = self._validate_ticket_ref(ticket_id, record["ticket"])
        runner_id, stamp = record["runner_id"], record["claimed_at"]
        if not isinstance(runner_id, str) or not runner_id.strip():
            raise ValueError("runner_id must identify the runner")
        if not isinstance(stamp, str) or not UTC_TIMESTAMP.fullmatch(stamp):
            raise ValueError("claimed_at must be a valid UTC timestamp")
        return Claim(ticket, oid, runner_id, datetime.fromisoformat(stamp))

    def _list_records(self, refs, read):
        try:
            self._fetch_records(refs)
        except QueueStoreError as exc:
            if "not our ref" not in str(exc) and "couldn't find remote ref" not in str(exc):
                raise
            # A ref can disappear between advertisement and fetch. Isolate that failure.
            for ref, oid in refs.items():
                try:
                    self._fetch_records({ref: oid})
                except QueueStoreError as error:
                    if "not our ref" not in str(error) and "couldn't find remote ref" not in str(error):
                        raise
                    _skip(ref, error)
                else:
                    yield from self._read_valid(ref, oid, read)
            return
        for ref, oid in refs.items():
            yield from self._read_valid(ref, oid, read)

    @staticmethod
    def _read_valid(ref, oid, read):
        try:
            yield read(ref, oid)
        except (QueueStoreError, ValueError, TypeError, KeyError) as exc:
            _skip(ref, exc)

    def _push(self, leases, *updates):
        options = [f"--force-with-lease={ref}:{old}" for ref, old in leases.items()]
        return self._run(
            "push", "--atomic", "--porcelain", "--no-follow-tags", "--recurse-submodules=no",
            *options, "origin", *updates,
        )

    @staticmethod
    def _updated(result, ref):
        for line in result.stdout.decode("utf-8", errors="replace").splitlines():
            flag, _, rest = line.partition("\t")
            mapping, separator, _ = rest.partition("\t")
            if separator and mapping.endswith(":" + ref):
                return flag in ("*", " ", "+")
        return False

    def _work_branch(self, branch):
        if not isinstance(branch, str) or not branch.startswith(WORK_BRANCH_PREFIX):
            raise ValueError("enqueue requires a t3/ work branch")
        branch_ref = f"refs/heads/{branch}"
        self._git("check-ref-format", branch_ref)
        default = self._git("ls-remote", "--symref", "origin", "HEAD")
        symref = next((line for line in default.splitlines() if line.startswith("ref: ")), "")
        default_ref, _, _ = symref.removeprefix("ref: ").partition("\t")
        if not default_ref.startswith("refs/heads/"):
            raise QueueStoreError("Cannot identify the origin default branch")
        if branch_ref == default_ref:
            raise ValueError("enqueue refuses the origin default branch")
        return branch_ref

    def _pending_head(self, head):
        ref = HEAD_PREFIX + head
        refs = self._refs(ref)
        if not refs:
            return None
        self._fetch_records(refs)
        oid = refs[ref]
        ticket = self._read_record(oid)
        validate_ticket(ticket)
        if ticket["head"] != head:
            raise QueueStoreError(f"Pending head does not match its ref: {ref}")
        return QueueEntry(ticket, oid)

    def enqueue(self, branch, ticket):
        """Publish the reviewed head to a feature branch and enqueue it in one push."""
        branch_ref = self._work_branch(branch)
        head = ticket.get("head")
        if not isinstance(head, str) or not OBJECT_ID.fullmatch(head):
            raise ValueError("head must be a full lowercase object ID")
        pending = self._pending_head(head)
        if pending is not None:
            return pending
        ticket_id = uuid4().hex
        record = dict(ticket, ticket_id=ticket_id, created_at=_stamp(_utc_now()))
        validate_ticket(record)
        pending_ref = QUEUE_PREFIX + ticket_id
        state_ref = STATE_PREFIX + ticket_id
        head_ref = HEAD_PREFIX + head
        oid = self._record(head, record)
        try:
            result = self._push(
                {pending_ref: "", state_ref: "", head_ref: ""},
                f"{head}:{branch_ref}", f"{oid}:{pending_ref}", f"{oid}:{head_ref}", f"{oid}:{state_ref}",
            )
            self._checked(result)
            if self._updated(result, state_ref):
                return QueueEntry(record, oid)
        except QueueStoreError:
            pending = self._pending_head(head)
            if pending is not None:
                return pending
            if state_ref not in self._refs(state_ref):
                raise
        if state_ref in self._refs(state_ref):
            raise QueueStoreError(f"Ticket ID {ticket_id} was already issued")
        raise QueueStoreError(f"Git reported no enqueue update for ticket {ticket_id}")

    def list_pending(self):
        """Read and sort a snapshot of the pending tickets on origin."""
        refs = {
            ref: oid for ref, oid in self._refs(QUEUE_PREFIX + "*").items()
            if not ref.startswith((STATE_PREFIX, CLAIM_PREFIX, HEAD_PREFIX))
        }
        def read(ref, oid):
            return QueueEntry(self._read_ticket(ref.removeprefix(QUEUE_PREFIX), oid), oid)

        entries = self._list_records(refs, read)
        return sorted(entries, key=lambda entry: queue_key(entry.ticket))

    def list_claimed(self):
        """Return active claims in claim-time order, oldest first."""
        refs = self._refs(CLAIM_PREFIX + "*")
        claims = self._list_records(refs, lambda ref, oid: self._read_claim(ref.removeprefix(CLAIM_PREFIX), oid))
        return sorted(claims, key=lambda claim: (claim.claimed_at, queue_key(claim.ticket)))

    def claim(self, entry):
        """Return a claim if this runner won the compare-and-swap, or None if it lost."""
        ticket_id = entry.ticket["ticket_id"]
        pending_ref = QUEUE_PREFIX + ticket_id
        try:
            ticket = self._read_ticket(ticket_id, entry.oid)
        except (QueueStoreError, ValueError) as exc:
            _skip(pending_ref, exc)
            return None
        # The head ref stays until finish, so the same head cannot be enqueued again while it is claimed.
        head_ref = HEAD_PREFIX + ticket["head"]
        leases = {pending_ref: entry.oid, head_ref: entry.oid, CLAIM_PREFIX + ticket_id: ""}
        return self._take_claim(ticket, entry.oid, _utc_now(), leases, f":{pending_ref}")

    def reclaim(self, stale_after):
        """Take one expired claim. The previous claim token can no longer finish it."""
        if not isinstance(stale_after, timedelta) or stale_after <= timedelta():
            raise ValueError("stale_after must be a positive timedelta")
        now = _utc_now()
        for claim in self.list_claimed():
            if now - claim.claimed_at < stale_after:
                break
            claimed_ref = CLAIM_PREFIX + claim.ticket["ticket_id"]
            replacement = self._take_claim(claim.ticket, claim.oid, now, {claimed_ref: claim.oid})
            if replacement is not None:
                return replacement
        return None

    def _take_claim(self, ticket, previous, now, leases, *updates):
        ticket_id = ticket["ticket_id"]
        state_ref = STATE_PREFIX + ticket_id
        claim_ref = CLAIM_PREFIX + ticket_id
        oid = self._record(previous, {
            "ticket": ticket, "runner_id": self.runner_id, "claimed_at": _stamp(now),
            "nonce": token_hex(CLAIM_NONCE_BYTES),
        })
        claim = Claim(ticket, oid, self.runner_id, now)
        try:
            result = self._push({**leases, state_ref: previous}, *updates, f"{oid}:{claim_ref}", f"{oid}:{state_ref}")
            self._checked(result)
            if self._updated(result, state_ref):
                return claim
        except QueueStoreError as exc:
            failure = exc
        else:
            failure = QueueStoreError(f"Git reported no claim update for ticket {ticket_id}")
        current = self._refs(state_ref).get(state_ref)
        if current == oid:
            return claim
        if current != previous:
            return None
        for ref, expected in leases.items():
            if self._refs(ref).get(ref, "") != expected:
                _skip(ref, failure)
                return None
        raise failure

    def _head_release(self, ticket, claim_oid):
        """Lease and delete the head ref when it still holds this claim's ticket, which the claim descends from."""
        head_ref = HEAD_PREFIX + ticket["head"]
        current = self._refs(head_ref).get(head_ref)
        if current is None or self._run("merge-base", "--is-ancestor", current, claim_oid).returncode:
            return {}, ()
        return {head_ref: current}, (f":{head_ref}",)

    def finish(self, claim, outcome, timeout=None):
        """Publish a terminal result and replace the claim in the permanent state ref.

        `timeout` is the land timeout's cleanup record (kept worktree and branch, stopped PIDs, survivors)."""
        if not isinstance(claim, Claim):
            raise TypeError("finish requires a claim")
        ticket_id = claim.ticket["ticket_id"]
        persisted = self._read_claim(ticket_id, claim.oid)
        if persisted.runner_id != self.runner_id:
            raise QueueStoreError("Cannot finish another runner's claim")
        outcome = AttemptResult(outcome)
        result_ref = f"{RESULT_PREFIX}{_destination(outcome)}/{ticket_id}"
        state_ref = STATE_PREFIX + ticket_id
        claim_ref = CLAIM_PREFIX + ticket_id
        record = {"ticket": persisted.ticket, "outcome": outcome.value}
        if timeout is not None:
            record["timeout"] = timeout
        oid = self._record(claim.oid, record)
        leases, release = self._head_release(persisted.ticket, claim.oid)
        try:
            self._checked(self._push(
                {state_ref: claim.oid, claim_ref: claim.oid, result_ref: "", **leases},
                f":{claim_ref}", f"{oid}:{state_ref}", f"{oid}:{result_ref}", *release,
            ))
        except QueueStoreError:
            refs = self._refs(result_ref)
            if not refs:
                raise
            self._fetch_records(refs)
            result_oid = refs[result_ref]
            if self._git("rev-parse", result_oid + "^") != claim.oid or self._read_record(result_oid) != record:
                raise

    def list_results(self):
        """Read terminal records on origin in ticket order."""
        def read(ref, oid):
            record = self._read_record(oid)
            validate_ticket(record["ticket"])
            outcome = AttemptResult(record["outcome"])
            if ref != f"{RESULT_PREFIX}{_destination(outcome)}/{record['ticket']['ticket_id']}":
                raise QueueStoreError(f"Result does not match its ref: {ref}")
            return record

        records = self._list_records(self._refs(RESULT_PREFIX + "*"), read)
        return sorted(records, key=lambda record: queue_key(record["ticket"]))
