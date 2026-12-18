import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def test_reads_a_data_file():
    with open(os.path.join(HERE, "data", "read.json")) as fh:
        assert json.load(fh) == {"n": 1}
