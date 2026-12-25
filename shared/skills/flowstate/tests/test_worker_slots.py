"""Worker slots per machine: what holds one, which machine has room, and the start a full machine refuses."""
import json
import sys
from datetime import datetime, timedelta, timezone

import pytest
from _fresh_helpers import FLOWSTATE, write_brief
from test_live_lead_delivery import checkout, cli, ledger_file, receipt, seed
from test_worker_fleet import SCHEMA, write_config

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate_core.conductor_registry import Fail  # noqa: E402
from flowstate_core.constants import MAX_HOST_CPU_PERCENT, SLOT_HOLD_HOURS  # noqa: E402
from flowstate_core.worker_fleet import evaluate_fleet, select_best_host  # noqa: E402

NOW = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
MAC, PC = "env-mac", "env-pc"
POOL = [{"id": MAC, "label": "Mac", "os": "darwin", "cap": 2},
        {"id": PC, "label": "PC", "os": "windows", "cap": 2, "local": True, "min_memory_gb": 10}]


def ago(**span):
    return (NOW - timedelta(**span)).isoformat()


def attempt(environment=None, **fields):
    """An open ledger attempt started an hour before NOW, on `environment` or else on the ledger's machine."""
    row = {"task": "t", "stage": "build", "expected": {"repo": "r", "scope": "s"}, "outcome": "open",
           "started": ago(hours=1)}
    remote = {"remote": {"assignment": {"environment": environment}}} if environment else {}
    return {**row, **remote, **fields}


def reading(environment, *, cpu=20, memory=16):
    """One healthy t3_environment_read result."""
    return {"environmentId": environment, "machine": {
        "pressure": {"cpu": "none", "memory": "none"}, "cpuUsedPercent": cpu, "memoryAvailableGb": memory}}


@pytest.fixture
def pool(tmp_path):
    """pool(**inputs) evaluates the Mac and this PC at NOW and returns both rows keyed by machine ID."""
    write_config(tmp_path, {"worker_environments": POOL})
    return lambda **inputs: {host["id"]: host for host in evaluate_fleet(tmp_path, now=NOW, **inputs)}


@pytest.fixture
def held(cli, tmp_path):
    """held(*machines) seeds the CLI's ledger with one live attempt per machine; None is the ledger's own."""
    write_config(tmp_path, {"worker_environments": POOL})
    live = datetime.now(timezone.utc).isoformat()
    return lambda *machines: seed(
        cli, attempts={f"w{n}": attempt(machine, started=live) for n, machine in enumerate(machines, 1)})


def start(cli, tmp_path, *flags):
    return cli("attempt-start", "new", "--task", "new", "--stage", "build", "--provider", "codex", "--model", "m",
               "--checkout", ".", "--scope", "app", "--isolated", "--brief", write_brief(tmp_path, "new"), *flags)


def test_active_threads_count_for_the_machine_in_their_link(pool):
    threads = [{"link": f"[A](t3-thread://v2/{MAC}/thread:delegated-task:1)", "status": "running"},
               {"link": f"[B](t3-thread://v2/{MAC}/mcp:launch:2)", "status": "starting"},
               {"link": f"[C](t3-thread://v2/{MAC}/mcp:launch:3)", "status": "preparing"},
               {"link": f"[D](t3-thread://v2/{PC}/thread:delegated-task:4)", "status": "completed"}]
    hosts = pool(active_payload={"threads": threads})
    assert (hosts[MAC]["active"], hosts[PC]["active"]) == (3, 0)


def test_open_attempts_hold_slots_on_the_machine_they_run_on(pool):
    hosts = pool(attempts={"a": attempt(MAC), "b": attempt(MAC), "c": attempt()})
    assert (hosts[MAC]["active"], hosts[PC]["active"]) == (2, 1)


@pytest.mark.parametrize("finished", [
    attempt(outcome="accepted"),
    attempt(delivered=ago(minutes=1)),
    attempt(started=None),
    attempt(started=ago(hours=SLOT_HOLD_HOURS)),
], ids=["closed", "delivered", "undated", "hold-just-ended"])
def test_an_attempt_no_worker_is_on_holds_no_slot(pool, finished):
    assert pool(attempts={"finished": finished, "live": attempt()})[PC]["active"] == 1


def test_an_attempt_keeps_its_slot_until_the_last_second_of_the_hold(pool):
    last_second = attempt(started=ago(hours=SLOT_HOLD_HOURS, seconds=-1))
    assert pool(attempts={"a": last_second})[PC]["active"] == 1


@pytest.mark.parametrize(("pc", "reasons"), [
    (reading(PC, cpu=MAX_HOST_CPU_PERCENT), ["cpu-busy"]),
    (reading(PC, cpu=MAX_HOST_CPU_PERCENT - 1), []),
    (reading(PC, memory=9.9), ["low-memory"]),
    (reading(PC, memory=10), []),
], ids=["cpu-at-limit", "cpu-below-limit", "memory-below-floor", "memory-at-floor"])
def test_live_load_decides_whether_a_machine_has_room(pool, pc, reasons):
    assert pool(reads_payload=[pc])[PC]["reasons"] == reasons


