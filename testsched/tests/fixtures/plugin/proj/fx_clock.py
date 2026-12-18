import datetime


def test_reads_the_clock():
    assert datetime.datetime.now().year >= 2026
