"""CLI: `install` records what it writes; `uninstall` undoes exactly that. --dry-run prints only.

A file counts as ours only when the manifest records it and its bytes still match. The manifest
is written before any file, so a failed install can be retried or uninstalled.
"""
import argparse
import hashlib
import pathlib
import sys
from dataclasses import dataclass

from app.generate import (DEFAULT_SOURCE, ENCODING, EXIT_BAD_INPUT, EXIT_OK, EXIT_REFUSED,
                          atomic_write_bytes, expected_files, source_label)
from contracts.config import ConfigError
from contracts.manifest import Entry, Manifest, ManifestError, dumps, load_manifest
from core.constants import FRAMEWORK_VERSION
from core.sections import SectionError

STATE_DIR = ".agent-framework"
MANIFEST_NAME = "manifest.json"
BACKUP_DIR = "backups"
CREATE, UPDATE, UNCHANGED, ADOPT = "create", "update", "unchanged", "adopt"
REMOVE, RESTORE, REFUSE = "remove", "restore", "refuse"
NOT_REGULAR = "not a regular file"
FOREIGN = "not installed by this tool; --adopt backs it up and replaces it"
CHANGED = "changed since install; move it away, then re-run"
BAD_BACKUP = "backup is missing or changed"


class SetupError(RuntimeError):
    """A write failed part-way; install can be re-run, or uninstall undoes what happened."""


@dataclass(frozen=True)
class Step:
    action: str
    name: str
    reason: str = ""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def disk_hash(path):
    return sha256(path.read_bytes()) if path.is_file() else None


def manifest_path(out):
    return out / STATE_DIR / MANIFEST_NAME


def backup_path(out, name):
    return out / STATE_DIR / BACKUP_DIR / name


def read_manifest(out):
    path = manifest_path(out)
    return load_manifest(path) if path.is_file() else None


def write(path, data):
    try:
        atomic_write_bytes(path, data)
    except OSError as exc:
        raise SetupError(f"cannot write {path}: {exc.strerror or exc}; re-run install, "
                         f"or uninstall to undo") from exc


def is_ours(entry, current):
    """A missing file is fine; an interrupted run may leave the old, new or backed-up bytes."""
    return current is None or current in (entry.sha256, entry.previous_sha256, entry.backup_sha256)


def is_plain_target(target):
    return not (target.is_symlink() or target.is_dir())


def file_step(target, wanted, entry, adopt):
    name = target.name
    if not is_plain_target(target):
        return Step(REFUSE, name, NOT_REGULAR)
    current = disk_hash(target)
    if current is None:
        return Step(CREATE, name)
    if entry is None:
        return Step(ADOPT, name) if adopt else Step(REFUSE, name, FOREIGN)
    if current == wanted:
        return Step(UNCHANGED, name)
    return Step(UPDATE, name) if is_ours(entry, current) else Step(REFUSE, name, CHANGED)


def undo_step(target, entry):
    """Take back one installed file: restore what it replaced, or remove it."""
    if not is_plain_target(target) or not is_ours(entry, disk_hash(target)):
        return Step(REFUSE, entry.name, CHANGED)
    return Step(RESTORE if entry.backup_sha256 else REMOVE, entry.name)


def install_plan(out, files, old, adopt):
    entries = {e.name: e for e in old.files} if old else {}
    steps = [file_step(out / name, sha256(text.encode(ENCODING)), entries.get(name), adopt)
             for name, text in files.items()]
    steps += [undo_step(out / e.name, e) for name, e in entries.items() if name not in files]
    return steps


def next_entry(step, target, wanted, entry):
    if step.action == UNCHANGED:
        return entry
    current = disk_hash(target)
    kept = entry.backup_sha256 if entry else None
    return Entry(step.name, wanted, current, current if step.action == ADOPT else kept)


def undo_file(out, step):
    """The backup stays until the manifest stops naming it, so an interrupted run can repeat."""
    target = out / step.name
    try:
        if step.action == RESTORE:
            write(target, backup_path(out, step.name).read_bytes())
        else:
            target.unlink(missing_ok=True)
    except OSError as exc:
        raise SetupError(f"cannot undo {target}: {exc.strerror or exc}") from exc


def write_manifest(out, label, created, entries):
    manifest = Manifest(FRAMEWORK_VERSION, label, created,
                        tuple(entries[name] for name in sorted(entries)))
    write(manifest_path(out), dumps(manifest).encode(ENCODING))


