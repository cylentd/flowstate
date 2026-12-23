"""Say so when the look page's wake for a key is bound to another thread than its current one (#2116).

A wake trigger belongs to the thread that made it, so only that thread can rebind it. The CLI cannot
make one; it can name the key to rebind, on every command that moves a Lead or an Orchestrator.
"""
import re
import sys

from .conductor_registry import t3_tokens
from .looks_links import looks_base
from .store import store_dir

URL_PREFIX = "https://relay.t3.codes/"  # the T3 relay, the only host the page server posts to (looks_api.py)


def orchestrator_key(token):
    """The wake key of one Orchestrator thread: `wake/<key>.url` beside the Leads' files."""
    return "orchestrator-" + re.sub(r"[^\w.-]", "-", token.removeprefix("t3:"))


def first_line(path):
    """The file's first line, or "" when it is missing or unreadable."""
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return handle.readline().strip()
    except (OSError, UnicodeError):
        return ""


def usable(store, key, thread):
    """The binding names this thread, has a relay URL to post to and the task that owns the URL."""
    wake = store / "wake"
    return (first_line(wake / f"{key}.thread") == thread and first_line(wake / f"{key}.url").startswith(URL_PREFIX)
            and bool(first_line(wake / f"{key}.task")))


def lines(key, token, home=None):
    """One warning when the page is configured and `key` has no usable wake for `token`'s thread."""
    if not token or not token.startswith("t3:") or not looks_base(home):
        return []
    if usable(store_dir(), key, token.removeprefix("t3:")):
        return []
    return [f"wake not bound: an answer on the page will not start a turn in {token}; rebind wake key {key} "
            "from that thread (adapters/t3-wake.md)"]


def warn(key, session):
    """Print the warning for each T3 thread in `session` to stderr."""
    for token in sorted(t3_tokens(session)):
        for line in lines(key, token):
            print(line, file=sys.stderr)
