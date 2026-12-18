"""Read checkpoint evidence and claim or reconcile a host dispatch."""
import json
from pathlib import Path
from uuid import uuid4

from . import ledger_io
from .aliases import canon
from .conductor_registry import live_scope, session_tokens
from .resume_claim import claim
from .resume_state import (
    ACCEPTED, AWAITING_AUTHORIZATION, GRANTED, PARKED, PENDING, RECONCILE, candidate_for, checkpoint_valid,
    current_record, find_item, owner_status, preview_status, record_for,
)


def open_store(directory, *, lookup_owners=None):
    """Open the same ledger as the CLI, with an optional item-scoped host lookup."""
    return ResumeStore(Path(directory), lookup_owners)


def print_status(directory, repo=None):
    print(json.dumps({"items": open_store(directory).status(repo)}, ensure_ascii=False))


def result(decision, record=None):
    response = {"decision": decision}
    if record and "dispatch_id" in record:
        response["dispatch_id"] = record["dispatch_id"]
    return response


def status_row(item, record, lookup):
    preview = preview_status(record)
    classification = owner_status(item, lookup) if preview == "missing" else preview
    state = record["state"]
    if classification == "finished" and state == PENDING:
        state = "none"
    return {"id": item["id"], "checkpoint": record["checkpoint"], "classification": classification,
            "resume_state": state, "stop_observed": record["stop_observed"]}


class ResumeStore:
    def __init__(self, directory, lookup_owners):
        self.directory = directory
        self.path = ledger_io.ledger_path(directory)
        self.lookup_owners = lookup_owners

    def status(self, repo=None):
        data = ledger_io.load(self.path)
        repo = canon(data, repo) if repo else None
        return [status_row(item, record, self.lookup_owners) for item in data["items"]
                if (repo is None or item["repo"] == repo) and (record := current_record(item))]

    def read(self, item_id, checkpoint):
        item = find_item(ledger_io.load(self.path), item_id)
        return record_for(item, checkpoint)

    def pending(self, item_id):
        item = find_item(ledger_io.load(self.path), item_id)
        record = current_record(item)
        return candidate_for(record) if record and record["state"] == PENDING else None

    def observe_stop(self, scope, session=None):
        """Record a Stop only for this registered conductor's running checkpoints."""
        with ledger_io.locked(self.directory):
            data = ledger_io.load(self.path)
            scope = canon(data, scope) if scope else live_scope(data, session)
            session = session or f"conductor-{scope}"
            if session not in session_tokens(data["conductors"].get(scope)):
                return
            changed = False
            for item in data["items"]:
                if (item["repo"], item["owner"], item["state"]) != (scope, session, "running"):
                    continue
                record = current_record(item)
                if record and record["state"] == PENDING and not record["stop_observed"]:
                    record["stop_observed"] = changed = True
            if changed:
                ledger_io.save(data, self.path)

    def dispatch(self, event, *, send, before_send=None):
        """Send once for a pending checkpoint. Acknowledgment must echo its dispatch ID."""
        item_id, checkpoint = event["item_id"], event["checkpoint"]
        record = self.read(item_id, checkpoint)
        if record is None or record["state"] == PARKED:
            return result("denied")
        with claim(self.directory, item_id, checkpoint) as acquired:
            if not acquired:
                return result("already-claimed")
            if before_send and record["state"] == PENDING:
                before_send()
            response = self._prepare(event)
            if response["decision"] != "send":
                return response
            request = {"item_id": item_id, "checkpoint": checkpoint, "scope": event["scope"],
                       "owner": event["owner"], "expected_preview": event["expected_preview"],
                       "dispatch_id": response["dispatch_id"]}
            if send(request) != request["dispatch_id"]:
                return result(RECONCILE, request)
            return self._accept(item_id, checkpoint, request["dispatch_id"])

    def _prepare(self, event):
        """Commit send intent after checking current ledger and host evidence."""
        item_id, checkpoint = event["item_id"], event["checkpoint"]
        snapshot_data = ledger_io.load(self.path)
        snapshot = find_item(snapshot_data, item_id)
        snapshot_record = record_for(snapshot, checkpoint)
        lookup = "unverified"
        if (snapshot_record and snapshot_record["state"] == PENDING
                and snapshot_record.get("resume_authorization") == GRANTED
                and checkpoint_valid(snapshot_data, snapshot, snapshot_record)
                and preview_status(snapshot_record) == "missing"):
            lookup = owner_status(snapshot, self.lookup_owners)
        with ledger_io.locked(self.directory):
            data = ledger_io.load(self.path)
            item = find_item(data, item_id)
            record = record_for(item, checkpoint)
            if record is None or record["state"] == PARKED:
                return result("denied")
            if record["state"] != PENDING:
                return result(record["state"], record)
            preview = preview_status(record)
            eligible = checkpoint_valid(data, item, record) and preview != "finished"
            authorization = record.get("resume_authorization")
            if not eligible or authorization != GRANTED:
                record["state"] = PARKED
                if eligible and authorization is None:
                    record["park_reason"] = AWAITING_AUTHORIZATION
                ledger_io.save(data, self.path)
                return result("denied")
            if event != candidate_for(record) or lookup != "stalled" or preview != "missing":
                return result("denied")
            if (snapshot["repo"], snapshot["owner"]) != (item["repo"], item["owner"]):
                return result("denied")
            record.update(state=RECONCILE, dispatch_id=uuid4().hex)
            ledger_io.save(data, self.path)
            return result("send", record)

    def reconcile(self, item_id, checkpoint, *, receipt):
        """Confirm an interrupted send from its receipt, leaving an unknown outcome intact."""
        record = self.read(item_id, checkpoint)
        if not record or record["state"] not in (RECONCILE, ACCEPTED):
            return result("denied")
        if record["state"] == ACCEPTED:
            return result(ACCEPTED, record)
        with claim(self.directory, item_id, checkpoint) as acquired:
            if not acquired:
                return result("already-claimed")
            record = self.read(item_id, checkpoint)
            if not record:
                return result("denied")
            if record["state"] == ACCEPTED:
                return result(ACCEPTED, record)
            dispatch_id = record["dispatch_id"]
            evidence = receipt(dispatch_id)
            if isinstance(evidence, dict) and evidence.get("dispatch_id") == dispatch_id:
                return self._accept(item_id, checkpoint, dispatch_id)
            return result(RECONCILE, record)

    def _accept(self, item_id, checkpoint, dispatch_id):
        with ledger_io.locked(self.directory):
            data = ledger_io.load(self.path)
            record = record_for(find_item(data, item_id), checkpoint)
            if not record or record.get("dispatch_id") != dispatch_id:
                return result("denied")
            if record["state"] == RECONCILE:
                record["state"] = ACCEPTED
                ledger_io.save(data, self.path)
            return result(record["state"], record)
