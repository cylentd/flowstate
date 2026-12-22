"""Ledger key aliases and `rekey` (#711: agent-config -> flowstate).

The ledger holds top-level `aliases: {old: canonical}`. Every command resolves a key through
`canon` before it reads or writes, so an old key finds the same items and registration.
Pure rules on the ledger dict, plus the store-file moves `rekey` needs.
"""
import shutil

from .authority import identify, require_scope_control
from .conductor_registry import LEGACY_HOLD_FLAGS, Fail, is_stale
from .constants import EXIT_INVALID_ITEM, PATH_MARKS
from .scope_keys import canon, scope_key, scope_spelling

WAKE_SUFFIXES = (".url", ".thread", ".task")


def reject_path_key(key):
    """Refuse a path where a ledger key belongs (#1522). `rekey --from` is exempt: legacy path keys exist."""
    if any(mark in key for mark in PATH_MARKS):
        raise Fail(f"repo key '{key}' looks like a path; use the ledger key (for example plush-adventure)",
                   EXIT_INVALID_ITEM)


def _wake_files(store, key):
    return [store / "wake" / f"{key}{s}" for s in WAKE_SUFFIXES if (store / "wake" / f"{key}{s}").exists()]


def _inbox(store, key):
    path = store / "inbox" / key
    return path if path.is_dir() else None


def _counts(data, old, store):
    items = [i for i in data["items"] if any((i.get(field) or "").casefold() == old.casefold()
                                            for field in ("repo", "from"))]
    return {"items": len(items), "conductors": int(old in data["conductors"]),
            "wake": len(_wake_files(store, old)), "inbox": int(_inbox(store, old) is not None)}


def _has_source(data, key, counts):
    return (any(counts.values()) or key in (data.get("aliases") or {}).values()
            or any(entry.get("scope") == key for entry in (data.get("settled") or {}).values()))


def _check_target(data, new, store):
    taken = any(new.casefold() in (scope_key(data, i["repo"]), scope_key(data, i.get("from")))
                for i in data["items"])
    entry = data["conductors"].get(new) or {}
    if taken or (entry and (not is_stale(entry.get("seen")) or any(entry.get(k) for k in LEGACY_HOLD_FLAGS))):
        raise Fail(f"{new} already has items or a live or held registration; rekey refuses to merge", 2)
    if _wake_files(store, new) or _inbox(store, new):
        raise Fail(f"{new} already has wake files or an inbox in the store; rekey refuses to merge", 2)


def _leftover_moves(counts):
    """True when the ledger no longer holds old but wake files or an inbox do: an earlier run saved
    the ledger and then failed to move them. A re-run finishes those moves."""
    return not counts["items"] and not counts["conductors"] and bool(counts["wake"] or counts["inbox"])


def rekey(data, old, new, store, path=None, dry_run=False):
    """Move key old to new in the ledger dict. Returns the counts. A dry run changes nothing.
    The caller saves the ledger, then calls move_store_files: the ledger is the source of truth,
    so a failed file move leaves a state a re-run completes."""
    if old.casefold() == new.casefold():
        raise Fail("--from and --to are the same key", 2)
    counts = _counts(data, old, store)
    if dry_run:
        return counts
    aliases = data.get("aliases") or {}
    source = canon(data, old)
    if _leftover_moves(counts) and source.casefold() in (old.casefold(), new.casefold()):
        return counts
    if source.casefold() != old.casefold():
        raise Fail(f"{old} is an alias of {source}; rename {source} instead", 2)
    alias = scope_spelling(aliases, new)
    reverse = alias in aliases and canon(data, alias).casefold() == old.casefold()
    if alias in aliases and not reverse:
        raise Fail(f"{new} already aliases another scope; rekey refuses to merge", 2)
    _check_target(data, new, store)
    if reverse:
        del aliases[alias]
    for item in data["items"]:
        for field in ("repo", "from"):
            if (item.get(field) or "").casefold() == old.casefold():
                item[field] = new
    if old in data["conductors"]:
        entry = data["conductors"].pop(old)
        if path:
            entry["path"] = path
        data["conductors"][new] = entry
        bindings = data.get("coordinator_bindings", {})
        bindings.pop(new, None)
        if old in bindings:
            bindings[new] = bindings.pop(old)
    for entry in (data.get("settled") or {}).values():
        if (entry.get("scope") or "").casefold() == old.casefold():
            entry["scope"] = new
    for hold in (data.get("holds") or {}).values():
        if hold["scope"].casefold() == old.casefold():
            hold["scope"] = new
    for rotation in (data.get("lead_rotations") or {}).values():
        if rotation["scope"].casefold() == old.casefold():
            rotation["scope"] = new
    for alias, target in list(aliases.items()):
        if target.casefold() == old.casefold():
            aliases[alias] = new
    if not reverse:
        aliases[old] = new
    if aliases:
        data["aliases"] = aliases
    else:
        data.pop("aliases", None)
    return counts


