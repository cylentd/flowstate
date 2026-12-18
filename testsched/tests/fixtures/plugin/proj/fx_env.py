import os


def test_reads_one_env_var():
    assert os.environ.get("TS_FIXTURE_MODE", "plain") in ("plain", "fast")
