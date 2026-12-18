#!/usr/bin/env python3
"""Run receipts: immutable records of test runs that already happened. test-reporting.md is the contract.

One JSON file per run under `<git common dir>/test-history/receipts/`, beside worker-app's history, so every
worktree shares them and git never tracks them. Each write is a create of a unique file, so concurrent runs
cannot corrupt each other. Failure text never enters a record, only a hash of its first line, because a
message can hold private fixture data.
"""
import datetime as dt
import hashlib
import json
import os
import pathlib
import platform
import re
import subprocess
import uuid
import xml.etree.ElementTree as ElementTree

SCHEMA = 1
STORE = pathlib.PurePosixPath("test-history/receipts")
SIGNATURE_CHARS = 16  # hex digits of a failure signature: enough to group, too few to recover text
ASSERTION = re.compile(r"^\s*(AssertionError|AssertError|ERR_ASSERTION|expect\()|^\s*assert\b", re.IGNORECASE)
NODE_ASSERTION = re.compile(r"\bcause: AssertionError\b")  # node:test wraps every failure in ERR_TEST_FAILURE


class ReceiptError(Exception):
    """A record or a native report could not be read."""


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="microseconds")


def digest(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _git(root, *args, binary=False):
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)
    if done.returncode != 0:
        raise ReceiptError(f"git {' '.join(args)}: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout if binary else done.stdout.decode("utf-8", "replace")


def store_dir(root):
    common = pathlib.Path(_git(root, "rev-parse", "--git-common-dir").strip())
    return (common if common.is_absolute() else pathlib.Path(root) / common).resolve() / STORE


def tree_identity(root):
    """A digest of HEAD's tree plus every uncommitted change, untracked files included."""
    tree = _git(root, "rev-parse", "HEAD^{tree}").strip()
    diff = _git(root, "diff", "HEAD", "--binary", binary=True)
    extra = hashlib.sha256()
    for rel in sorted(p for p in _git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0") if p):
        path = pathlib.Path(root) / rel
        extra.update(rel.encode("utf-8"))
        if path.is_file():
            extra.update(path.read_bytes())
    return digest(tree.encode("ascii") + diff + extra.digest())


def head(root):
    return _git(root, "rev-parse", "HEAD").strip()


def branch(root):
    return _git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()


def environment():
    """Runtime identity with no raw environment values."""
    return {"os": platform.platform(), "python": platform.python_version()}


def _phase(tag, node, first):
    """Why a failure failed: `assertion` is the only one a TDD red may rest on."""
    said = (first, node.get("type") or "")
    if tag == "failure" and (any(ASSERTION.search(s) for s in said) or NODE_ASSERTION.search(node.text or "")):
        return "assertion"
    return "setup"


def _outcome(case):
    """(outcome, phase, first line of its message)."""
    for tag, outcome in (("error", "error"), ("failure", "failed")):
        node = case.find(tag)
        if node is not None:
            message = (node.get("message") or node.get("type") or node.text or "").strip().splitlines()
            first = message[0] if message else ""
            return outcome, _phase(tag, node, first), first
    if case.find("skipped") is not None:
        return "skipped", None, ""
    return "passed", None, ""


def parse_junit(path):
    """Every testcase in a JUnit file: id, outcome, phase, seconds, and a signature for a failure."""
    try:
        root = ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError) as exc:
        raise ReceiptError(f"{path}: {exc}") from exc
    tests = []
    for case in root.iter("testcase"):
        cls, name = case.get("classname") or "", case.get("name") or ""
        outcome, phase, first = _outcome(case)
        test = {"id": f"{cls}::{name}" if cls else name, "outcome": outcome, "seconds": float(case.get("time") or 0)}
        if phase:
            test["phase"] = phase
            test["signature"] = digest(first)[:SIGNATURE_CHARS]
        tests.append(test)
    return tests


def write(root, record, source_digest=None):
    """Store `record`; its run id. A `source_digest` names the imported report, so importing it again is a no-op."""
    run_id = f"import-{source_digest}" if source_digest else f"{now().replace(':', '')}-{uuid.uuid4().hex}"
    folder = store_dir(root)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{run_id}.json"
    body = json.dumps({"schema": SCHEMA, "run_id": run_id, "ended": now(), **record}, indent=1)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return run_id
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(body)
    return run_id


def read_all(root):
    """(records oldest first, problems): an unreadable or foreign record is reported, never counted as a run."""
    folder = store_dir(root)
    records, problems = [], []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            problems.append(f"{path.name}: unreadable ({exc})")
            continue
        if record.get("schema") != SCHEMA:
            problems.append(f"{path.name}: schema {record.get('schema')}, expected {SCHEMA}")
            continue
        records.append(record)
    return sorted(records, key=lambda r: r.get("ended", "")), problems


def prune(root, keep_days, now=None):
    """Delete records older than `keep_days`; how many went. An unreadable record stays, for the report."""
    cutoff = dt.datetime.fromisoformat(now) if now else dt.datetime.now(dt.timezone.utc)
    cutoff -= dt.timedelta(days=keep_days)
    removed = 0
    for record in read_all(root)[0]:
        if dt.datetime.fromisoformat(record["ended"]) < cutoff:
            (store_dir(root) / f"{record['run_id']}.json").unlink()
            if record.get("artifact"):
                pathlib.Path(record["artifact"]).unlink(missing_ok=True)
            removed += 1
    return removed
