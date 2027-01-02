"""A delivered attempt or a quiet item wakes once of its own, never under the Lead's generation claim.

Upgrade limit: an older generation claim names no incident. A delivery or quiet item still open at the
upgrade can alert once more under its own delivery id, even if the older message already listed it.
"""

import json
import re
from collections import Counter
from datetime import timedelta

import pytest

from test_coordinator_idle_wake import COMMON, ROTATION, WAKE_NOW, rotation_entry, wake_ledger  # Sets sys.path.
import coordinator_idle_wake as wake
from coordinator_idle_wake_plan import delivery_id, keep_woken, lead_rotation_key, load_woken, plan_wakes

LATER = timedelta(minutes=50)
STAMP = WAKE_NOW.isoformat(timespec="seconds")
PENDING = {"at": STAMP, "to": "t3:orch-fs"}
IDLE = {**COMMON, "kind": "idle", "queued": 1, "items": [{"id": 7, "priority": 1, "title": "Résumé"}]}
# Queued item 9 behind running item 8, as the quiet row reports them.
QUIET = {**IDLE, "kind": "quiet", "id": 8, "items": [{"id": 9, "priority": 2, "title": "next"}]}
DELIVERED = {**COMMON, "kind": "delivered", "attempt": "7-b", "id": "7", "stage": "build", "minutes": 15}
OTHER = {**DELIVERED, "attempt": "12-a", "id": "12"}
LEDGER = wake_ledger()
GENERATION = lead_rotation_key(LEDGER, "flowstate")
ROWS = pytest.mark.parametrize("row", [DELIVERED, QUIET], ids=["delivered", "quiet"])
INCIDENTS = pytest.mark.parametrize(
    "row, later", [(DELIVERED, {**DELIVERED, "attempt": "7-c"}), (QUIET, {**QUIET, "id": 10})],
    ids=["delivered", "quiet"])
OLD_CLAIMS = pytest.mark.parametrize("claims", [{}, {GENERATION: STAMP}, {GENERATION: PENDING}],
                                     ids=["first", "generation-confirmed", "generation-pending"])


def poll(rows, woken, data=LEDGER, now=WAKE_NOW):
    """One run whose sends all succeed. Returns the rows it would send."""
    _, pending = plan_wakes(data, rows, woken, now)
    woken.update({key: STAMP for group in pending.values() for key in group})
    return [row for group in pending.values() for items in group.values() for row, _ in items]


@ROWS
@pytest.mark.parametrize("claim", [STAMP, PENDING], ids=["confirmed", "pending"])
def test_a_generation_claim_never_takes_in_an_incident(row, claim):
    woken = {GENERATION: claim}
    active, pending = plan_wakes(LEDGER, [row], woken, WAKE_NOW + LATER)
    assert GENERATION not in active
    assert [len(group) for group in pending.values()] == [1]
    assert woken == {GENERATION: claim}


@pytest.mark.parametrize("row, later", [
    (DELIVERED, {**DELIVERED, "minutes": 65, "stage": "review"}),
    (QUIET, {**QUIET, "queued": 2, "items": [{"id": 11, "priority": 2, "title": "renamed"}]}),
], ids=["delivered", "quiet"])
def test_the_same_incident_is_not_repeated_by_a_later_poll(row, later):
    woken = {}
    poll([row], woken)
    assert poll([later], woken, now=WAKE_NOW + LATER) == []


@INCIDENTS
def test_a_different_incident_wakes_again(row, later):
    woken = {}
    poll([row], woken)
    assert poll([later], woken) == [later]


def test_a_quiet_item_wakes_again_for_the_next_lead_generation():
    woken = {}
    poll([QUIET], woken)
    assert poll([QUIET], woken, data=wake_ledger(lead_num=2, lead_session="t3:lead-2")) == [QUIET]


def test_incidents_found_together_go_to_one_recipient_in_one_group():
    _, pending = plan_wakes(LEDGER, [IDLE, DELIVERED, OTHER, QUIET], {}, WAKE_NOW)
    assert {target: len(group) for target, group in pending.items()} == {("orchestrator", "t3:orch-fs"): 4}


@ROWS
def test_a_rotation_in_progress_still_groups_the_incident(row):
    data = wake_ledger(rotations={"rot-1": rotation_entry()})
    active, pending = plan_wakes(data, [ROTATION, row], {}, WAKE_NOW)
    assert (len(active), [len(items) for items in pending["orchestrator", "t3:orch-fs"].values()]) == (1, [2])


def test_idle_rows_still_share_one_claim_per_generation():
    woken = {}
    poll([IDLE], woken)
    assert poll([{**IDLE, "items": [{"id": 9, "priority": 2, "title": "next"}]}], woken) == []


IDLE_THREAD = (False, False, [])  # mid-run, pending input, message texts


@pytest.fixture
def recipient_stub(monkeypatch):
    """A recipient thread that never acknowledges a send. Yields (sends seen, thread view)."""
    sent, thread = [], [IDLE_THREAD]

    def send(recipient, text):
        sent.append((recipient, re.findall(r"flowstate-wake-[0-9a-f]+", text)))
        return "uncertain", "exit 1"

    monkeypatch.setattr(wake, "send_wake", send)
    monkeypatch.setattr(wake, "read_recipient", lambda recipient: thread[0])
    return sent, thread


