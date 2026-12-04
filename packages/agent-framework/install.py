#!/usr/bin/env python3
"""Standalone, manifest-driven installer for Agent Framework (zero coordinator dependency).

Supports ECC-style profiles and module filtering (--profile, --with, --without) backed by
validated relative paths, SHA-256 manifest tracking, crash-safe manifest-before-write updates,
verified --adopt backups, symlink refusal, check, and exact uninstall.
"""
import argparse
import fnmatch
import hashlib
import json
import os
import pathlib
import re
import sys

PKG_ROOT = pathlib.Path(__file__).resolve().parent
REPO_ROOT = PKG_ROOT.parents[1]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from adapters.new_file import keep_mode, new_temp  # noqa: E402
from core.constants import FRAMEWORK_VERSION  # noqa: E402

MANIFEST_DIR = PKG_ROOT / "manifests"
MODULES_FILE = MANIFEST_DIR / "install-modules.json"
PROFILES_FILE = MANIFEST_DIR / "install-profiles.json"
STATE_DIR = ".agent-framework"
INSTALL_MANIFEST = "install-manifest.json"
BACKUP_DIR = "backups"
REQUIRED_STRATEGY_HEADING = "### Starting state and setup"
CODEX_POINTER = "~/.agents/skills/testing/framework/strategy.md"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
EXIT_OK = 0
EXIT_FAILED = 1
EXIT_BAD_INPUT = 2
EXIT_REFUSED = 3