def test_a_machine_nobody_read_is_skipped_instead_of_looking_idle(pool):
    assert pool(reads_payload=[reading(PC)])[MAC]["reasons"] == ["no-reading"]


def test_this_machine_can_win_although_the_links_never_list_it(pool):
    hosts = pool(links_payload={"links": [{"environmentId": MAC, "status": "reachable"}]},
                 reads_payload=[reading(MAC, cpu=60), reading(PC, cpu=20)])
    assert select_best_host(list(hosts.values())) == {
        "target": "local", "selected": PC, "label": "PC", "active": 0, "cap": 2, "reason": "least-loaded"}


def test_a_pool_without_room_queues_the_job(pool):
    hosts = pool(reads_payload=[reading(MAC, cpu=100), reading(PC)], attempts={"a": attempt(), "b": attempt()})
    assert select_best_host(list(hosts.values())) == {
        "target": "queue", "selected": None, "label": "queue", "reason": "no-room",
        "reasons": {MAC: ["cpu-busy"], PC: ["at-cap"]}}


def ranked(*machines):
    """The ID select_best_host picks among eligible hosts given as (id, held, cap, cpu, fields)."""
    hosts = [{"id": name, "label": name, "local": False, "eligible": True, "active": held, "cap": cap,
              "utilization": round(held / cap, 4), "cpu_used_percent": cpu, "memory_available_gb": 16,
              "priority": 0, "order": order, **fields}
             for order, (name, held, cap, cpu, fields) in enumerate(machines)]
    return select_best_host(hosts)["selected"]


def test_a_busy_machine_without_workers_loses_to_a_calmer_one_with_a_worker():
    assert ranked(("busy", 0, 4, 87, {}), ("calm", 1, 4, 37, {})) == "calm"


def test_the_slot_cap_counts_when_it_is_the_nearer_limit():
    assert ranked(("slots", 3, 4, 10, {}), ("cpu", 0, 4, 45, {})) == "cpu"


def test_priority_still_ranks_before_load():
    assert ranked(("later", 0, 4, 10, {"priority": 1}), ("first", 3, 4, 80, {})) == "first"


@pytest.mark.parametrize("held", [0, 2], ids=["cpu-is-the-nearer-limit", "slots-are-the-nearer-limit"])
def test_rounding_noise_in_a_cpu_reading_is_a_tie(held):
    """The last bits of a reading must not outrank available memory."""
    assert ranked(("less-memory", held, 4, 25.0, {"memory_available_gb": 8}),
                  ("more-memory", held, 4, 25.000000000000004, {})) == "more-memory"


def test_equal_load_and_memory_go_to_the_earlier_entry():
    assert ranked(("first", 1, 4, 25.000000000000004, {}), ("second", 1, 4, 25.0, {})) == "first"


def test_at_equal_load_the_lower_cpu_wins():
    assert ranked(("higher", 2, 4, 40, {}), ("lower", 2, 4, 30, {})) == "lower"


def test_a_queue_answer_keeps_every_machines_reasons_when_labels_match(tmp_path):
    write_config(tmp_path, {"worker_environments": [{**entry, "label": "worker"} for entry in POOL]})
    hosts = evaluate_fleet(tmp_path, reads_payload=[reading(MAC, cpu=100), reading(PC, memory=1)], now=NOW)
    assert select_best_host(hosts)["reasons"] == {MAC: ["cpu-busy"], PC: ["low-memory"]}


@pytest.mark.parametrize(("machines", "printed"), [
    ([MAC, MAC], "local"), ([None, None], MAC), ([MAC, MAC, None, None], "queue")])
def test_select_worker_host_reads_held_slots_from_the_ledger(cli, held, machines, printed):
    held(*machines)
    done = cli("select-worker-host")
    assert (done.returncode, done.stdout.strip()) == (0, printed)


@pytest.mark.parametrize("brief", [(), ("--brief", "missing.md")], ids=["good-brief", "unreadable-brief"])
@pytest.mark.parametrize(("machine", "flags", "label"), [
    (None, (), "PC"), (MAC, ("--remote-environment", MAC), "Mac")], ids=["this-machine", "remote"])
def test_attempt_start_refuses_a_machine_with_every_slot_held(cli, tmp_path, held, machine, flags, label, brief):
    """The full machine is what the caller must know first, so it is reported before the brief is read."""
    held(machine, machine)
    refused = start(cli, tmp_path, *flags, *brief)
    assert refused.returncode == 2
    assert f"{label} already runs 2 of 2 workers: w1, w2" in refused.stderr
    assert "new" not in json.loads(ledger_file(cli).read_text(encoding="utf-8"))["attempts"]


