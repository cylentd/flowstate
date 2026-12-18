"""Upgrade safety for obsolete landing-window callers."""
import json

import pytest
from test_coordinator_rotation import checkout, rotation_cli, saved, stdout  # noqa: F401


@pytest.fixture
def prior_grant(rotation_cli):
    call, path = rotation_cli
    stdout(call("hello", "--repo", "alpha", "--session", "Lead t3:alpha"))
    data = saved(path)
    data["landing_window"] = {"holder": "alpha", "grant_id": "old-grant", "queue": ["beta"]}
    path.write_text(json.dumps(data), encoding="utf-8")
    return call, path


@pytest.mark.parametrize("action", ["status", "claim", "queue", "release"])
def test_AC_1329_3_old_window_caller_stops_without_writing(prior_grant, action):
    call, path = prior_grant
    before = path.read_bytes()

    result = call("window", action, "--repo", "alpha", thread="alpha")

    assert (result.returncode, result.stderr.strip()) == (
        2, "conductor-ledger: the landing window retired. Refresh your landing instructions."
    )
    assert path.read_bytes() == before


def test_AC_1329_3_old_window_does_not_block_alias_change(prior_grant):
    call, _ = prior_grant

    result = call("rekey", "--from", "alpha", "--to", "beta")

    assert result.returncode == 0, result.stderr
