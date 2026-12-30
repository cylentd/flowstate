"""`worker-hosts --placements N`: where the latest recorded attempts actually ran."""
import json
from argparse import Namespace
from pathlib import Path

import pytest
from test_worker_fleet import run_cli, write_config

from flowstate_core import remote_attempt_ledger, remote_cloud
from flowstate_core.attempt_receipts import now
from flowstate_core.worker_fleet import placement_report

ZERO = {"assigned": 0, "delivered": 0, "accepted": 0}


HEAD = "a" * 40
SECRETS = ("env-", "private", "claude/", "cloud-accepted", HEAD)


def stamp(minute: int) -> str:
    return f"2026-01-01T10:{minute:02d}:00Z"


def attempt(minute: int, *, host=None, delivered=False, outcome="open", **extra):
    """One synthetic local ledger row in the shape the attempt writers record."""
    row = {"task": "private-task", "stage": "build", "kind": "build", "observed": None,
           "outcome": outcome, "started": stamp(minute), "expected": {"tree": "/private/tree"}}
    if host:
        row.update(host=host, routing_verification={"host": host})
    if delivered:
        row.update(observed={"tree": "/private/tree"}, report="private report", delivered=stamp(minute))
    if outcome != "open":
        row["closed"] = stamp(minute)
    return row | extra


def assignment(name: str, env: str) -> dict:
    return dict(version=1, attempt=name, scope="/private/scope", repo_roots=["b" * 40], revision="c" * 40,
                environment=env, correlation="d" * 32, expires="2026-01-02T10:00:00Z")


def remote_row(name: str, minute: int, env: str, *, cloud_run=False, delivered=False, outcome="open"):
    row = attempt(minute, outcome=outcome)
    row["remote"] = {"assignment": assignment(name, env), "requester": "private-lead"}
    if cloud_run:
        row["remote"]["cloud"] = {"branch": f"claude/{name}", "created": stamp(minute)}
    if delivered:  # attempt-remote-import (a linked host), or cloud-record with no thread and no checkout
        tree, thread = ("", "") if env == "cloud" else ("/private/tree", "mcp:launch:private")
        observed = dict(scope="/private/scope", revision="c" * 40, tree=tree, environment=env, thread=thread)
        row.update(observed=observed, report="private report", delivered=stamp(minute), delivered_thread=thread)
        row["remote"]["head"] = HEAD
    return row


ATTEMPTS = {
    "old-pc": attempt(0, host="env-pc", delivered=True, outcome="accepted"),
    "pc-rejected": attempt(1, host="env-pc", delivered=True, outcome="rejected"),
    "pc-accepted": attempt(2, host="env-pc", delivered=True, outcome="accepted"),
    "linked-reserved": remote_row("linked-reserved", 3, "env-mac"),
    "linked-delivered": remote_row("linked-delivered", 4, "env-mac", delivered=True),
    "cloud-reserved": remote_row("cloud-reserved", 5, "cloud"),
    "cloud-created": remote_row("cloud-created", 6, "cloud", cloud_run=True),
    "cloud-accepted": remote_row("cloud-accepted", 7, "cloud", cloud_run=True, delivered=True, outcome="accepted"),
    "cloud-unproven": remote_row("cloud-unproven", 8, "cloud", outcome="accepted"),
    "no-evidence": attempt(9, delivered=True, outcome="accepted"),
    "unknown-host": remote_row("unknown-host", 10, "env-gone"),
    "nameless": remote_row("nameless", 11, "env-nameless"),
    "undated": attempt(12, host="env-pc", started="not a time"),
}


@pytest.fixture
def home(tmp_path: Path) -> Path:
    write_config(tmp_path, {"worker_environments": [
        {"id": "env-pc", "label": "pc", "local": True},
        {"id": "env-mac", "label": "mac", "os": "darwin"},
        {"id": "env-nameless"},
    ]})
    write_ledger(tmp_path, ATTEMPTS)
    return tmp_path