class InstallError(ValueError):
    """Invalid manifest, profile, path, or module selection."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_link(path: pathlib.Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def _is_plain(path: pathlib.Path) -> bool:
    return not _is_link(path) and not path.is_dir()


def _disk_hash(path: pathlib.Path) -> str | None:
    if _is_link(path) or path.is_dir() or not path.exists():
        return None
    return _sha256(path.read_bytes())


def _safe_rel(value: object, label: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value or value.startswith("/"):
        raise InstallError(f"invalid {label}: {value!r}")
    pure = pathlib.PurePosixPath(value)
    if pure.is_absolute() or any(part in ("", ".", "..") or ":" in part for part in pure.parts):
        raise InstallError(f"unsafe {label}: {value!r}")
    return pure.as_posix()


def _contained(root: pathlib.Path, rel: str, label: str) -> pathlib.Path:
    clean = _safe_rel(rel, label)
    resolved_root = root.resolve()
    joined = (resolved_root / clean).resolve()
    if not joined.is_relative_to(resolved_root) or joined == resolved_root:
        raise InstallError(f"{label} escapes root: {rel!r}")
    return root / clean


def _atomic_write(path: pathlib.Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = new_temp(path.parent, ".af-", ".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        keep_mode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        pathlib.Path(tmp).unlink(missing_ok=True)
        raise


def _load_json(path: pathlib.Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InstallError(f"cannot read JSON {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise InstallError(f"expected JSON object in {path}")
    return data


def _excluded(rel_parts: tuple[str, ...], patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(part, pat) for part in rel_parts for pat in patterns)


def _render_template(name: str) -> bytes:
    if name != "codex-agents-md":
        raise InstallError(f"unknown generated template: {name}")
    body = (
        "# Agent Framework (generated — do not edit by hand)\n\n"
        "Portable testing and coding standards installed without Flowstate.\n\n"
        f"- Test strategy & atomic starting state: `{CODEX_POINTER}` "
        "(see `Starting state and setup` and section 2).\n"
        "- Rulebook: `~/.agents/skills/testing/framework/rulebook.md` (sections 3.8.1 and 4.7.7).\n"
        "- Page Object Model guide: `~/.agents/skills/testing/framework/POM.md`.\n"
        "- Test planning skill: `~/.agents/skills/test-plan/SKILL.md`.\n"
        "- Testing skill & gates: `~/.agents/skills/testing/SKILL.md`.\n"
    )
    return body.encode("utf-8")


def resolve_modules(profile: str, include: list[str], exclude: list[str],
                    profiles_file: pathlib.Path = PROFILES_FILE,
                    modules_file: pathlib.Path = MODULES_FILE) -> list[str]:
    profiles = _load_json(profiles_file).get("profiles") or {}
    modules_doc = _load_json(modules_file).get("modules") or {}
    if profile not in profiles:
        raise InstallError(f"unknown profile {profile!r}; choose from {', '.join(sorted(profiles))}")
    for name in (*include, *exclude):
        if name not in modules_doc:
            raise InstallError(f"unknown module {name!r}; choose from {', '.join(sorted(modules_doc))}")
    selected = list(profiles[profile]["modules"])
    for name in include:
        if name not in selected:
            selected.append(name)
    excluded_set = set(exclude)
    selected = [m for m in selected if m not in excluded_set]
    ordered, seen, visiting = [], set(), set()

    def add_with_deps(mod: str) -> None:
        if mod in seen:
            return
        if mod in visiting:
            raise InstallError(f"cyclic module dependency involving {mod!r}")
        visiting.add(mod)
        for dep in modules_doc[mod].get("dependsOn", []):
            if dep not in modules_doc:
                raise InstallError(f"module {mod!r} depends on unknown module {dep!r}")
            if dep in excluded_set:
                raise InstallError(f"module {mod!r} depends on excluded module {dep!r}")
            add_with_deps(dep)
        visiting.remove(mod)
        seen.add(mod)
        ordered.append(mod)

    for mod in selected:
        add_with_deps(mod)
    return ordered


def collect_files(modules: list[str], repo_root: pathlib.Path = REPO_ROOT,
                  modules_file: pathlib.Path = MODULES_FILE) -> dict[str, bytes]:
    modules_doc = _load_json(modules_file).get("modules") or {}
    files: dict[str, bytes] = {}
    for mod in modules:
        for entry in modules_doc[mod]["entries"]:
            kind = entry["kind"]
            dest_rel = _safe_rel(entry["dest"], "dest")
            if kind == "generated":
                files[dest_rel] = _render_template(entry["template"])
            elif kind == "file":
                src = _contained(repo_root, entry["source"], "source")
                if not src.is_file() or src.is_symlink():
                    raise InstallError(f"missing source file: {src}")
                files[dest_rel] = src.read_bytes()
            elif kind == "dir":
                src_dir = _contained(repo_root, entry["source"], "source")
                if not src_dir.is_dir() or src_dir.is_symlink():
                    raise InstallError(f"missing source directory: {src_dir}")
                pats = entry.get("exclude", [])
                for path in sorted(src_dir.rglob("*")):
                    rel = path.relative_to(src_dir)
                    if not path.is_file() or path.is_symlink() or _excluded(rel.parts, pats):
                        continue
                    files[_safe_rel((pathlib.PurePosixPath(dest_rel) / rel.as_posix()).as_posix(), "dest")] = path.read_bytes()
            else:
                raise InstallError(f"unsupported entry kind: {kind}")
    return dict(sorted(files.items()))


def _manifest_path(target: pathlib.Path) -> pathlib.Path:
    return target / STATE_DIR / INSTALL_MANIFEST


def _backup_path(target: pathlib.Path, rel: str) -> pathlib.Path:
    return _contained(target / STATE_DIR / BACKUP_DIR, rel, "backup path")


def _validate_hash(value: object, label: str, optional: bool = False) -> str | None:
    if optional and value is None:
        return None
    if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
        raise InstallError(f"invalid {label}: {value!r}")
    return value


def _load_installed(target: pathlib.Path) -> dict | None:
    path = _manifest_path(target)
    if not path.exists() and not path.is_symlink():
        return None
    if not _is_plain(path):
        raise InstallError(f"manifest is not a regular file: {path}")
    data = _load_json(path)
    if data.get("schemaVersion") != 1 or not isinstance(data.get("files"), list):
        raise InstallError(f"invalid install manifest schema: {path}")
    if not isinstance(data.get("modules"), list) or not isinstance(data.get("profile"), str):
        raise InstallError(f"invalid profile/modules in manifest: {path}")
    validated, seen = [], set()
    for item in data["files"]:
        if not isinstance(item, dict):
            raise InstallError("manifest file entry must be an object")
        rel = _safe_rel(item.get("path"), "manifest path")
        if rel in seen:
            raise InstallError(f"duplicate manifest path: {rel}")
        seen.add(rel)
        validated.append({
            "path": rel,
            "sha256": _validate_hash(item.get("sha256"), "sha256"),
            "previousSha256": _validate_hash(item.get("previousSha256"), "previousSha256", optional=True),
            "backupSha256": _validate_hash(item.get("backupSha256"), "backupSha256", optional=True),
        })
    return {"schemaVersion": 1, "frameworkVersion": data.get("frameworkVersion", ""), "profile": data["profile"],
            "modules": list(data["modules"]), "files": validated}


def _is_ours(entry: dict, current: str | None) -> bool:
    return current is None or current in (entry["sha256"], entry.get("previousSha256"), entry.get("backupSha256"))


def _check_backup(target: pathlib.Path, entry: dict) -> str | None:
    bhash = entry.get("backupSha256")
    if not bhash:
        return None
    bpath = _backup_path(target, entry["path"])
    if not _is_plain(bpath) or _disk_hash(bpath) != bhash:
        return "backup is missing or corrupted"
    return None


def _plan_drop(target: pathlib.Path, entry: dict) -> tuple[str, str, str]:
    rel = entry["path"]
    dest = _contained(target, rel, "target path")
    if dest.exists() or dest.is_symlink():
        if not _is_plain(dest):
            return ("refuse", rel, "not a regular file")
        if not _is_ours(entry, _disk_hash(dest)):
            return ("refuse", rel, "modified locally since install")
    bad_backup = _check_backup(target, entry)
    if bad_backup:
        return ("refuse", rel, bad_backup)
    return ("restore" if entry.get("backupSha256") else "remove", rel, "")


def _plan_actions(target: pathlib.Path, wanted: dict[str, bytes], old: dict | None, adopt: bool):
    old_entries = {e["path"]: e for e in (old or {}).get("files", [])}
    actions = []
    for rel, data in wanted.items():
        dest = _contained(target, rel, "target path")
        if dest.is_symlink() or dest.is_dir():
            actions.append(("refuse", rel, "not a regular file"))
            continue
        cur, want, entry = _disk_hash(dest), _sha256(data), old_entries.get(rel)
        if cur is None:
            actions.append(("create", rel, ""))
        elif entry is None:
            actions.append(("adopt", rel, "") if adopt else ("refuse", rel, "foreign file; pass --adopt"))
        elif cur == want:
            actions.append(("unchanged", rel, ""))
        elif _is_ours(entry, cur):
            actions.append(("update", rel, ""))
        else:
            actions.append(("refuse", rel, "modified locally since install"))
    for rel, entry in old_entries.items():
        if rel not in wanted:
            actions.append(_plan_drop(target, entry))
    return actions


def _prune_empty_dirs(root: pathlib.Path) -> None:
    if not root.is_dir() or root.is_symlink():
        return
    for path in sorted(root.rglob("*"), reverse=True):
        if path.is_dir() and not path.is_symlink():
            try:
                path.rmdir()
            except OSError:
                pass
    try:
        root.rmdir()
    except OSError:
        pass


def collect_overrides(overrides_dir: pathlib.Path | None) -> dict[str, bytes]:
    if overrides_dir is None:
        return {}
    overrides_dir = overrides_dir.expanduser()
    if _is_link(overrides_dir) or not overrides_dir.is_dir():
        raise InstallError(f"invalid overrides directory: {overrides_dir}")
    resolved_root = overrides_dir.resolve()
    files: dict[str, bytes] = {}
    for dirpath, dirnames, filenames in os.walk(overrides_dir, followlinks=False):
        dirnames.sort()
        base = pathlib.Path(dirpath)
        for name in dirnames:
            if _is_link(base / name):
                raise InstallError(f"link not allowed in overrides directory: {base / name}")
        for name in sorted(filenames):
            path = base / name
            if _is_link(path):
                raise InstallError(f"link not allowed in overrides directory: {path}")
            rel = _safe_rel(path.relative_to(overrides_dir).as_posix(), "override path")
            if pathlib.PurePosixPath(rel).parts[0].lower() == STATE_DIR.lower():
                raise InstallError(f"override cannot target installer state directory: {rel!r}")
            if not path.resolve().is_relative_to(resolved_root):
                raise InstallError(f"override escapes root: {rel!r}")
            files[rel] = path.read_bytes()
    return files


def run_install(target: pathlib.Path, profile: str, include: list[str], exclude: list[str],
                dry_run: bool, adopt: bool, overrides_dir: pathlib.Path | None = None) -> int:
    modules = resolve_modules(profile, include, exclude)
    wanted = collect_files(modules)
    wanted.update(collect_overrides(overrides_dir))
    old = _load_installed(target)
    actions = _plan_actions(target, wanted, old, adopt)
    for action, rel, reason in actions:
        print(f"{action:9s} {rel}" + (f" ({reason})" if reason else ""))
    if any(a == "refuse" for a, _, _ in actions):
        return EXIT_REFUSED
    if dry_run:
        return EXIT_OK
    old_entries = {e["path"]: e for e in (old or {}).get("files", [])}
    new_entries, dropped_backups = [], []
    # 1. Execute drops (restore/remove) while old manifest still tracks them, and save new backups.
    for action, rel, _ in actions:
        dest = _contained(target, rel, "target path")
        if action == "restore":
            _atomic_write(dest, _backup_path(target, rel).read_bytes())
            dropped_backups.append(rel)
        elif action == "remove":
            dest.unlink(missing_ok=True)
        elif action == "adopt":
            _atomic_write(_backup_path(target, rel), dest.read_bytes())
    # 2. Build and persist manifest BEFORE mutating target files (crash-safe recovery).
    for action, rel, _ in actions:
        if action in ("remove", "restore"):
            continue
        prev = _disk_hash(_contained(target, rel, "target path"))
        kept_backup = (old_entries.get(rel) or {}).get("backupSha256")
        backup_hash = prev if action == "adopt" else kept_backup
        new_entries.append({"path": rel, "sha256": _sha256(wanted[rel]),
                            "previousSha256": prev, "backupSha256": backup_hash})
    manifest = {"schemaVersion": 1, "frameworkVersion": FRAMEWORK_VERSION, "profile": profile,
                "modules": modules, "files": sorted(new_entries, key=lambda e: e["path"])}
    _atomic_write(_manifest_path(target), (json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
    # 3. Apply create/update/adopt target writes.
    for action, rel, _ in actions:
        if action in ("create", "update", "adopt"):
            _atomic_write(_contained(target, rel, "target path"), wanted[rel])
    # 4. Remove obsolete backups only after the manifest no longer names them.
    for rel in dropped_backups:
        _backup_path(target, rel).unlink(missing_ok=True)
    _prune_empty_dirs(target / STATE_DIR / BACKUP_DIR)
    print(f"installed profile={profile} modules={','.join(modules)} files={len(new_entries)}")
    return EXIT_OK


def run_check(target: pathlib.Path) -> int:
    manifest = _load_installed(target)
    if manifest is None:
        print(f"check failed: missing {_manifest_path(target)}", file=sys.stderr)
        return EXIT_FAILED
    problems = []
    for entry in manifest["files"]:
        path = _contained(target, entry["path"], "manifest path")
        if not path.exists() and not path.is_symlink():
            problems.append(f"missing {entry['path']}")
        elif not _is_plain(path):
            problems.append(f"not a regular file {entry['path']}")
        elif _disk_hash(path) != entry["sha256"]:
            problems.append(f"modified {entry['path']}")
    if "testing-standards" in manifest["modules"]:
        strategy = target / ".agents/skills/testing/framework/strategy.md"
        text = strategy.read_text(encoding="utf-8", errors="replace") if _is_plain(strategy) and strategy.exists() else ""
        if REQUIRED_STRATEGY_HEADING not in text:
            problems.append(f"strategy.md missing '{REQUIRED_STRATEGY_HEADING}'")
    if "codex-pointer" in manifest["modules"]:
        codex = target / ".codex/AGENTS.md"
        text = codex.read_text(encoding="utf-8", errors="replace") if _is_plain(codex) and codex.exists() else ""
        if CODEX_POINTER not in text:
            problems.append(f".codex/AGENTS.md missing pointer {CODEX_POINTER}")
    if problems:
        for item in problems:
            print(f"check failed: {item}", file=sys.stderr)
        return EXIT_FAILED
    print(f"ok: profile={manifest['profile']} files={len(manifest['files'])}")
    return EXIT_OK


def run_uninstall(target: pathlib.Path, dry_run: bool) -> int:
    manifest = _load_installed(target)
    if manifest is None:
        print("nothing installed")
        return EXIT_OK
    steps = [_plan_drop(target, entry) for entry in manifest["files"]]
    for action, rel, reason in steps:
        print(f"{action:9s} {rel}" + (f" ({reason})" if reason else ""))
    if any(a == "refuse" for a, _, _ in steps):
        return EXIT_REFUSED
    if dry_run:
        return EXIT_OK
    for action, rel, _ in steps:
        dest = _contained(target, rel, "target path")
        if action == "restore":
            _atomic_write(dest, _backup_path(target, rel).read_bytes())
        else:
            dest.unlink(missing_ok=True)
    # Remove manifest first, then backups & empty state directories.
    _manifest_path(target).unlink(missing_ok=True)
    for action, rel, _ in steps:
        if action == "restore":
            _backup_path(target, rel).unlink(missing_ok=True)
    _prune_empty_dirs(target / STATE_DIR)
    print(f"uninstalled {len(steps)} managed file(s)")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Selective standalone installer for Agent Framework.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "install"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--profile", default="framework-only")
        cmd.add_argument("--with", dest="include", action="append", default=[])
        cmd.add_argument("--without", dest="exclude", action="append", default=[])
        cmd.add_argument("--target", type=pathlib.Path, default=pathlib.Path.home())
        cmd.add_argument("--dry-run", action="store_true")
        cmd.add_argument("--adopt", action="store_true")
        cmd.add_argument("--overrides-dir", type=pathlib.Path, default=None,
                         help="optional user overlay directory (e.g. ~/.flowstate/overrides) layered over the profile")
    for name in ("check", "uninstall"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--target", type=pathlib.Path, default=pathlib.Path.home())
        if name == "uninstall":
            cmd.add_argument("--dry-run", action="store_true")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "plan":
            return run_install(args.target, args.profile, args.include, args.exclude, True, args.adopt, args.overrides_dir)
        if args.command == "install":
            return run_install(args.target, args.profile, args.include, args.exclude, args.dry_run, args.adopt, args.overrides_dir)
        if args.command == "check":
            return run_check(args.target)
        return run_uninstall(args.target, args.dry_run)
    except InstallError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_BAD_INPUT


if __name__ == "__main__":
    sys.exit(main())
