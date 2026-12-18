import glob
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def test_globs_the_items_dir():
    names = sorted(os.path.basename(p) for p in glob.glob(os.path.join(HERE, "data", "items", "*.json")))
    assert names[:2] == ["a.json", "b.json"]