def write_ledger(home: Path, attempts: dict) -> None:
    store = home / ".agent-conductor"
    store.mkdir(exist_ok=True)
    (store / "ledger.json").write_text(json.dumps({"attempts": attempts}), encoding="utf-8")


def report(home: Path, count: int) -> dict:
    done = run_cli(home, "worker-hosts", "--placements", str(count), "--json")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def counts(result: dict) -> dict:
    return {(row["kind"], row["label"]): {key: row[key] for key in ZERO} for row in result["placements"]}


def test_counts_assigned_delivered_and_accepted_by_recorded_placement(home: Path):
    result = report(home, 100)
    assert (result["requested"], result["sample"], result["undated"]) == (100, 12, 1)
    assert counts(result) == {
        ("host", "local-1"): {"assigned": 3, "delivered": 3, "accepted": 2},
        ("host", "darwin-2"): {"assigned": 2, "delivered": 1, "accepted": 0},
        ("host", "host-3"): {"assigned": 1, "delivered": 0, "accepted": 0},
        ("cloud", "cloud"): {"assigned": 4, "delivered": 1, "accepted": 1},
        ("unlabelled", "unlabelled"): {"assigned": 2, "delivered": 1, "accepted": 1},
    }


def test_window_takes_the_newest_starts_and_breaks_ties_by_attempt_id(home: Path):
    result = report(home, 4)
    assert result["sample"] == 4
    assert counts(result) == {
        ("host", "host-3"): {**ZERO, "assigned": 1},
        ("cloud", "cloud"): {**ZERO, "assigned": 1},
        ("unlabelled", "unlabelled"): {"assigned": 2, "delivered": 1, "accepted": 1},
    }
    tied = {"a-tie": remote_row("a-tie", 1, "env-mac"), "b-tie": remote_row("b-tie", 1, "cloud")}
    for rows in (tied, dict(reversed(tied.items()))):
        write_ledger(home, rows)
        assert list(counts(report(home, 1))) == [("cloud", "cloud")]


def test_malformed_delivery_evidence_counts_as_assigned_only(home: Path):
    rows = {name: remote_row(name, minute, "env-mac", delivered=True, outcome="accepted")
            for minute, name in enumerate(("bad-time", "no-report", "wrong-machine"), 1)}
    rows["bad-time"]["delivered"] = "yes"
    rows["no-report"]["report"] = ""
    rows["wrong-machine"]["observed"]["environment"] = "cloud"
    write_ledger(home, rows)
    assert counts(report(home, 10)) == {("host", "darwin-2"): {**ZERO, "assigned": 3}}


BROKEN_PROOF = {
    "head-text": ("remote.head", "not an object"),
    "head-short": ("remote.head", "a" * 39),
    "head-type": ("remote.head", 7),
    "scope": ("observed.scope", "/private/other"),
    "revision": ("observed.revision", "e" * 40),
    "observed-type": ("observed", "private"),
    "other-attempt": ("remote.assignment.attempt", "private-other"),
    "blank-report": ("report", "  \n"),
    "report-type": ("report", ["private"]),
    "before-start": ("delivered", "2025-12-31T10:00:00Z"),
    "after-expiry": ("delivered", "2026-01-03T10:00:00Z"),
    "delivery-thread": ("delivered_thread", "mcp:launch:other"),
    "closed-first": ("closed", "2026-01-01T09:00:00Z"),
}
BROKEN_LINKED = {
    "no-thread": ("observed.thread", ""),
    "no-checkout": ("observed.tree", ""),
    "no-requester": ("remote.requester", ""),
}
BROKEN_CLOUD = {
    "no-marker": ("remote.cloud", None),
    "branch": ("remote.cloud.branch", "claude/private-other"),
    "created-text": ("remote.cloud.created", "soon"),
    "created-late": ("remote.cloud.created", "2026-01-01T11:00:00Z"),
    "cloud-thread": ("observed.thread", "mcp:launch:private"),
}
BROKEN = [pytest.param(env, *change, id=f"{env}-{name}")
          for env, own in (("env-mac", BROKEN_LINKED), ("cloud", BROKEN_CLOUD))
          for name, change in (BROKEN_PROOF | own).items()]