# Runs of the real claim, dispatch and retry path. A list of rows is polled together.
@pytest.fixture
def uncertain(tmp_path, recipient_stub):
    state = tmp_path / "wake.woken.json"
    def run(row, claims=None, data=LEDGER, times=10):
        if claims is not None:
            wake.save_woken(state, claims)
        for _ in range(times):
            woken = load_woken(state, wake.unique_object)
            active, pending = plan_wakes(data, row if isinstance(row, list) else [row], woken, WAKE_NOW)
            woken = keep_woken(woken, active, WAKE_NOW, wake.RETENTION_DAYS, wake.MAX_SEEN_KEYS)
            wake.save_woken(state, woken)
            wake.dispatch_wakes(state, woken, pending, STAMP)
        return load_woken(state, wake.unique_object)
    run.sent, run.thread = recipient_stub
    return run


def scripted(monkeypatch, *statuses):
    """Give the next sends these outcomes. Later ones stay uncertain."""
    queue, record = list(statuses), wake.send_wake

    def send(recipient, text):
        unacknowledged = record(recipient, text)
        return (queue.pop(0), "stub") if queue else unacknowledged

    monkeypatch.setattr(wake, "send_wake", send)


def named(sent):
    """How many messages carried each delivery id."""
    return Counter(one for _, ids in sent for one in ids)


@OLD_CLAIMS
@ROWS
def test_unacknowledged_incident_is_sent_twice_in_ten_runs(uncertain, row, claims):
    after = uncertain(row, claims)
    assert [thread for thread, _ in uncertain.sent] == ["orch-fs", "orch-fs"]
    assert uncertain.sent[0] == uncertain.sent[1]
    assert delivery_id(GENERATION) not in named(uncertain.sent)
    assert after.get(GENERATION) == claims.get(GENERATION)


@INCIDENTS
def test_an_incident_after_an_uncertain_idle_wake_is_sent_once(uncertain, monkeypatch, row, later):
    scripted(monkeypatch, "uncertain", "sent", "sent")
    uncertain(IDLE, times=1)
    uncertain(row)
    assert [ids == [delivery_id(GENERATION)] for _, ids in uncertain.sent] == [True, False]
    uncertain(later)
    assert len(uncertain.sent) == 3
    assert set(named(uncertain.sent).values()) == {1}


def test_an_uncertain_subset_then_every_incident_stays_within_each_budget(uncertain):
    uncertain(DELIVERED, {GENERATION: PENDING}, times=1)
    uncertain([DELIVERED, OTHER, QUIET])
    assert sorted(named(uncertain.sent).values()) == [2, 2, 2]
    assert delivery_id(GENERATION) not in named(uncertain.sent)


def test_an_incident_that_disappears_keeps_its_spent_send(uncertain):
    uncertain([DELIVERED, OTHER], times=1)
    uncertain(OTHER)
    uncertain([])
    uncertain([DELIVERED, OTHER])
    assert sorted(named(uncertain.sent).values()) == [2, 2]


def test_a_grouped_send_confirms_every_incident_it_carried(uncertain, monkeypatch):
    scripted(monkeypatch, "sent")
    claims = uncertain([DELIVERED, OTHER, QUIET])
    assert [len(ids) for _, ids in uncertain.sent] == [3]
    assert list(claims.values()) == [STAMP, STAMP, STAMP]


@pytest.mark.parametrize("seen", [None, (False, True, []), (True, False, [])],
                         ids=["recipient-missing", "pending-input", "mid-run"])
@ROWS
def test_unavailable_recipient_is_sent_nothing_and_keeps_its_budget(uncertain, row, seen):
    uncertain(row, times=1)
    uncertain.thread[0] = seen
    uncertain(row)
    assert len(uncertain.sent) == 1
    uncertain.thread[0] = IDLE_THREAD
    uncertain(row)
    assert len(uncertain.sent) == 2


@ROWS
def test_unacknowledged_incident_found_in_readback_is_not_sent_again(uncertain, row):
    uncertain(row, times=1)
    uncertain.thread[0] = (False, False, uncertain.sent[0][1])
    claims = uncertain(row)
    assert (len(uncertain.sent), list(claims.values())) == (1, [STAMP])


@ROWS
def test_sends_that_never_started_use_no_incident_budget(uncertain, monkeypatch, row):
    scripted(monkeypatch, "pending", "pending", "sent")
    claims = uncertain(row)
    assert (len(uncertain.sent), list(claims.values())) == (3, [STAMP])


@ROWS
def test_a_send_that_never_started_keeps_the_earlier_uncertain_send(uncertain, monkeypatch, row):
    scripted(monkeypatch, "uncertain", "pending")
    claims = uncertain(row)
    assert (len(uncertain.sent), [claim["sends"] for claim in claims.values()]) == (3, [2])


@ROWS
def test_a_route_that_alternates_does_not_reset_an_incident_budget(uncertain, row):
    replacement = json.loads(json.dumps(LEDGER).replace("orch-fs", "orch-new"))
    for data in (LEDGER, replacement, LEDGER, replacement):
        uncertain(row, data=data)
    assert [thread for thread, _ in uncertain.sent] == ["orch-fs", "orch-fs", "orch-new", "orch-new"]
