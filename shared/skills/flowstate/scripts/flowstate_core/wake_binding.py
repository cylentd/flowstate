"""Say so when the look page's wake for a key is bound to another thread than its current one (#2116).

A wake trigger belongs to the thread that made it, so only that thread can rebind it. The CLI cannot
make one; it can name the key to rebind, on every command that moves a Lead or an Orchestrator.
"""
import re

from .looks_links import looks_base
from .store import store_dir


def orchestrator_key(token):
    """The wake key of one Orchestrator thread: `wake/<key>.url` beside the Leads' files."""
    return "orchestrator-" + re.sub(r"[^\w.-]", "-", token.removeprefix("t3:"))


def bound_thread(store, key):
    try:
        return (store / "wake" / f"{key}.thread").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""


def lines(key, token, home=None):
    """One warning when the page is configured and `key`'s wake does not name `token`'s thread."""
    if not token or not token.startswith("t3:") or not looks_base(home):
        return []
    if bound_thread(store_dir(), key) == token.removeprefix("t3:"):
        return []
    return [f"wake not bound: an answer on the page will not start a turn in {token}; rebind wake key {key} "
            "from that thread (adapters/t3-wake.md)"]
