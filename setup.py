#!/usr/bin/env python3
"""One-command setup and preflight for Flowstate and standalone Agent Framework.

    python setup.py --project /path/to/repo        # install into repo/.claude + run preflight
    python setup.py --user [--repo /path/to/repo]  # install into ~/.claude + run preflight
    python setup.py --framework-only [--target ~]  # install Agent Framework only (no orchestration)
    python setup.py --check [--repo .]             # read-only preflight check
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
PREFLIGHT = REPO_ROOT / ".claude" / "skills" / "flowstate" / "tools" / "preflight.py"
AF_INSTALLER = REPO_ROOT / "packages" / "agent-framework" / "install.py"
IGNORE_PATTERNS = shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc")
EXIT_OK = 0
EXIT_BAD_INPUT = 2


def _same_path(src: Path, dst: Path) -> bool:
    return dst.exists() and src.resolve() == dst.resolve()


def _copy_tree(src: Path, dst: Path, dry_run: bool) -> None:
    if _same_path(src, dst):
        print(f"unchanged {src.relative_to(REPO_ROOT)} (already in place)")
        return
    if not dry_run:
        shutil.copytree(src, dst, dirs_exist_ok=True, ignore=IGNORE_PATTERNS)
    print(f"{'would copy' if dry_run else 'copied'} {src.relative_to(REPO_ROOT)} -> {dst}")


def _find_agent_conflicts(src_dir: Path, dst_dir: Path, force: bool) -> list[str]:
    if force:
        return []
    conflicts: list[str] = []
    for agent_file in sorted(src_dir.glob("*.md")):
        dest = dst_dir / agent_file.name
        if dest.exists() and not _same_path(agent_file, dest) and dest.read_bytes() != agent_file.read_bytes():
            conflicts.append(str(dest))
    return conflicts


def _copy_agents(src_dir: Path, dst_dir: Path, force: bool, dry_run: bool) -> list[str]:
    conflicts = _find_agent_conflicts(src_dir, dst_dir, force=force)
    if conflicts:
        return conflicts
    if not dry_run:
        dst_dir.mkdir(parents=True, exist_ok=True)
    for agent_file in sorted(src_dir.glob("*.md")):
        dest = dst_dir / agent_file.name
        if _same_path(agent_file, dest):
            print(f"unchanged {agent_file.relative_to(REPO_ROOT)} (already in place)")
            continue
        if not dry_run:
            shutil.copy2(agent_file, dest)
        print(f"{'would copy' if dry_run else 'copied'} {agent_file.relative_to(REPO_ROOT)} -> {dest}")
    return []


def _run_preflight(repo: Path, skills_dir: Path, agents_dir: Path, config_dir: Path | None, init: bool) -> int:
    cmd = [sys.executable, str(PREFLIGHT), "--repo", str(repo),
           "--skills", str(skills_dir), "--agents", str(agents_dir)]
    if config_dir is not None:
        cmd += ["--config-dir", str(config_dir)]
    if init:
        cmd.append("--init")
    return subprocess.run(cmd, check=False).returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Install Flowstate (or standalone Agent Framework) and run preflight.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--project", type=Path, help="install Flowstate into <project>/.claude and run preflight")
    mode.add_argument("--user", action="store_true", help="install Flowstate into ~/.claude for all projects")
    mode.add_argument("--framework-only", action="store_true", help="install standalone Agent Framework only (no orchestration)")
    mode.add_argument("--check", action="store_true", help="run read-only preflight without copying files")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="target Git repo for --user or --check preflight")
    parser.add_argument("--target", type=Path, default=Path.home(), help="target home directory for --user or --framework-only")
    parser.add_argument("--config-dir", type=Path, default=None, help="Flowstate config directory (default: ~/.flowstate)")
    parser.add_argument("--overrides-dir", type=Path, default=None, help="optional overrides directory for --framework-only")
    parser.add_argument("--profile", default="framework-only", help="Agent Framework profile (default: framework-only)")
    parser.add_argument("--force", action="store_true", help="overwrite differing existing role agent files")
    parser.add_argument("--dry-run", action="store_true", help="print actions without writing files")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.framework_only:
        cmd = [sys.executable, str(AF_INSTALLER), "plan" if args.dry_run else "install",
               "--profile", args.profile, "--target", str(args.target)]
        if args.overrides_dir is not None:
            cmd += ["--overrides-dir", str(args.overrides_dir)]
        rc = subprocess.run(cmd, check=False).returncode
        if rc == EXIT_OK and not args.dry_run:
            return subprocess.run([sys.executable, str(AF_INSTALLER), "check", "--target", str(args.target)], check=False).returncode
        return rc

    if args.check:
        cmd = [sys.executable, str(PREFLIGHT), "--repo", str(args.repo)]
        if args.config_dir is not None:
            cmd += ["--config-dir", str(args.config_dir)]
        return subprocess.run(cmd, check=False).returncode

    claude_dir = (args.project / ".claude") if args.project else (args.target / ".claude")
    repo_for_preflight = args.project if args.project else args.repo
    skills_dst = claude_dir / "skills"
    agents_dst = claude_dir / "agents"

    conflicts = _copy_agents(REPO_ROOT / ".claude" / "agents", agents_dst, force=args.force, dry_run=args.dry_run)
    if conflicts:
        print("Refused to overwrite differing agent files (pass --force to replace):", file=sys.stderr)
        for path in conflicts:
            print(f"  {path}", file=sys.stderr)
        return EXIT_BAD_INPUT

    for skill in ("flowstate", "lead"):
        _copy_tree(REPO_ROOT / ".claude" / "skills" / skill, skills_dst / skill, dry_run=args.dry_run)

    if args.dry_run:
        return EXIT_OK
    return _run_preflight(repo_for_preflight, skills_dst, agents_dst, args.config_dir, init=True)


if __name__ == "__main__":
    sys.exit(main())
