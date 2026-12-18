#!/usr/bin/env python3
"""Install Flowstate for one user: skill folders, role agents, opt-in hook notes and a config file.

    python install.py                       # into ~/.claude, config at ~/.flowstate/config.json
    python install.py --store ~/team-ledger --looks-url https://host/flowstate/
    python install.py --target /path/.claude --config-dir /path/.flowstate --dry-run

Copies the flowstate, coordinator and lead skills into <target>/skills and any role agents the
flowstate skill ships into <target>/agents. It never edits settings.json: the hooks are opt-in, so it
writes the snippet and how to merge it to <config-dir>/hooks-snippet.md. An existing config.json is
kept unless --force-config is given. A new config selects store "repo": one ledger per repository.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

SKILLS = ("flowstate", "coordinator", "lead")
DEFAULT_STORE = "repo"  # D2: a new user gets a per-repo ledger; the legacy ~/.agent-conductor is a config choice
SNIPPET_HOME = "$HOME/.claude"  # how settings.snippet.json spells the install target
NOT_INSTALLED = shutil.ignore_patterns("__pycache__", "tests", "test_*.py", ".pytest_cache")
CONFIG_KEYS = ("looks_url", "link_url", "routing_doc", "budget_doc")


def home():
    return Path.home()


def copy_tree(source, dest, dry_run):
    if not dry_run:
        shutil.copytree(source, dest, dirs_exist_ok=True, ignore=NOT_INSTALLED)
    print(f"{'would copy' if dry_run else 'copied'} {source.name} -> {dest}")


def install_skills(source, target, dry_run):
    for name in SKILLS:
        copy_tree(source / name, target / "skills" / name, dry_run)
    agents = source / "flowstate" / "agents"
    if agents.is_dir():
        copy_tree(agents, target / "agents", dry_run)


def hook_instructions(source, target):
    snippet = (source / "flowstate" / "hooks" / "settings.snippet.json").read_text(encoding="utf-8")
    snippet = snippet.replace(SNIPPET_HOME, target.as_posix())
    return ("# Flowstate hooks (opt-in)\n\nFlowstate works without them. They add a conductor greeting,\n"
            "a read cap and a fresh-start guard. To turn them on, merge the `hooks` object below into\n"
            f"`{target / 'settings.json'}`, keeping any hooks already there.\n\n```json\n{snippet.strip()}\n```\n")


def write_hook_notes(source, target, config_dir, dry_run):
    notes = config_dir / "hooks-snippet.md"
    if not dry_run:
        config_dir.mkdir(parents=True, exist_ok=True)
        notes.write_text(hook_instructions(source, target), encoding="utf-8")
    print(f"{'would write' if dry_run else 'wrote'} hook instructions {notes}")


def build_config(args):
    config = {"store": args.store}
    config.update({key: getattr(args, key) for key in CONFIG_KEYS if getattr(args, key)})
    return config


def write_config(args, config_dir):
    path = config_dir / "config.json"
    if path.exists() and not args.force_config:
        print(f"kept existing {path} (pass --force-config to replace it)")
        return
    if not args.dry_run:
        config_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(build_config(args), indent=2) + "\n", encoding="utf-8")
    print(f"{'would write' if args.dry_run else 'wrote'} {path}")


def parse(argv):
    parser = argparse.ArgumentParser(description="Install Flowstate skills, agents, hook notes and user config.")
    parser.add_argument("--target", type=Path, default=home() / ".claude", help="the tool config folder to install into")
    parser.add_argument("--config-dir", type=Path, default=home() / ".flowstate", help="where config.json is written")
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1], help="folder holding the skills")
    parser.add_argument("--store", default=DEFAULT_STORE, help="ledger store: repo, ~/path or an absolute path")
    for key in CONFIG_KEYS:
        parser.add_argument("--" + key.replace("_", "-"), dest=key, help=f"write {key} into the config")
    parser.add_argument("--force-config", action="store_true", help="replace an existing config.json")
    parser.add_argument("--dry-run", action="store_true", help="print what would change and write nothing")
    parser.add_argument("--config-only", action="store_true", help="write only config.json: no skills, agents or hook notes")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse(argv)
    if not args.config_only:
        install_skills(args.source, args.target, args.dry_run)
        write_hook_notes(args.source, args.target, args.config_dir, args.dry_run)
    write_config(args, args.config_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
