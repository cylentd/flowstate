"""`worker-hosts --placements N`: where the latest recorded attempts actually ran."""
import json
from pathlib import Path

import pytest
from test_worker_fleet import run_cli, write_config

ZERO = {"assigned": 0, "delivered": 0, "accepted": 0}


def attempt(minute: int, *, host=None, env=None, delivered=False, outcome="open", cloud_run=False, **extra):
    """One synthetic ledger row in the shape the attempt writers record."""
    stamp = f"2026-01-01T10:{minute:02d}:00Z"
    row = {"task": "private-task", "stage": "build", "kind": "build", "observed": None,
           "outcome": outcome, "started": stamp, "expected": {"tree": "/private/tree"}}
    if host:
        row.update(host=host, routing_verification={"host": host})
    if env:
        row["remote"] = {"assignment": {"environment": env}}
        if cloud_run:
            row["remote"]["cloud"] = {"branch": "claude/private", "created": stamp}
    if delivered:
        row.update(observed={"tree": "" if env == "cloud" else "/private/tree"}, report="private report",
                   delivered=stamp)
        if env:
            row["observed"]["environment"] = env
            row["remote"]["head"] = "a" * 40
    if outcome != "open":
        row["closed"] = stamp
    row.update(extra)
    return row


ATTEMPTS = {
    "old-pc": attempt(0, host="env-pc", delivered=True, outcome="accepted"),
    "pc-rejected": attempt(1, host="env-pc", delivered=True, outcome="rejected"),
    "pc-accepted": attempt(2, host="env-pc", delivered=True, outcome="accepted"),
    "linked-reserved": attempt(3, env="env-mac"),
    "linked-delivered": attempt(4, env="env-mac", delivered=True),
    "cloud-reserved": attempt(5, env="cloud"),
    "cloud-created": attempt(6, env="cloud", cloud_run=True),
    "cloud-accepted": attempt(7, env="cloud", cloud_run=True, delivered=True, outcome="accepted"),
    "cloud-unproven": attempt(8, env="cloud", outcome="accepted"),
    "no-evidence": attempt(9, delivered=True, outcome="accepted"),
    "unknown-host": attempt(10, env="env-gone"),
    "nameless": attempt(11, env="env-nameless"),
    "undated": attempt(12, host="env-pc", started="not a time"),
}


@pytest.fixture
def home(tmp_path: Path) -> Path:
    write_config(tmp_path, {"worker_environments": [
        {"id": "env-pc", "label": "pc", "local": True},
        {"id": "env-mac", "label": "mac"},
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
        ("host", "pc"): {"assigned": 3, "delivered": 3, "accepted": 2},
        ("host", "mac"): {"assigned": 2, "delivered": 1, "accepted": 0},
        ("host", "unnamed-host-3"): {"assigned": 1, "delivered": 0, "accepted": 0},
        ("cloud", "cloud"): {"assigned": 4, "delivered": 1, "accepted": 1},
        ("unlabelled", "unlabelled"): {"assigned": 2, "delivered": 1, "accepted": 1},
    }


def test_window_takes_the_newest_starts_and_breaks_ties_by_attempt_id(home: Path):
    result = report(home, 4)
    assert result["sample"] == 4
    assert counts(result) == {
        ("host", "unnamed-host-3"): {**ZERO, "assigned": 1},
        ("cloud", "cloud"): {**ZERO, "assigned": 1},
        ("unlabelled", "unlabelled"): {"assigned": 2, "delivered": 1, "accepted": 1},
    }
    tied = {"a-tie": attempt(1, env="env-mac"), "b-tie": attempt(1, env="cloud")}
    for rows in (tied, dict(reversed(tied.items()))):
        write_ledger(home, rows)
        assert list(counts(report(home, 1))) == [("cloud", "cloud")]


def test_malformed_delivery_evidence_counts_as_assigned_only(home: Path):
    good = dict(env="env-mac", delivered=True, outcome="accepted")
    wrong_machine = attempt(1, **good)
    wrong_machine["observed"]["environment"] = "cloud"
    write_ledger(home, {
        "bad-time": attempt(2, **good) | {"delivered": "yes"},
        "no-report": attempt(3, **good, report=""),
        "wrong-machine": wrong_machine,
    })
    assert counts(report(home, 10)) == {("host", "mac"): {**ZERO, "assigned": 3}}


def test_human_report_is_private_and_writes_nothing(home: Path):
    def snapshot():
        return {path.relative_to(home): path.read_bytes() for path in home.rglob("*") if path.is_file()}

    before = snapshot()
    done = run_cli(home, "worker-hosts", "--placements", "100")
    machine = run_cli(home, "worker-hosts", "--placements", "100", "--json")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "placements: 12 of 100 requested, 1 skipped without a recorded start",
        "host pc assigned=3 delivered=3 accepted=2",
        "host mac assigned=2 delivered=1 accepted=0",
        "host unnamed-host-3 assigned=1 delivered=0 accepted=0",
        "cloud assigned=4 delivered=1 accepted=1",
        "unlabelled assigned=2 delivered=1 accepted=1",
    ]
    for secret in ("env-", "private", "claude/", "cloud-accepted", "a" * 40):
        assert secret not in done.stdout + machine.stdout
    assert snapshot() == before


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
    for phrase in ("--placements N", "1 to 500", "archived attempts are not read", "unlabelled"):
        assert phrase in text
