"""The short cache behind GET /__looks/live (#1962): a second call inside the TTL must not recompute.

Run: python -m pytest scripts/test_looks_ttl.py
"""
import json
import sys
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import test_looks_api as api_tests

sys.path.insert(0, api_tests.HERE)
import looks_api  # noqa: E402
import looks_status  # noqa: E402
import looks_snapshot as looks_ttl  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture(autouse=True)
def fresh():
    looks_ttl.clear_cache()
    yield
    looks_ttl.clear_cache()


def counting(result="built"):
    calls = []

    def build():
        calls.append(1)
        return result
    return build, calls


def test_second_call_inside_the_ttl_does_not_recompute(clock):
    build, calls = counting()
    looks_ttl.cached("live", build, ttl=10, clock=clock)
    clock.now += 9
    assert looks_ttl.cached("live", build, ttl=10, clock=clock) == "built"
    assert len(calls) == 1


def test_call_after_the_ttl_recomputes(clock):
    build, calls = counting()
    looks_ttl.cached("live", build, ttl=10, clock=clock)
    clock.now += 10
    looks_ttl.cached("live", build, ttl=10, clock=clock)
    assert len(calls) == 2


def test_a_failure_is_not_cached(clock):
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("ledger busy")
        return "ok"

    with pytest.raises(RuntimeError, match="ledger busy"):
        looks_ttl.cached("live", flaky, ttl=10, clock=clock)
    assert looks_ttl.cached("live", flaky, ttl=10, clock=clock) == "ok"


def test_keys_do_not_share_a_slot(clock):
    first, first_calls = counting("a")
    second, second_calls = counting("b")
    assert looks_ttl.cached("one", first, ttl=10, clock=clock) == "a"
    assert looks_ttl.cached("two", second, ttl=10, clock=clock) == "b"
    assert (len(first_calls), len(second_calls)) == (1, 1)


def test_the_live_route_builds_once_for_two_requests(tmp_path, monkeypatch):
    (tmp_path / "store").mkdir()
    (tmp_path / "store" / "ledger.json").write_text(json.dumps({"items": [], "attempts": {}, "conductors": {}}))
    monkeypatch.setenv("AGENT_CONDUCTOR_DIR", str(tmp_path / "store"))
    import looks_snapshot
    build, calls = counting({"keys": []})
    monkeypatch.setattr(looks_snapshot, "build_live", build)
    sent = []
    monkeypatch.setattr(looks_api, "send_json", lambda handler, status, body: sent.append(body))
    request = SimpleNamespace(path="/__looks/live", headers={"Host": "localhost"})
    looks_api.handle(request, "GET")
    looks_api.handle(request, "GET")
    assert (len(calls), sent) == (1, [{"keys": []}, {"keys": []}])


def test_verdict_files_are_parsed_once_across_projects(tmp_path, monkeypatch):
    sources = looks_status.observer_sources()
    store = tmp_path / "verdicts"
    store.mkdir()
    for name in ("a", "b", "c"):
        (store / (name + ".json")).write_text(json.dumps({"time": "2026-12-01T00:00:00Z", "repo": str(tmp_path)}))
    monkeypatch.setenv("AGENT_LAND_HOME", str(tmp_path))
    parsed = []
    real = sources.json.loads
    monkeypatch.setattr(sources.json, "loads", lambda text, *a, **k: parsed.append(1) or real(text, *a, **k))
    sources.read_verdicts()
    sources.read_verdicts()
    assert len(parsed) == 3

@pytest.mark.parametrize("setting", ["FLOWSTATE_DIR", "AGENT_CONDUCTOR_DIR", "AGENT_LAND_HOME"])
def test_live_cache_isolated_when_a_source_changes(tmp_path, monkeypatch, setting):
    sent = []
    monkeypatch.setattr(looks_ttl, "build_live", lambda: {"keys": [len(sent)]})
    for directory in ("first", "second"):
        monkeypatch.setenv(setting, str(tmp_path / directory))
        request = Mock(path="/__looks/live", headers={"Host": "localhost"}, command="GET", wfile=BytesIO())
        looks_api.handle(request, "GET")
        sent.append((request.send_response.call_args.args[0], json.loads(request.wfile.getvalue())))
    assert sent == [(200, {"keys": [0]}), (200, {"keys": [1]})]
