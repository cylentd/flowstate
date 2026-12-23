"""An Orchestrator launched by the EA must bind its wake, or its entry check fails (#2116)."""
import json

import pytest

from _ea_helpers import host_ids, launched, mapped, portfolio  # noqa: F401
from flowstate_core import wake_binding

KEY = wake_binding.orchestrator_key("t3:fresh")


@pytest.fixture
def registered(mapped, tmp_path):  # noqa: F811
    config = tmp_path / ".flowstate" / "config.json"
    config.parent.mkdir(exist_ok=True)
    config.write_text(json.dumps({"looks_url": "https://example.test/looks/"}), encoding="utf-8")
    mapped.edit(lambda data: data["coordinators"]["t3:orch"].update(seen="2000-01-01T00:00:00Z"))
    _, register = launched(mapped)
    mapped.registration = mapped(*register, *host_ids("app"), thread="ea")
    return mapped


def bind(world):
    wake = world.store / "wake"
    wake.mkdir(exist_ok=True)
    for suffix, text in (("thread", "fresh"), ("url", "https://relay.t3.codes/x"), ("task", "task-1")):
        (wake / f"{KEY}.{suffix}").write_text(text + "\n", encoding="utf-8")


def test_register_says_the_new_orchestrator_has_no_wake(registered):
    assert (registered.registration.code, f"rebind wake key {KEY}" in registered.registration.err) == (0, True)


def test_the_entry_check_fails_until_the_wake_is_bound(registered):
    done = registered("launch-orchestrator", "receipt", thread="fresh")

    assert (done.code != 0, f"rebind wake key {KEY}" in done.err) == (True, True)


def test_the_entry_check_passes_with_a_bound_wake(registered):
    bind(registered)

    assert json.loads(registered.ok("launch-orchestrator", "receipt", thread="fresh"))["new"] == "t3:fresh"


def test_the_entry_check_can_go_on_without_a_wake_when_asked(registered):
    done = registered.ok("launch-orchestrator", "receipt", "--without-wake", thread="fresh")

    assert json.loads(done)["wake"] == "not bound"
