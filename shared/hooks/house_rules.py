"""Whether this user chose the house rules: the strict checks that bind every session in every project.

`install.py` records the choice in `install.extras` of ~/.flowstate/config.json. Without the house rules, a session
outside Flowstate is left alone. A registered Lead and a worker keep their limits either way.
"""
import json
import os

RULES = "rules"


def on(home=None):
    """True unless a saved choice leaves them out, so an older install or an unreadable config keeps the checks."""
    path = os.path.join(home or os.path.expanduser("~"), ".flowstate", "config.json")
    try:
        with open(path, encoding="utf-8-sig") as stream:
            extras = json.load(stream)["install"]["extras"]
    except (OSError, ValueError, KeyError, TypeError):
        return True
    return not isinstance(extras, list) or RULES in extras