@pytest.mark.parametrize("env, path, value", BROKEN)
def test_contradictory_remote_proof_is_not_a_delivery(home: Path, env: str, path: str, value):
    row = remote_row("one", 1, env, cloud_run=env == "cloud", delivered=True, outcome="accepted")
    *parents, key = path.split(".")
    target = row
    for parent in parents:
        target = target[parent]
    target[key] = value
    write_ledger(home, {"one": row})
    assert [(r["assigned"], r["delivered"], r["accepted"]) for r in report(home, 1)["placements"]] == [(1, 0, 0)]


BAD_REMOTE = [None, {}, "private", [], {"assignment": {}}, {"assignment": "private"},
              {"assignment": {"environment": "env-mac"}},
              {"assignment": assignment("one", "env-mac") | {"environment": ["env-mac"]}},
              {"assignment": assignment("one", "env-mac") | {"version": True}},
              {"assignment": assignment("one", "env-mac") | {"expires": "private"}}]


@pytest.mark.parametrize("remote", BAD_REMOTE)
def test_malformed_remote_evidence_is_unlabelled_without_local_fallback(home: Path, remote):
    row = attempt(1, host="env-pc", delivered=True, outcome="accepted", remote=remote)
    write_ledger(home, {"one": row})
    assert counts(report(home, 1)) == {("unlabelled", "unlabelled"): {**ZERO, "assigned": 1}}


def test_local_evidence_never_places_an_attempt_in_the_cloud(home: Path):
    write_ledger(home, {"claims-cloud": attempt(1, host="cloud"),
                        "bad-route": attempt(2, routing_verification="private"),
                        "bad-host": attempt(3, routing_verification={"host": ["env-pc"]})})
    assert counts(report(home, 5)) == {("unlabelled", "unlabelled"): {**ZERO, "assigned": 3}}


def test_hosts_sharing_a_label_stay_separate(home: Path):
    write_config(home, {"worker_environments": [{"id": "env-one", "label": "mac", "os": "darwin"},
                                                {"id": "env-two", "label": "mac", "os": "darwin"}]})
    write_ledger(home, {"a": remote_row("a", 1, "env-one"),
                        "b": remote_row("b", 2, "env-two", delivered=True, outcome="accepted")})
    assert counts(report(home, 5)) == {
        ("host", "darwin-1"): {**ZERO, "assigned": 1},
        ("host", "darwin-2"): {"assigned": 1, "delivered": 1, "accepted": 1},
    }


def test_configured_labels_and_ids_are_never_printed(home: Path):
    write_config(home, {"worker_environments": [
        {"id": "env-pc", "label": "env-mac", "local": True, "os": "private-os"},
        {"id": "env-mac", "label": "/private/path", "roles": ["private-role"]}]})
    done = [run_cli(home, "worker-hosts", "--placements", "100", *flag) for flag in ((), ("--json",))]
    shown = "".join(run.stdout + run.stderr for run in done)
    assert "local-1" in shown and "host-2" in shown
    assert not [secret for secret in SECRETS if secret in shown]


BAD_CONFIG = {
    "duplicate-id": json.dumps({"worker_environments": [{"id": "env-private"}, {"id": "env-private"}]}),
    "bad-cap": json.dumps({"worker_environments": [{"id": "env-private", "cap": "private"}]}),
    "not-json": "{private",
    "not-object": '["private"]',
}


@pytest.mark.parametrize("text", BAD_CONFIG.values(), ids=BAD_CONFIG.keys())
@pytest.mark.parametrize("flag", [(), ("--json",)], ids=["text", "json"])
def test_malformed_config_fails_without_details(home: Path, text: str, flag: tuple):
    (home / ".flowstate" / "config.json").write_text(text, encoding="utf-8")
    done = run_cli(home, "worker-hosts", "--placements", "5", *flag)
    assert (done.returncode, done.stdout) == (2, "")
    assert "worker_environments" in done.stderr
    assert not [secret for secret in (*SECRETS, str(home)) if secret in done.stderr]