def move_store_files(store, old, new):
    """Move old's wake files and inbox to new. Every move is tried; failures are reported together.
    Never overwrites: a destination that exists is a failure."""
    moves = [(src, store / "wake" / f"{new}{src.suffix}") for src in _wake_files(store, old)]
    inbox = _inbox(store, old)
    if inbox:
        moves.append((inbox, store / "inbox" / new))
    errors = []
    for src, dest in moves:
        try:
            if dest.exists():
                raise FileExistsError(f"{dest} already exists")
            shutil.move(str(src), str(dest))
        except OSError as err:
            errors.append(f"{src.name}: {err}")
    if errors:
        raise Fail("ledger rekeyed, but file moves failed (" + "; ".join(errors)
                   + "); fix the cause and re-run the same rekey command to finish them", 1)


def move_item(data, item_id, old, new, dry_run=False):
    """Move one item from key old to key new. No merge check, no alias: new may already hold items.
    Returns the counts printed by rekey."""
    found = [i for i in data["items"] if i["id"] == item_id]
    if not found:
        raise Fail(f"no item with id {item_id}", EXIT_INVALID_ITEM)
    if scope_key(data, found[0]["repo"]) != scope_key(data, old):
        raise Fail(f"item {item_id} is not under key '{old}' (it is under '{found[0]['repo']}')", EXIT_INVALID_ITEM)
    if not dry_run:
        found[0]["repo"] = canon(data, new)
    return {"items": 1}


def rekey_spellings(data, old, new):
    # A retry addresses physical files by the previous spelling, even after the ledger has moved.
    source = scope_spelling(data.get("aliases") or {}, scope_spelling(data["conductors"], old))
    return source, scope_spelling(data["conductors"], new)


def register(sub, locked, load, save, store_dir):
    """Add the `rekey` subcommand to the CLI parser."""
    from .ledger_move import authorize_move  # It reads holds, which resolve keys through this module.

    def run_rekey(args):
        reject_path_key(args.to)
        if args.item is not None:
            if args.path is not None:
                raise Fail("--path cannot be used with --item", 2)
            if args.skip_empty:
                raise Fail("--skip-empty cannot be used with --item", 2)
            if args.dry_run:
                counts = move_item(load(), args.item, args.from_, args.to, dry_run=True)
            else:
                with locked():
                    data = load()
                    if item := next((row for row in data["items"] if row["id"] == args.item), None):
                        authorize_move(data, item, canon(data, args.to))
                    counts = move_item(data, args.item, args.from_, args.to)
                    save(data)
        elif args.dry_run:  # read-only: no lock file, no store directory
            data = load()
            old, new = rekey_spellings(data, args.from_, args.to)
            counts = rekey(data, old, new, store_dir(), args.path, True)
        else:
            with locked():
                data = load()
                store = store_dir()
                old, new = rekey_spellings(data, args.from_, args.to)
                caller = identify(data)
                for key in (old, new):
                    require_scope_control(data, caller, key, f"rename {key}")
                counts = _counts(data, old, store) if args.skip_empty else None
                if counts is None or _has_source(data, old, counts):
                    counts = rekey(data, old, new, store, args.path)
                    save(data)
                    move_store_files(store, old, new)
        for name, number in counts.items():
            print(f"{name} {number}")

    rk = sub.add_parser("rekey", help="rename a ledger key: items, registration, wake files, inbox; keeps an alias")
    rk.add_argument("--from", dest="from_", required=True)
    rk.add_argument("--to", required=True)
    rk.add_argument("--item", type=int, help="move only this item id from --from to --to; --to may already hold items")
    rk.add_argument("--path", help="the registration's new repo folder")
    rk.add_argument("--dry-run", action="store_true", help="print counts, change nothing")
    rk.add_argument("--skip-empty", action="store_true", help="leave the ledger unchanged if the source key is unused")
    rk.set_defaults(func=run_rekey)
