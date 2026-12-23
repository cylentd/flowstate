import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Barrier
from uuid import UUID

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate_core import ledger_io
from flowstate_core.conductor_registry import ROOT_MARK

EVENT = "2026-12-22T12:00:00Z"
OBSERVED = "2026-12-22T12:30:00Z"
PROJECT = "canonical-project"
INCIDENT_ID = "abcdef01-2345-6789-abcd-ef0123456789"
OLD = {"name": "First Orchestrator", "session": "t3:first", "registered": "2026-12-22T11:00:00Z",
       "seen": EVENT, "project_binding": PROJECT, "role": "orchestrator", "root": ROOT_MARK}


@pytest.fixture
def incident_store(tmp_path):
    path = ledger_io.ledger_path(tmp_path)
    ledger_io.save({"items": [{"id": 18, "repo": PROJECT, "note": "unrelated"}], "conductors": {},
                    "coordinators": {"t3:first": OLD}}, path, expire_attempts=False)
    return tmp_path, path


@pytest.fixture
def report():
    return {"incident_id": INCIDENT_ID, "project": PROJECT, "affected_ids": [18, "thread-2"],
            "evidence": "missed checkpoint", "impact": "work stalled", "mitigation": "retry",
            "owning_issue": 2041, "event_at": EVENT}


def capture(store, report):
    from flowstate_core import incidents
    stamp = datetime.fromisoformat(OBSERVED)
    return incidents.capture(store, report, observed_at=stamp, runtime={"sha": "unknown", "dirty": "unknown"})


def rotate(path):
    from flowstate_core import coordinator_rotation
    with ledger_io.locked(path.parent):
        data = ledger_io.load(path)
        stamp = datetime.fromisoformat(OBSERVED)
        rotation, _ = coordinator_rotation.prepare(data, PROJECT, "t3:first", "handoff", stamp)
        coordinator_rotation.transfer(data, rotation, "t3:first", "t3:second", stamp)
        ledger_io.save(data, path, expire_attempts=False)


def test_retry_after_rotation_preserves_owner_history_and_unrelated_notes(incident_store, report):
    store, path = incident_store
    capture(store, report)
    rotate(path)
    update = dict(report, mitigation="resumed")
    capture(store, update)
    row = capture(store, update)
    assert row["orchestrator"] == {"name": "First Orchestrator", "session": "t3:first"}
    assert [v["mitigation"] for v in row["history"]] == ["retry"]
    assert capture(store, report) == row
    assert ledger_io.load(path)["items"] == [{"id": 18, "repo": PROJECT, "note": "unrelated"}]


def test_delayed_first_capture_uses_predecessor_at_event(incident_store, report):
    store, path = incident_store
    rotate(path)
    row = capture(store, report)
    assert row["orchestrator"] == {"name": "First Orchestrator", "session": "t3:first"}
    assert (row["event_at"], row["observed_at"]) == (EVENT, OBSERVED)


def test_identical_text_and_affected_ids_are_distinct_occurrences(incident_store, report):
    store, path = incident_store
    capture(store, report)
    second_id = str(UUID(int=2))
    capture(store, dict(report, incident_id=second_id))
    assert set(ledger_io.load(path)["incidents"]) == {report["incident_id"], second_id}


@pytest.mark.parametrize("invalid_id", [
    "{" + INCIDENT_ID, "{" + INCIDENT_ID + "}", " " + INCIDENT_ID, INCIDENT_ID + " ",
    INCIDENT_ID.upper(), INCIDENT_ID.replace("-", ""), "urn:uuid:" + INCIDENT_ID, None, 1,
])
def test_malformed_uuid_cannot_update_existing_incident(incident_store, report, invalid_id):
    from flowstate_core.conductor_registry import Fail
    from flowstate_core.constants import EXIT_INVALID_ITEM

    store, path = incident_store
    capture(store, report)
    before = path.read_bytes()
    with pytest.raises(Fail, match="incident_id must be") as refused:
        capture(store, dict(report, incident_id=invalid_id, mitigation="resumed"))
    assert refused.value.code == EXIT_INVALID_ITEM
    assert path.read_bytes() == before


@pytest.mark.parametrize("event_at", [
    "2026-12-22T12:00:00+00:99", "2026-12-22T12:00:00+25:00", "2026-12-22T12:00:00",
    "2026-02-30T12:00:00Z", "2026-12-22T11:60:00Z", "2026-12-22T12:00:00-00:60",
    "2026-12-22T12:00:00+00:00:01", "2026-12-22 12:00:00Z", None, 1,
])
def test_malformed_timestamp_cannot_write_incident(incident_store, report, event_at):
    from flowstate_core.conductor_registry import Fail
    from flowstate_core.constants import EXIT_INVALID_ITEM

    store, path = incident_store
    before = path.read_bytes()
    with pytest.raises(Fail, match="incident timestamp must be") as refused:
        capture(store, dict(report, event_at=event_at))
    assert refused.value.code == EXIT_INVALID_ITEM
    assert path.read_bytes() == before


