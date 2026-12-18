import os

HERE = os.path.dirname(os.path.abspath(__file__))


def load_later():
    try:
        with open(os.path.join(HERE, "data", "later.json")) as fh:
            return fh.read()
    except FileNotFoundError:
        return None


def test_a_missing_file_reads_as_none():
    assert load_later() is None
