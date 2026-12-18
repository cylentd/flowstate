"""A caller that measured its workers charges that figure, so the same free RAM holds more of them.
Run: python -m pytest testsched/tests/test_claim_workers.py"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_lg_admit import Fake, env, lg_home  # noqa: E402,F401
from testsched import runner  # noqa: E402

RAM_FREE = 9.2      # 1.2 GB above the 8 GB reserve of the 32 GB test machine


@pytest.mark.parametrize("sizes, workers", [({}, 2), ({"ram_per_worker": 0.26}, 4),
                                            ({"ram_per_worker": 0.26, "cpu": 3}, 3)],
                         ids=["class-default", "measured", "capped"])
def test_the_grant_follows_the_sizes_the_caller_gives(sizes, workers):
    claim, granted = runner.claim_workers("land", "x", lg=env(Fake(ram_free=RAM_FREE)), **sizes)
    claim.release()

    assert granted == workers
