"""Ledger key aliases and `rekey` (rename a key, keep the old name as an alias).

The ledger holds top-level `aliases: {old: canonical}`. Every command resolves a key through
`canon` before it reads or writes, so an old key finds the same items and registration.
Pure rules on the ledger dict, plus the store-file moves `rekey` needs.
"""
import shutil

from .conductor_registry import Fail, is_stale

WAKE_SUFFIXES = (".url", ".thread")


def canon(data, key):
    """The canonical key for key. Follows alias links; a loop stops at the first repeat."""
    seen = set()
    aliases = data.get("aliases") or {}
    while key in aliases and key not in seen:
        seen.add(key)
        key = aliases[key]
    return key


def _wake_files(store, key):
    return [store / "wake" / f"{key}{s}" for s in WAKE_SUFFIXES if (store / "wake" / f"{key}{s}").exists()]


def _inbox(store, key):
    path = store / "inbox" / key
    return path if path.is_dir() else None


def _counts(data, old, store):
    items = [i for i in data["items"] if old in (i["repo"], i.get("from"))]
    return {"items": len(items), "conductors": int(old in data["conductors"]),
            "wake": len(_wake_files(store, old)), "inbox": int(_inbox(store, old) is not None)}


def _has_source(data, key, counts):
    return (any(counts.values()) or key in (data.get("aliases") or {}).values()
            or any(entry.get("scope") == key for entry in (data.get("settled") or {}).values()))


def _check_target(data, old, new, store):
    taken = [i for i in data["items"] if new in (i["repo"], i.get("from"))]
    live = data["conductors"].get(new)
    if taken or (live and not is_stale(live.get("seen"))):
        raise Fail(f"{new} already has items or a live registration; rekey refuses to merge", 2)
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
    if old == new:
        raise Fail("--from and --to are the same key", 2)
    counts = _counts(data, old, store)
    if dry_run or _leftover_moves(counts):
        return counts
    _check_target(data, old, new, store)
    for item in data["items"]:
        for field in ("repo", "from"):
            if item.get(field) == old:
                item[field] = new
    if old in data["conductors"]:
        entry = data["conductors"].pop(old)
        if path:
            entry["path"] = path
        data["conductors"][new] = entry
    aliases = data.setdefault("aliases", {})
    reverse = aliases.get(new) == old  # undoing an earlier rekey: retire its alias
    if reverse:
        del aliases[new]
    for entry in (data.get("settled") or {}).values():
        if entry.get("scope") == old:
            entry["scope"] = new
    for alias, target in list(aliases.items()):
        if target == old:
            aliases[alias] = new
    if not reverse:
        aliases[old] = new
    if not aliases:
        del data["aliases"]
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


def register(sub, locked, load, save, store_dir):
    """Add the `rekey` subcommand to the CLI parser."""
    def run_rekey(args):
        if args.dry_run:  # read-only: no lock file, no store directory
            counts = rekey(load(), args.from_, args.to, store_dir(), args.path, True)
        else:
            with locked():
                data = load()
                store = store_dir()
                counts = _counts(data, args.from_, store) if args.skip_empty else None
                if counts is None or _has_source(data, args.from_, counts):
                    counts = rekey(data, args.from_, args.to, store, args.path)
                    save(data)
                    move_store_files(store, args.from_, args.to)
        for name, number in counts.items():
            print(f"{name} {number}")

    rk = sub.add_parser("rekey", help="rename a ledger key: items, registration, wake files, inbox; keeps an alias")
    rk.add_argument("--from", dest="from_", required=True)
    rk.add_argument("--to", required=True)
    rk.add_argument("--path", help="the registration's new repo folder")
    rk.add_argument("--dry-run", action="store_true", help="print counts, change nothing")
    rk.add_argument("--skip-empty", action="store_true", help="leave the ledger unchanged if the source key is unused")
    rk.set_defaults(func=run_rekey)
