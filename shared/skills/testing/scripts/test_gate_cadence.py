"""Mutation is an explicit milestone check, never an implicit land check."""
import pytest

import land_gate as gate


CHECKS = [("freeze", "freeze", "gate_check", False), ("mutate", "mutate", "gate_check", True)]


@pytest.fixture
def gate_calls(monkeypatch):
    calls = []

    def recorder(module, function):
        def record(root, base, config):
            calls.append(module)
            return 0, []
        return record

    monkeypatch.setattr(gate, "toplevel", lambda repo: repo)
    monkeypatch.setattr(gate, "resolve", recorder)
    monkeypatch.setattr(gate, "CHECKS", CHECKS)
    return calls


def test_default_land_runs_freeze_without_mutation(gate_calls):
    assert gate.main([]) == 0
    assert gate_calls == ["freeze"]


def test_explicit_milestone_runs_mutation(gate_calls):
    assert gate.main(["--only", "mutate"]) == 0
    assert gate_calls == ["mutate"]


def test_full_gate_includes_mutation(gate_calls):
    assert gate.main(["--full"]) == 0
    assert gate_calls == ["freeze", "mutate"]


def test_explicit_skip_still_wins_over_full(gate_calls):
    assert gate.main(["--full", "--skip", "mutate"]) == 0
    assert gate_calls == ["freeze"]