@pytest.mark.parametrize(("event_at", "expected"), [
    ("2026-12-22T12:00:00.125+23:59", "2026-12-21T12:01:00.125000Z"),
    ("2026-12-21T12:00:00-23:59", "2026-12-22T11:59:00Z"),
])
def test_timestamp_accepts_offset_limits(incident_store, report, event_at, expected):
    store, _ = incident_store
    assert capture(store, dict(report, event_at=event_at))["event_at"] == expected


def test_concurrent_incident_and_note_writers_share_ledger_lock(incident_store, report):
    store, path = incident_store
    start = Barrier(8)
    def write(number):
        start.wait(timeout=5)
        capture(store, dict(report, incident_id=str(UUID(int=number))))
        with ledger_io.locked(store):
            data = ledger_io.load(path)
            data["items"].append({"id": number, "note": f"note-{number}"})
            ledger_io.save(data, path, expire_attempts=False)
    numbers = range(start.parties)
    with ThreadPoolExecutor(max_workers=start.parties) as pool:
        list(pool.map(write, numbers))
    data = ledger_io.load(path)
    assert {item["note"] for item in data["items"]} == {"unrelated", *(f"note-{i}" for i in numbers)}
    assert set(data["incidents"]) == {str(UUID(int=i)) for i in numbers}


def test_unknown_runtime_never_overwrites_source_or_worker(incident_store, report):
    from flowstate_core import incidents
    store, _ = incident_store
    source = {"sha": "a" * 40, "dirty": False}
    worker = {"sha": "b" * 40, "dirty": True}
    capture(store, dict(report, source_provenance=source, worker_provenance=worker))
    row = capture(store, dict(report, mitigation="resumed"))
    assert incidents.running_checkout(Path(store) / "missing.py") == {"sha": "unknown", "dirty": "unknown"}
    assert row["observation_provenance"] == {"sha": "unknown", "dirty": "unknown"}
    assert (row["source_provenance"], row["worker_provenance"]) == (source, worker)


@pytest.fixture
def recorded_incident(incident_store, report, tmp_path):
    store, _ = incident_store
    secret = "Bearer demo-private https://private.invalid password=demo-pass"
    payload = tmp_path / "incident.json"
    payload.write_text(json.dumps(dict(report, evidence=secret)), encoding="utf-8")
    cli = FLOWSTATE / "scripts" / "flowstate.py"
    env = dict(sandbox_env(tmp_path), FLOWSTATE_DIR=str(store))
    recorded = run([cli, "incident-record", str(payload)], env, tmp_path)
    assert recorded.returncode == 0, recorded.stderr
    return cli, env


def test_cli_export_is_read_only_and_redacts_all_revisions(incident_store, report, tmp_path, recorded_incident):
    _, path = incident_store
    cli, env = recorded_incident
    capture(tmp_path, dict(report, mitigation="password=second-credential"))
    before = path.read_bytes()
    exported = run([cli, "incident-export", "--since", EVENT], env, tmp_path)
    assert exported.returncode == 0, exported.stderr
    row, = json.loads(exported.stdout)
    assert (row["incident_id"], row["owning_issue"], row["updates"]) == (report["incident_id"], 2041, 1)
    assert all(value not in exported.stdout for value in ("demo-private", "private.invalid", "demo-pass",
                                                          "second-credential"))
    assert path.read_bytes() == before and not ledger_io.load(path).get("ea_events")


def test_old_retry_without_reported_provenance_cannot_roll_back_newer_mitigation(incident_store, report):
    store, _ = incident_store
    capture(store, report)
    newest = capture(store, dict(report, mitigation="resumed", worker_provenance={"worker": "replacement"}))
    assert capture(store, report) == newest


def test_running_checkout_tracks_executable_and_detects_dirty_worktree(repo):
    from flowstate_core import incidents
    script = repo / "flowstate.py"
    script.write_text("# source\n", encoding="utf-8")
    git = ["git", "-C", str(repo)]
    env = sandbox_env(repo.parent)
    subprocess.run([*git, "add", script.name], check=True, env=env)
    subprocess.run([*git, "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit",
                    "-qm", "base"], check=True, env=env)
    sha = subprocess.check_output([*git, "rev-parse", "HEAD"], env=env, text=True).strip()
    assert incidents.running_checkout(script) == {"sha": sha, "dirty": False}
    script.write_text("# changed source\n", encoding="utf-8")
    assert incidents.running_checkout(script) == {"sha": sha, "dirty": True}
