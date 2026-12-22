"""Ledger scope identities, including the aliases left by a rekey."""
from .conductor_registry import Fail
from .constants import EXIT_INVALID_ITEM


def scope_spelling(keys, key):
    """Find the stored spelling and refuse ambiguous case-equivalent keys."""
    matches = [name for name in keys if name.casefold() == key.casefold()]
    if len(matches) > 1:
        raise Fail(f"ambiguous scope {key!r}: {', '.join(sorted(matches))}", EXIT_INVALID_ITEM)
    return matches[0] if matches else key


def resolve_alias(data, key):
    aliases, seen = data.get("aliases") or {}, set()
    while (alias := scope_spelling(aliases, key)) in aliases and alias not in seen:
        seen.add(alias)
        key = aliases[alias]
    return key


def canon(data, key):
    """Resolve aliases, then use the Lead registration's unique spelling if present."""
    if key is None:
        return None
    return scope_spelling(data.get("conductors") or {}, resolve_alias(data, key))


def scope_key(data, key):
    """Compare scope identity even when legacy conductors contain multiple spellings."""
    return resolve_alias(data, key).casefold() if key is not None else None
