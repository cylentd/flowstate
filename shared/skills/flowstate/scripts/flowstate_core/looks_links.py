"""#1499: a reply that names an open needs-david ask carries that ask's looks link."""
import os
import re
from pathlib import Path

from .conductor_registry import Fail, is_coordinator, is_stale
from .constants import LOOKS_CONFIG_KEYS
from .ledger_brief import is_open_question
from .store import read_user_config

# `#123` or a backticked `123 a` choice; the Lead reply guard parses the same references.
ITEM_REF = re.compile(r"#(\d+)\b|`(\d+) [a-z]\b")
UNSET_FIX = ("set `link_url` (or `looks_url`) in ~/.flowstate/config.json to the Flowstate page address, "
             "the address the Flowstate page is served at, ending in /looks/")
UNSET_REASON = ("Your reply names open ask(s) {ids}, but no looks link base is configured, so the link "
                "cannot be built and the user cannot answer. Fix: " + UNSET_FIX + ". Then put "
                "<base>#<id> for each ask in the reply.")
MISSING_REASON = ("Your reply names open ask(s) without the looks link the user needs to answer. Paste "
                  "these lines into the reply:\n{lines}")


# A bare number counts as naming an ask for the link check only (a false block is fine, a silent pass is not).
BARE_ID = re.compile(r"(?<![\w.])(\d+)\b")


def referenced_items(reply: str) -> set[str]:
    return {a or b for a, b in ITEM_REF.findall(reply)}


def named_asks(reply: str) -> set[str]:
    return referenced_items(reply) | set(BARE_ID.findall(reply))


def looks_base(home=None) -> str:
    """The configured link base (`link_url`, else `looks_url`), or "" when unset or unreadable."""
    try:
        config = read_user_config(home or Path(os.path.expanduser("~")))
    except Fail:
        return ""
    return next((str(config[key]).strip() for key in LOOKS_CONFIG_KEYS if str(config.get(key) or "").strip()), "")


def looks_link(base: str, item_id) -> str:
    return f"{base.rstrip('/')}/#{item_id}"


def missing_links(reply: str, items: list[dict], base: str) -> list[str]:
    """`#id link` lines for each open ask the reply names without its own link. base must be set."""
    named = named_asks(reply)
    lines = []
    for item in items:
        item_id = str(item.get("id"))
        if not is_open_question(item) or item_id not in named:
            continue
        link = looks_link(base, item_id)
        if not re.search(re.escape(link) + r"(?!\d)", reply):
            lines.append(f"#{item_id} {link}")
    return sorted(lines, key=lambda line: int(line[1:].split()[0]))


def unlinked_reason(reply: str, items: list[dict], base: str) -> str | None:
    """The block reason when the reply names an open ask without its link, else None."""
    open_ids = sorted({int(i["id"]) for i in items if is_open_question(i)} & {int(n) for n in named_asks(reply)})
    if not open_ids:
        return None
    if not base:
        return UNSET_REASON.format(ids=", ".join(f"#{n}" for n in open_ids))
    missing = missing_links(reply, items, base)
    return MISSING_REASON.format(lines="\n".join(missing)) if missing else None


def is_live_coordinator(data: dict, thread: str) -> bool:
    """A current, non-stale, unsettled Coordinator thread."""
    token = f"t3:{thread}"
    if not thread or not is_coordinator(data, token) or token in (data.get("settled") or {}):
        return False
    return not is_stale(data["coordinators"][token].get("seen"))
