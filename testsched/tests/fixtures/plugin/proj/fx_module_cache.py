from helper import ROWS


def test_reads_only_the_import_time_cache():
    assert ROWS == [1, 2, 3]