@pytest.mark.parametrize(("machines", "flags", "runs_on"), [
    ((MAC, MAC, None), (), None), ((None, None, MAC), ("--remote-environment", MAC), MAC),
], ids=["this-machine", "remote"])
def test_attempt_start_takes_the_last_free_slot_while_the_other_machine_is_full(
        cli, tmp_path, held, machines, flags, runs_on):
    held(*machines)
    started = start(cli, tmp_path, *flags)
    assert started.returncode == 0, started.stderr
    new = receipt(cli, "new")
    assert new["outcome"] == "open"
    assert new.get("remote", {}).get("assignment", {}).get("environment") == runs_on


def test_assigning_a_started_attempt_to_a_full_machine_is_refused(cli, tmp_path, held):
    held(MAC, MAC)
    assert start(cli, tmp_path).returncode == 0
    refused = cli("attempt-remote-assign", "new", "--environment", MAC)
    assert refused.returncode == 2
    assert "Mac already runs 2 of 2 workers: w1, w2" in refused.stderr
    assert "remote" not in receipt(cli, "new")


@pytest.mark.parametrize(("other", "machine"), [(MAC, MAC), (None, PC)], ids=["another-machine", "its-own-machine"])
def test_a_started_attempt_can_be_assigned_the_last_free_slot(cli, tmp_path, held, other, machine):
    """Its own machine shows both slots held, one of them by the attempt itself."""
    held(other)
    assert start(cli, tmp_path).returncode == 0
    assigned = cli("attempt-remote-assign", "new", "--environment", machine)
    assert assigned.returncode == 0, assigned.stderr
    assert receipt(cli, "new")["remote"]["assignment"]["environment"] == machine


@pytest.mark.parametrize(("field", "value", "rule"), [
    ("min_memory_gb", "10", "a number of at least 0"), ("min_memory_gb", -1, "a number of at least 0"),
    ("min_memory_gb", True, "a number of at least 0"), ("min_memory_gb", float("nan"), "a number of at least 0"),
    ("local", "true", "true or false"), ("local", 1, "true or false"),
    ("local", 0, "true or false"), ("local", None, "true or false")])
def test_a_bad_machine_setting_names_its_config_key(tmp_path, field, value, rule):
    write_config(tmp_path, {"worker_environments": [{"id": PC, field: value}]})
    with pytest.raises(Fail, match=rf"worker_environments\[0\]\.{field} must be {rule}"):
        evaluate_fleet(tmp_path)


@pytest.mark.parametrize(("floor", "memory", "reasons"), [(0, 0, []), (9.5, 9.5, []), (9.5, 9.4, ["low-memory"])])
def test_a_memory_floor_may_be_zero_or_a_fraction(tmp_path, floor, memory, reasons):
    write_config(tmp_path, {"worker_environments": [{"id": PC, "min_memory_gb": floor}]})
    assert evaluate_fleet(tmp_path, reads_payload=[reading(PC, memory=memory)])[0]["reasons"] == reasons


def test_two_local_machines_are_a_config_error(tmp_path):
    write_config(tmp_path, {"worker_environments": [{"id": MAC, "local": True}, {"id": PC, "local": True}]})
    with pytest.raises(Fail, match="only one worker_environments entry may set 'local'"):
        evaluate_fleet(tmp_path)


@pytest.mark.parametrize(("first", "second"), [(True, True), (True, False), (False, True), (False, False)],
                         ids=["both-local", "first-local", "second-local", "neither-local"])
def test_a_machine_listed_twice_is_a_config_error(tmp_path, first, second):
    write_config(tmp_path, {"worker_environments": [{"id": PC, "local": first}, {"id": PC, "local": second}]})
    with pytest.raises(Fail, match=rf"worker_environments\[1\]\.id repeats an earlier entry: {PC}"):
        evaluate_fleet(tmp_path)


def test_a_machine_may_say_it_is_not_the_local_one(tmp_path):
    write_config(tmp_path, {"worker_environments": [{"id": MAC, "local": False}, {"id": PC, "local": True}]})
    hosts = evaluate_fleet(tmp_path, attempts={"a": attempt()}, now=NOW)
    assert [(host["id"], host["local"], host["active"]) for host in hosts] == [(MAC, False, 0), (PC, True, 1)]


def test_the_legacy_key_may_name_a_machine_already_in_the_pool(tmp_path):
    write_config(tmp_path, {"worker_environment_id": MAC, "worker_environment_cap": 5, "worker_environments": POOL})
    assert [(host["id"], host["cap"]) for host in evaluate_fleet(tmp_path)] == [(MAC, 2), (PC, 2)]


def test_config_schema_declares_the_local_flag_and_the_memory_floor():
    fields = json.loads(SCHEMA.read_text(encoding="utf-8"))["$defs"]["worker_environment"]["properties"]
    assert fields["local"]["type"] == "boolean"
    assert (fields["min_memory_gb"]["type"], fields["min_memory_gb"]["minimum"]) == ("number", 0)
