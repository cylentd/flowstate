"""A module-level cache: the data file is read once, at import, and never again."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

with open(os.path.join(HERE, "data", "cached.json")) as fh:
    ROWS = json.load(fh)
