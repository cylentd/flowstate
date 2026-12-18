"""is_stale judges a `seen` stamp against an injectable clock (default: the real UTC clock)."""
import sys
from datetime import datetime, timedelta, timezone

import pytest
from _fresh_helpers import FLOWSTATE

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate_core.conductor_registry import CONDUCTOR_STALE, is_stale  # noqa: E402

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("age_seconds,expected", [
    (CONDUCTOR_STALE - 1, False),
    (CONDUCTOR_STALE + 1, True),
])
def test_is_stale_uses_the_given_clock(age_seconds, expected):
    seen = (NOW - timedelta(seconds=age_seconds)).isoformat()
    assert is_stale(seen, now=NOW) is expected


def test_is_stale_defaults_to_the_real_clock():
    fresh = datetime.now(timezone.utc).isoformat()
    assert is_stale(fresh) is False
    assert is_stale("2000-01-01T00:00:00Z") is True


def test_unparseable_stamp_is_stale():
    assert is_stale("not a date", now=NOW) is True