def test_unreadable_ledger_fails_without_its_path(home: Path):
    (home / ".agent-conductor" / "ledger.json").write_text("{private", encoding="utf-8")
    done = run_cli(home, "worker-hosts", "--placements", "5")
    assert (done.returncode, done.stdout) == (2, "")
    assert str(home) not in done.stderr and "private" not in done.stderr


def fresh_row(env: str) -> dict:
    """An assigned, undelivered row that is still inside its expiry."""
    row = remote_row("one", 1, env, cloud_run=env == "cloud")
    row["started"] = now()
    row["remote"]["assignment"]["expires"] = "2099-01-01T00:00:00Z"
    if env == "cloud":
        row["remote"]["cloud"]["created"] = row["started"]
    return row


def delivered_once(row: dict) -> None:
    result = placement_report({"one": row}, [], 1)
    assert [(r["delivered"], r["accepted"]) for r in result["placements"]] == [(1, 0)]


def test_a_record_written_by_cloud_record_counts_as_delivered():
    row = fresh_row("cloud")
    remote_cloud.record(row, HEAD, "private report")
    delivered_once(row)


def test_a_record_written_by_remote_import_counts_as_delivered(tmp_path: Path):
    row = fresh_row("env-mac")
    thread = "mcp:launch:private"
    receipt = row["remote"]["assignment"] | dict(thread=thread, checkout="/private/tree", head=HEAD, report="done")
    (tmp_path / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
    remote_attempt_ledger.import_receipt({"one": row}, Namespace(
        attempt="one", receipt=tmp_path / "receipt.json", environment="env-mac", thread=thread,
        checkout_path="/private/tree", delegated_from="private-lead"))
    delivered_once(row)


def snapshot(home: Path) -> dict:
    return {path.relative_to(home): path.read_bytes() for path in home.rglob("*") if path.is_file()}


def test_human_report_is_private(home: Path):
    done = run_cli(home, "worker-hosts", "--placements", "100")
    machine = run_cli(home, "worker-hosts", "--placements", "100", "--json")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "placements: 12 of 100 requested, 1 skipped without a recorded start",
        "host local-1 assigned=3 delivered=3 accepted=2",
        "host darwin-2 assigned=2 delivered=1 accepted=0",
        "host host-3 assigned=1 delivered=0 accepted=0",
        "cloud assigned=4 delivered=1 accepted=1",
        "unlabelled assigned=2 delivered=1 accepted=1",
    ]
    for secret in SECRETS:
        assert secret not in done.stdout + done.stderr + machine.stdout + machine.stderr


def test_report_writes_nothing(home: Path):
    before = snapshot(home)
    run_cli(home, "worker-hosts", "--placements", "100")
    run_cli(home, "worker-hosts", "--placements", "100", "--json")
    assert snapshot(home) == before


def test_empty_ledger_reports_an_empty_sample(home: Path):
    write_ledger(home, {})
    assert report(home, 5) == {"requested": 5, "sample": 0, "undated": 0, "placements": []}


@pytest.mark.parametrize("value", ["0", "-1", "501", "x"])
def test_placement_count_outside_the_range_is_refused(home: Path, value: str):
    done = run_cli(home, "worker-hosts", "--placements", value)
    assert done.returncode == 2
    assert "1 to 500" in done.stderr


def test_placements_refuses_the_live_health_filters(home: Path):
    done = run_cli(home, "worker-hosts", "--placements", "5", "--os", "linux")
    assert done.returncode == 2
    assert "--placements" in done.stderr


def test_help_states_the_limits(home: Path):
    text = " ".join(run_cli(home, "worker-hosts", "--help").stdout.split())
    for phrase in ("--placements N", "1 to 500", "archived attempts are not read", "unlabelled", "alias"):
        assert phrase in text