def apply_install(out, files, steps, old, label):
    entries = {e.name: e for e in old.files} if old else {}
    created = old.created_dir if old else not out.exists()
    by_name = {s.name: s for s in steps}
    kept = {n: next_entry(by_name[n], out / n, sha256(t.encode(ENCODING)), entries.get(n))
            for n, t in files.items()}
    dropped = [s for s in steps if s.action in (REMOVE, RESTORE)]
    for step in steps:
        if step.action == ADOPT:
            write(backup_path(out, step.name), (out / step.name).read_bytes())
    write_manifest(out, label, created, {**entries, **kept})
    for name, text in files.items():
        if by_name[name].action != UNCHANGED:
            write(out / name, text.encode(ENCODING))
    for step in dropped:
        undo_file(out, step)
    write_manifest(out, label, created, kept)
    for step in dropped:
        backup_path(out, step.name).unlink(missing_ok=True)


def uninstall_plan(out, manifest):
    steps = []
    for entry in manifest.files:
        step = undo_step(out / entry.name, entry)
        backup = backup_path(out, entry.name)
        if step.action == RESTORE and disk_hash(backup) != entry.backup_sha256:
            step = Step(REFUSE, entry.name, BAD_BACKUP)
        steps.append(step)
    return steps


def remove_if_empty(path):
    try:
        path.rmdir()
    except OSError:
        pass  # holds something this tool did not record, or is already gone


def apply_uninstall(out, steps, manifest):
    for step in steps:
        undo_file(out, step)
    manifest_path(out).unlink()
    for entry in manifest.files:
        backup_path(out, entry.name).unlink(missing_ok=True)
    remove_if_empty(out / STATE_DIR / BACKUP_DIR)
    remove_if_empty(out / STATE_DIR)
    if manifest.created_dir:
        remove_if_empty(out)


def report_refusals(steps):
    refused = [s for s in steps if s.action == REFUSE]
    for step in refused:
        print(f"refused: {step.name}: {step.reason}", file=sys.stderr)
    return bool(refused)


def print_steps(steps, last_line):
    for step in steps:
        print(f"{step.action} {step.name}")
    print(last_line)


def run_install(args):
    files = expected_files(args.config, args.source)
    old = read_manifest(args.out)
    steps = install_plan(args.out, files, old, args.adopt)
    if report_refusals(steps):
        return EXIT_REFUSED
    state_line = f"write {STATE_DIR}/{MANIFEST_NAME}"
    if args.dry_run:
        print_steps(steps, f"{state_line}\ndry run: nothing changed")
        return EXIT_OK
    apply_install(args.out, files, steps, old, source_label(args.source))
    print_steps(steps, f"{state_line}\ninstalled framework {FRAMEWORK_VERSION}")
    return EXIT_OK


def run_uninstall(args):
    manifest = read_manifest(args.out)
    if manifest is None:
        print(f"nothing installed in {args.out}")
        return EXIT_OK
    steps = uninstall_plan(args.out, manifest)
    if report_refusals(steps):
        return EXIT_REFUSED
    state_line = f"remove {STATE_DIR}/{MANIFEST_NAME}"
    if args.dry_run:
        print_steps(steps, f"{state_line}\ndry run: nothing changed")
        return EXIT_OK
    apply_uninstall(args.out, steps, manifest)
    print_steps(steps, f"{state_line}\nuninstalled framework {manifest.framework_version}")
    return EXIT_OK


def build_parser():
    parser = argparse.ArgumentParser(prog="python -m app.setup")
    commands = parser.add_subparsers(dest="command", required=True)
    install = commands.add_parser("install", help="write the configured files and a manifest")
    install.add_argument("--config", required=True, type=pathlib.Path)
    install.add_argument("--source", type=pathlib.Path, default=DEFAULT_SOURCE)
    install.add_argument("--adopt", action="store_true",
                         help="back up files this tool did not write, then replace them")
    install.set_defaults(run=run_install)
    uninstall = commands.add_parser("uninstall", help="undo what the manifest records")
    uninstall.set_defaults(run=run_uninstall)
    for command in (install, uninstall):
        command.add_argument("--out", required=True, type=pathlib.Path)
        command.add_argument("--dry-run", action="store_true", help="print the plan; write nothing")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.run(args)
    except (ConfigError, ManifestError, SectionError, SetupError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_BAD_INPUT


if __name__ == "__main__":
    sys.exit(main())
