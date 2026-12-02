"""Public schema names, and the legacy spellings an older ledger holds.

Older releases stored `needs-david` for an item waiting on the user and `david` as the chain-root
mark. load() reads either spelling as the neutral name below, so every rule compares one spelling.
The CLI still accepts the legacy spellings on input (`--state needs-david`, `hello --david`).

What save() writes depends on who created the ledger, so an older release can keep reading it:
- A ledger this release creates carries SPELLING_KEY = NEUTRAL and stores the neutral names.
- A ledger without that key (an older release created it) stores the legacy spellings, for old
  and new records alike, and gains no new top-level key. Nothing migrates it in place.
Older releases keep unknown top-level keys when they save, so the mark survives a mixed-version write.
"""
import copy

ASK_STATE = "needs-user"
LEGACY_ASK_STATE = "needs-david"
ROOT_MARK = "user"
LEGACY_ROOT_MARK = "david"
REGISTRIES = ("conductors", "coordinators", "settled")
SPELLING_KEY = "spelling"
NEUTRAL = "neutral"


def canon_state(state):
    """The in-memory spelling of a state given on the command line."""
    return ASK_STATE if state == LEGACY_ASK_STATE else state


def new_ledger():
    """An empty ledger as this release creates it: neutral names on disk."""
    return {"items": [], "conductors": {}, SPELLING_KEY: NEUTRAL}


def _respell(data, ask_from, ask_to, root_from, root_to):
    for item in data.get("items", []):
        if item.get("state") == ask_from:
            item["state"] = ask_to
    for registry in REGISTRIES:
        for entry in (data.get(registry) or {}).values():
            if isinstance(entry, dict) and entry.get("root") == root_from:
                entry["root"] = root_to
    return data


def upgrade(data):
    """Read legacy item states and root marks as the neutral names, in place."""
    return _respell(data, LEGACY_ASK_STATE, ASK_STATE, LEGACY_ROOT_MARK, ROOT_MARK)


def stored_form(data):
    """What save() writes: data itself for a neutral ledger, else a copy in the legacy spellings."""
    if data.get(SPELLING_KEY) == NEUTRAL:
        return data
    return _respell(copy.deepcopy(data), ASK_STATE, LEGACY_ASK_STATE, ROOT_MARK, LEGACY_ROOT_MARK)
