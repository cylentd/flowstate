"""Synthetic registration authority checks at the in-memory ledger transaction boundary."""
import sys
from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace

import pytest
from _fresh_helpers import FLOWSTATE

sys.path.insert(0, str(FLOWSTATE / "scripts"))
import flowstate  # noqa: E402
from flowstate_core.conductor_registry import Fail, ROOT_MARK, chain_root  # noqa: E402

SCOPE = "fixture-scope"
LEAD = "t3:fixture-lead"
COORDINATOR = "t3:fixture-coordinator"
OTHER = "t3:fixture-additional"
WORKER = "t3:thread:delegated-task:fixture"
STAMP = "2026-12-21T19:00:00Z"
ROOT_COMMANDS = [("hello", "--repo", SCOPE, "--david"), ("orchestrator",)]


@pytest.fixture
def ledger(monkeypatch):
    data = dict(conductors={}, coordinators={}, coordinator_bindings={})
    saved = []
    monkeypatch.setattr(flowstate, "locked", nullcontext)
    monkeypatch.setattr(flowstate, "load", lambda: data)
    monkeypatch.setattr(flowstate, "save", saved.append)
    return data, saved


@pytest.fixture(params=[{"root": ROOT_MARK}, {"predecessor": COORDINATOR}], ids=["direct", "inherited"])
def registered(ledger, request, monkeypatch):
    data, saved = ledger
    data["conductors"][SCOPE] = dict(session=f"Original name {LEAD}", seen="2026-12-21T18:00:00Z",
                                     heartbeat="old-heartbeat", rotate=True, **request.param)
    data["coordinators"][COORDINATOR] = dict(session=COORDINATOR, root=ROOT_MARK, seen=STAMP)
    data["coordinator_bindings"][SCOPE] = COORDINATOR
    monkeypatch.setenv("T3CODE_THREAD_ID", LEAD.removeprefix("t3:"))
    return data, saved, request.param.get("predecessor", LEAD)


def renewal(session):
    return SimpleNamespace(repo=SCOPE, session=session, owner=False, path=None,
                           heartbeat="new-heartbeat", rotate=False)


def test_renewal_refuses_an_expansion_before_writing(registered):
    data, saved, _ = registered
    before = deepcopy(data)

    with pytest.raises(Fail, match="renewal cannot add T3 identities") as failure:
        flowstate.cmd_hello(renewal(f"{LEAD} {OTHER}"))

    assert failure.value.code == 2
    assert data == before
    assert saved == []
    with pytest.raises(Fail, match="not a known registration"):
        chain_root(data, OTHER)


def test_renewal_keeps_authority_and_binding_when_refreshing_metadata(registered, monkeypatch):
    data, saved, root = registered
    monkeypatch.setattr(flowstate, "now", lambda: STAMP)
    session = f"Renamed Lead {LEAD}"
    expected = dict(data["conductors"][SCOPE], session=session, heartbeat="new-heartbeat", seen=STAMP)

    flowstate.cmd_hello(renewal(session))

    assert saved == [data]
    assert data["conductors"][SCOPE] == expected
    assert data["coordinator_bindings"] == {SCOPE: COORDINATOR}
    assert chain_root(data, LEAD) == root


def root_claim(command, session):
    args = flowstate.build_parser().parse_args([*command, "--session", session])
    args.func(args)


@pytest.mark.parametrize("command", ROOT_COMMANDS, ids=["lead", "orchestrator"])
def test_explicit_root_claim_accepts_the_callers_identity(ledger, command, monkeypatch):
    data, saved = ledger
    monkeypatch.setenv("T3CODE_THREAD_ID", LEAD.removeprefix("t3:"))

    root_claim(command, f"Fixture Owner {LEAD}")

    assert saved == [data]
    assert chain_root(data, LEAD) == LEAD


@pytest.mark.parametrize("command", ROOT_COMMANDS, ids=["lead", "orchestrator"])
@pytest.mark.parametrize("caller,session,reason", [
    (OTHER, LEAD, "own registration"),
    (WORKER, LEAD, "worker thread"),
    ("", WORKER, "worker thread"),
], ids=["different-caller", "worker-caller", "worker-subject"])
def test_explicit_root_claim_refuses_an_ineligible_identity(ledger, command, caller, session, reason, monkeypatch):
    data, saved = ledger
    data["conductors"][SCOPE] = dict(session=COORDINATOR, root=ROOT_MARK, seen=STAMP)
    data["coordinator_bindings"][SCOPE] = COORDINATOR
    before = deepcopy(data)
    monkeypatch.setenv("T3CODE_THREAD_ID", caller.removeprefix("t3:"))

    with pytest.raises(Fail, match=reason) as failure:
        root_claim(command, session)

    assert failure.value.code == 2
    assert data == before
    assert saved == []


def test_chain_refuses_an_ineligible_root_in_saved_data(ledger):
    data, _ = ledger
    data["settled"] = {WORKER: {"root": ROOT_MARK}}

    with pytest.raises(Fail, match="worker thread") as failure:
        chain_root(data, WORKER)

    assert failure.value.code == 2
