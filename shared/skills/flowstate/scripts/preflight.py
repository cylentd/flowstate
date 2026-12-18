#!/usr/bin/env python3
"""Preflight check and safe initial configuration for Flowstate setups.

    python preflight.py --repo .                    # read-only readiness check
    python preflight.py --repo . --init             # add missing .gitignore rule & default config
    python preflight.py --repo . --json             # machine-readable report
    python preflight.py --repo . --dispatch         # T3 dispatch preflight anchored on origin/main

Exits 0 when every required check passes (warnings allowed) and 1 when any
required check fails.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore[assignment]

MIN_PYTHON = (3, 9)
MIN_GIT = (2, 31)
CMD_TIMEOUT_S = 10
CMD_ERROR_RC = 127
EXIT_OK = 0
EXIT_FAIL = 1
SHORT_SHA_LEN = 12

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
REQUIRED_SKILLS = ("flowstate", "lead")
REQUIRED_AGENTS = ("builder", "reviewer", "qa")
READ_ONLY_AGENTS = ("reviewer", "qa")
FORBIDDEN_READ_ONLY_TOOLS = frozenset({"Edit", "MultiEdit", "Write", "NotebookEdit", "Agent", "Task"})
WORKTREE_IGNORE_ENTRY = ".claude/worktrees/"
WORKTREE_PROBE = ".claude/worktrees/preflight-probe"
DEFAULT_BRANCH_CANDIDATES = (
    ("refs/remotes/origin/main", "origin/main"),
    ("refs/remotes/origin/master", "origin/master"),
)
LOCAL_BRANCH_CANDIDATES = (("refs/heads/main", "main"), ("refs/heads/master", "master"))
DISPATCH_ISOLATION_WORKTREE = "worktree"
DISPATCH_ISOLATION_SHARED = "shared"
DISPATCH_ISOLATION_MODES = (DISPATCH_ISOLATION_WORKTREE, DISPATCH_ISOLATION_SHARED)
AGENT_CLIS = ("claude", "codex")
GIT_VERSION_RE = re.compile(r"(\d+)\.(\d+)")

# Static context-bloat thresholds for always-loaded instruction/rule files.
# Token estimate uses ceil(bytes / 4) as a conservative per-turn token tax heuristic.
CONTEXT_BLOAT_BYTES_PER_TOKEN = 4
CONTEXT_BLOAT_WARN_TOTAL_BYTES = 32_768  # ~8,192 tokens/turn
CONTEXT_BLOAT_WARN_FILE_BYTES = 16_384   # ~4,096 tokens/turn for a single file
CONTEXT_BLOAT_TOP_OFFENDERS = 5

REPO_ALWAYS_LOADED_FILES = (
    "AGENTS.md",
    "AGENTS.override.md",
    "CLAUDE.md",
    "CLAUDE.local.md",
    ".claude/CLAUDE.md",
    ".cursorrules",
    ".github/copilot-instructions.md",
)
REPO_ALWAYS_LOADED_RULE_DIRS = (
    ".claude/rules",
    ".agents/rules",
)
GLOBAL_ALWAYS_LOADED_FILES = (
    ".claude/CLAUDE.md",
    ".codex/AGENTS.md",
    ".codex/AGENTS.override.md",
    ".agents/AGENTS.md",
)
GLOBAL_ALWAYS_LOADED_RULE_DIRS = (
    ".claude/rules",
    ".agents/rules",
)


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: str
    detail: str
    fix: str = ""
    data: dict[str, Any] | None = None


def _result_to_dict(result: CheckResult) -> dict[str, Any]:
    out: dict[str, Any] = {
        "name": result.name,
        "status": result.status,
        "detail": result.detail,
        "fix": result.fix,
    }
    if result.data is not None:
        out["data"] = result.data
    return out


def _run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=CMD_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(cmd, CMD_ERROR_RC, "", str(exc))


def check_python(version_info: tuple[int, ...] | None = None) -> CheckResult:
    ver = tuple((version_info or sys.version_info)[:2])
    label = f"Python {ver[0]}.{ver[1]}"
    if ver >= MIN_PYTHON:
        return CheckResult("python", PASS, label)
    req = f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]}"
    return CheckResult("python", FAIL, f"{label} is older than {req}", f"Install Python {req}+ and put it on PATH.")


def check_git() -> CheckResult:
    if not shutil.which("git"):
        return CheckResult("git", FAIL, "git not found on PATH", "Install Git 2.31+ and ensure git is on PATH.")
    res = _run(["git", "--version"])
    match = GIT_VERSION_RE.search(res.stdout or "")
    if res.returncode != 0 or not match:
        return CheckResult("git", FAIL, f"unable to read git version: {(res.stderr or res.stdout).strip()}",
                           "Reinstall Git 2.31+.")
    ver = (int(match.group(1)), int(match.group(2)))
    if ver < MIN_GIT:
        req = f"{MIN_GIT[0]}.{MIN_GIT[1]}"
        return CheckResult("git", FAIL, f"git {ver[0]}.{ver[1]} is older than {req}",
                           f"Upgrade Git to {req}+ for worktree support.")
    return CheckResult("git", PASS, f"git {ver[0]}.{ver[1]}")


def check_agent_cli() -> CheckResult:
    found = [cli for cli in AGENT_CLIS if shutil.which(cli)]
    if found:
        return CheckResult("agent_cli", PASS, f"detected {', '.join(found)}")
    return CheckResult(
        "agent_cli",
        WARN,
        "neither claude nor codex CLI found on PATH",
        "Install Claude Code (claude) or Codex CLI (codex) to run /flowstate sessions.",
    )


def check_repo_git(repo: Path) -> tuple[CheckResult, Path | None]:
    if not repo.is_dir():
        return CheckResult("repo_git", FAIL, f"folder not found: {repo}", "Pass an existing Git repo to --repo."), None
    res = _run(["git", "rev-parse", "--show-toplevel"], cwd=repo)
    if res.returncode != 0 or not res.stdout.strip():
        detail = res.stderr.strip() or f"not a Git repository: {repo}"
        return CheckResult("repo_git", FAIL, detail, "Run `git init` or pass a Git repo path."), None
    return CheckResult("repo_git", PASS, res.stdout.strip()), Path(res.stdout.strip())


def check_repo_remote(repo_root: Path) -> CheckResult:
    remotes = _run(["git", "remote"], cwd=repo_root)
    names = [line.strip() for line in remotes.stdout.splitlines() if line.strip()]
    if "origin" not in names:
        return CheckResult(
            "repo_remote",
            FAIL,
            "no 'origin' remote configured",
            "Add an origin remote (`git remote add origin <url>`) or test against a local bare remote.",
        )
    for full_ref, label in DEFAULT_BRANCH_CANDIDATES:
        check = _run(["git", "rev-parse", "--verify", "--quiet", full_ref], cwd=repo_root)
        if check.returncode == 0:
            return CheckResult("repo_remote", PASS, f"origin ready ({label})")
    return CheckResult("repo_remote", WARN,
                       "origin exists, but neither origin/main nor origin/master is fetched yet",
                       "Run `git fetch origin` (or push an initial main branch) before landing.")


def _norm_path(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def _git_common_dir(path: Path) -> Path | None:
    res = _run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=path)
    if res.returncode != 0 or not res.stdout.strip():
        return None
    return Path(res.stdout.strip()).resolve()


def _is_worktree_dirty(path: Path) -> tuple[bool | None, str]:
    res = _run(["git", "status", "--porcelain"], cwd=path)
    if res.returncode != 0:
        detail = (res.stderr or res.stdout).strip() or "git status failed"
        return None, detail
    entries = [line for line in res.stdout.splitlines() if line.strip()]
    if entries:
        return True, f"{len(entries)} uncommitted path(s)"
    return False, ""


def _resolve_commit(repo_root: Path, ref: str) -> str | None:
    res = _run(["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd=repo_root)
    if res.returncode != 0 or not res.stdout.strip():
        return None
    return res.stdout.strip()


def resolve_dispatch_base(
    repo_root: Path,
    base_ref: str | None = None,
    fetch: bool = False,
) -> tuple[CheckResult, str | None, str | None]:
    """Resolve the dispatch anchor ref, preferring origin/main over local checkout HEAD."""
    remotes = _run(["git", "remote"], cwd=repo_root)
    if remotes.returncode != 0:
        detail = (remotes.stderr or remotes.stdout).strip() or "unable to list git remotes"
        return (
            CheckResult("dispatch_base", FAIL, detail, "Verify repository health with `git remote -v`."),
            None,
            None,
        )
    remote_names = [line.strip() for line in remotes.stdout.splitlines() if line.strip()]
    has_origin = "origin" in remote_names

    if fetch and has_origin:
        fetched = _run(["git", "fetch", "origin"], cwd=repo_root)
        if fetched.returncode != 0:
            err = (fetched.stderr or fetched.stdout).strip() or "git fetch origin failed"
            return (
                CheckResult(
                    "dispatch_base",
                    FAIL,
                    f"git fetch origin failed: {err}",
                    "Check remote connectivity and re-run `git fetch origin`.",
                ),
                None,
                None,
            )

    if base_ref:
        sha = _resolve_commit(repo_root, base_ref)
        if sha:
            return CheckResult("dispatch_base", PASS, f"anchored on {base_ref} ({sha[:SHORT_SHA_LEN]})"), base_ref, sha
        return (
            CheckResult(
                "dispatch_base",
                FAIL,
                f"cannot resolve base ref '{base_ref}'",
                "Fetch the remote or pass a valid commit/ref to --base-ref.",
            ),
            None,
            None,
        )

    if has_origin:
        for full_ref, label in DEFAULT_BRANCH_CANDIDATES:
            sha = _resolve_commit(repo_root, full_ref)
            if sha:
                return CheckResult("dispatch_base", PASS, f"anchored on {label} ({sha[:SHORT_SHA_LEN]})"), label, sha
        return (
            CheckResult(
                "dispatch_base",
                FAIL,
                "remote 'origin' is configured, but neither origin/main nor origin/master resolves to a commit",
                "Run `git fetch origin` (or push an initial main branch) before dispatch.",
            ),
            None,
            None,
        )

    for full_ref, label in LOCAL_BRANCH_CANDIDATES:
        sha = _resolve_commit(repo_root, full_ref)
        if sha:
            return (
                CheckResult(
                    "dispatch_base",
                    WARN,
                    f"anchored on local {label} ({sha[:SHORT_SHA_LEN]}); no 'origin' remote configured",
                    "Configure an 'origin' remote to anchor dispatch on origin/main.",
                ),
                label,
                sha,
            )
    return (
        CheckResult(
            "dispatch_base",
            FAIL,
            "cannot resolve dispatch base: no 'origin' remote and no local main/master branch",
            "Create an initial commit on main or configure an 'origin' remote.",
        ),
        None,
        None,
    )


def check_dispatch_checkout(
    repo_root: Path,
    *,
    isolation: str = DISPATCH_ISOLATION_WORKTREE,
    base_ref: str | None = None,
    base_sha: str | None = None,
) -> CheckResult:
    """Validate Lead checkout readiness for isolated vs shared dispatch."""
    if isolation not in DISPATCH_ISOLATION_MODES:
        return CheckResult(
            "dispatch_checkout",
            FAIL,
            f"unsupported isolation mode: {isolation}",
            f"Use one of: {', '.join(DISPATCH_ISOLATION_MODES)}.",
        )
    dirty, detail = _is_worktree_dirty(repo_root)
    if dirty is None:
        return CheckResult(
            "dispatch_checkout",
            FAIL,
            f"unable to inspect {isolation} checkout cleanliness: {detail}",
            "Inspect repository health with `git status`.",
        )
    anchor = base_ref or (base_sha[:SHORT_SHA_LEN] if base_sha else "unresolved base")
    if base_sha is not None:
        head_sha = _resolve_commit(repo_root, "HEAD")
        if head_sha is None:
            return CheckResult(
                "dispatch_checkout",
                FAIL,
                "unable to resolve Lead checkout HEAD",
                f"Check out {anchor} before dispatch.",
            )
        if head_sha != base_sha:
            return CheckResult(
                "dispatch_checkout",
                FAIL,
                f"Lead checkout HEAD ({head_sha[:SHORT_SHA_LEN]}) does not match {anchor} ({base_sha[:SHORT_SHA_LEN]})",
                f"Fast-forward or reset HEAD to {anchor} (e.g. `git checkout --detach {anchor}`), or pass `--base-ref` if intentionally anchoring on another ref.",
            )
    if isolation == DISPATCH_ISOLATION_WORKTREE:
        if dirty:
            return CheckResult(
                "dispatch_checkout",
                PASS,
                f"isolated worktree dispatch ignores dirty Lead checkout ({detail}; anchor={anchor})",
            )
        return CheckResult(
            "dispatch_checkout",
            PASS,
            f"isolated worktree dispatch ready (anchor={anchor})",
        )
    if dirty:
        return CheckResult(
            "dispatch_checkout",
            FAIL,
            f"non-isolated shared checkout is dirty ({detail})",
            "Clean or commit changes in the shared checkout, or dispatch with --isolation worktree.",
        )
    return CheckResult("dispatch_checkout", PASS, f"shared checkout is clean (anchor={anchor})")


def check_target_worktree(repo_root: Path, target_worktree: Path) -> CheckResult:
    """Validate that a target isolated worktree exists, belongs to the same repo, and is clean."""
    if not target_worktree.is_dir():
        return CheckResult(
            "target_worktree",
            FAIL,
            f"target worktree not found: {target_worktree}",
            "Pass an existing isolated Git worktree to --worktree.",
        )
    inside = _run(["git", "rev-parse", "--is-inside-work-tree"], cwd=target_worktree)
    top = _run(["git", "rev-parse", "--show-toplevel"], cwd=target_worktree)
    if inside.returncode != 0 or inside.stdout.strip() != "true" or top.returncode != 0 or not top.stdout.strip():
        detail = (top.stderr or inside.stderr).strip() or f"not a valid Git worktree: {target_worktree}"
        return CheckResult(
            "target_worktree",
            FAIL,
            detail,
            "Recreate the target worktree with `git worktree add`.",
        )
    target_top = Path(top.stdout.strip())
    if _norm_path(target_top) != _norm_path(target_worktree):
        return CheckResult(
            "target_worktree",
            FAIL,
            f"target worktree path is not a worktree root: {target_worktree}",
            "Pass the root directory of the isolated Git worktree.",
        )
    if _norm_path(target_top) == _norm_path(repo_root):
        return CheckResult(
            "target_worktree",
            FAIL,
            f"target worktree must be distinct from the Lead checkout: {target_worktree}",
            "Pass a separate isolated Git worktree to --worktree.",
        )
    repo_common = _git_common_dir(repo_root)
    target_common = _git_common_dir(target_worktree)
    if repo_common is None or target_common is None or _norm_path(repo_common) != _norm_path(target_common):
        return CheckResult(
            "target_worktree",
            FAIL,
            f"target worktree {target_worktree} does not belong to repository {repo_root}",
            "Pass a worktree created from the same Git repository.",
        )
    dirty, detail = _is_worktree_dirty(target_worktree)
    if dirty is None:
        return CheckResult(
            "target_worktree",
            FAIL,
            f"unable to inspect target worktree cleanliness: {detail}",
            "Inspect the target worktree with `git status`.",
        )
    if dirty:
        return CheckResult(
            "target_worktree",
            FAIL,
            f"target isolated worktree is dirty ({detail}): {target_worktree}",
            "Clean the target worktree or create a fresh isolated worktree.",
        )
    return CheckResult("target_worktree", PASS, f"valid and clean ({target_top})")


def check_lead_rotation() -> CheckResult:
    from flowstate_core import lead_rotation
    from flowstate_core.conductor_registry import Fail

    try:
        blocked = lead_rotation.check_dispatch_gate()
    except Fail as exc:
        return CheckResult("lead_rotation", FAIL, str(exc), "Resolve the ledger lock or rotation state before dispatching.")
    if blocked is not None:
        scope, detail = blocked
        return CheckResult(
            "lead_rotation",
            FAIL,
            detail,
            f"Run `flowstate rotate-lead --repo {scope} prepare` and rotate before dispatching.",
        )
    return CheckResult("lead_rotation", PASS, "no Lead rotation due")


def run_dispatch_preflight(
    repo: Path,
    *,
    isolation: str = DISPATCH_ISOLATION_WORKTREE,
    worktree: Path | None = None,
    base_ref: str | None = None,
    fetch: bool = False,
    home_dir: Path | None = None,
    strict_context_bloat: bool = False,
) -> list[CheckResult]:
    """Run T3 dispatch preflight anchored on origin/main (or local fallback when no remote exists)."""
    git_check = check_git()
    results = [git_check]
    if git_check.status != PASS:
        return results
    repo_res, repo_root = check_repo_git(repo)
    results.append(repo_res)
    if repo_root is None:
        return results
    base_res, resolved_ref, resolved_sha = resolve_dispatch_base(repo_root, base_ref=base_ref, fetch=fetch)
    results.append(base_res)
    results.append(
        check_dispatch_checkout(
            repo_root,
            isolation=isolation,
            base_ref=resolved_ref,
            base_sha=resolved_sha,
        )
    )
    if worktree is not None:
        results.append(check_target_worktree(repo_root, worktree))
    results.append(check_context_bloat(repo_root, home_dir=home_dir, strict=strict_context_bloat))
    results.append(check_lead_rotation())
    return results


def ensure_worktree_gitignore(repo_root: Path) -> bool:
    gitignore = repo_root / ".gitignore"
    existing = gitignore.read_text(encoding="utf-8", errors="replace") if gitignore.is_file() else ""
    lines = [line.strip() for line in existing.splitlines()]
    if WORKTREE_IGNORE_ENTRY in lines or ".claude/worktrees" in lines:
        return False
    prefix = "" if (not existing or existing.endswith("\n")) else "\n"
    gitignore.write_text(f"{existing}{prefix}{WORKTREE_IGNORE_ENTRY}\n", encoding="utf-8")
    return True


def check_worktree_gitignore(repo_root: Path, init: bool) -> CheckResult:
    probe = _run(["git", "check-ignore", "-q", WORKTREE_PROBE], cwd=repo_root)
    if probe.returncode == 0:
        return CheckResult("worktree_ignore", PASS, f"{WORKTREE_IGNORE_ENTRY} is ignored")
    if init:
        ensure_worktree_gitignore(repo_root)
        return CheckResult("worktree_ignore", PASS, f"added {WORKTREE_IGNORE_ENTRY} to .gitignore")
    return CheckResult(
        "worktree_ignore",
        WARN,
        f"{WORKTREE_IGNORE_ENTRY} is not in .gitignore",
        f"Add `{WORKTREE_IGNORE_ENTRY}` to .gitignore (or re-run with --init).",
    )


def detect_test_command(repo_root: Path) -> tuple[str | None, str]:
    testing_json = repo_root / ".testing.json"
    if testing_json.is_file():
        try:
            data = json.loads(testing_json.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cmd = data.get("command") or data.get("test_command")
                if isinstance(cmd, str) and cmd.strip():
                    return cmd.strip(), ".testing.json"
        except (OSError, json.JSONDecodeError):
            pass
    pkg_json = repo_root / "package.json"
    if pkg_json.is_file():
        try:
            data = json.loads(pkg_json.read_text(encoding="utf-8"))
            scripts = data.get("scripts") if isinstance(data, dict) else None
            if isinstance(scripts, dict) and scripts.get("test"):
                return "npm test", "package.json"
        except (OSError, json.JSONDecodeError):
            pass
    if (repo_root / "Cargo.toml").is_file():
        return "cargo test", "Cargo.toml"
    if (repo_root / "go.mod").is_file():
        return "go test ./...", "go.mod"
    if any((repo_root / name).exists() for name in ("pyproject.toml", "pytest.ini", "requirements-dev.txt")):
        return "python -m pytest -q", "python project files"
    if (repo_root / "tests").is_dir() and any((repo_root / "tests").glob("test_*.py")):
        return "python -m pytest -q", "tests/"
    return None, ""


def check_test_command(repo_root: Path) -> CheckResult:
    cmd, source = detect_test_command(repo_root)
    if cmd:
        return CheckResult("test_command", PASS, f"detected `{cmd}` ({source})")
    return CheckResult(
        "test_command",
        WARN,
        "could not auto-detect a test command",
        "Pass your check command to `land.py --check \"<cmd>\"` or document it in AGENTS.md / CLAUDE.md.",
    )


def check_test_strategy_conformance(repo_root: Path) -> CheckResult:
    from flowstate_core.scope_conformance import audit_repo_conformance

    try:
        report = audit_repo_conformance(repo_root)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return CheckResult(
            "test_strategy",
            FAIL,
            f"invalid scope or test-strategy config: {exc}",
            "Fix malformed JSON in flowstate.json, land-lanes.json, or .testing.json and re-run doctor.py.",
        )
    if report is None:
        return CheckResult("test_strategy", PASS, "no scope/lane config; defaults apply")
    counts = report["counts"]
    if counts["fail"]:
        codes = ", ".join(item["code"] for item in report["findings"] if item["severity"] == "fail")
        return CheckResult(
            "test_strategy",
            FAIL,
            f"{counts['fail']} conformance failure(s): {codes}",
            "Run `python shared/skills/testing/scripts/doctor.py --repo .` and apply its remediations.",
        )
    if counts["warn"]:
        codes = ", ".join(item["code"] for item in report["findings"] if item["severity"] == "warn")
        return CheckResult(
            "test_strategy",
            WARN,
            f"{counts['warn']} conformance warning(s): {codes}",
            "Run `python shared/skills/testing/scripts/doctor.py --repo .` to review advisories.",
        )
    return CheckResult("test_strategy", PASS, "fast test-strategy conformance clean")


def estimate_context_tokens(size_bytes: int, bytes_per_token: int = CONTEXT_BLOAT_BYTES_PER_TOKEN) -> int:
    """Estimate per-turn tokens using conservative ceil(bytes / bytes_per_token)."""
    if size_bytes <= 0:
        return 0
    return math.ceil(size_bytes / bytes_per_token)


def _is_within_root(resolved: Path, allowed_root: Path) -> bool:
    try:
        norm_resolved = Path(os.path.normcase(str(resolved)))
        norm_root = Path(os.path.normcase(str(allowed_root)))
        return norm_resolved.is_relative_to(norm_root)
    except (OSError, ValueError):
        return False


def _safe_resolve_instruction_file(candidate: Path, allowed_root: Path) -> tuple[Path | None, str | None]:
    """Resolve candidate safely within allowed_root; never follow out-of-bounds or broken symlinks."""
    try:
        is_link = candidate.is_symlink()
        exists = candidate.exists()
    except OSError as exc:
        return None, f"unreadable path: {exc}"
    if not exists and not is_link:
        return None, None
    if is_link and not exists:
        return None, "broken symlink"
    try:
        resolved = Path(os.path.realpath(str(candidate)))
    except OSError as exc:
        return None, f"unresolvable symlink: {exc}"
    if not resolved.is_file():
        return None, None
    if not _is_within_root(resolved, allowed_root):
        return None, "symlink outside safe root"
    return resolved, None


def _has_non_empty_scope_value(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return bool(value) and all(isinstance(item, str) and bool(item.strip()) for item in value)
    return False


def _frontmatter_has_scope_key(fm_lines: list[str]) -> bool:
    if yaml is None:
        return False
    try:
        parsed = yaml.safe_load("\n".join(fm_lines))
    except (yaml.YAMLError, ValueError):
        return False
    if not isinstance(parsed, dict):
        return False
    return any(
        isinstance(key, str) and key in ("paths", "globs") and _has_non_empty_scope_value(val)
        for key, val in parsed.items()
    )


def _is_path_scoped_rule(path: Path) -> bool:
    """Return True if a rule markdown file has valid YAML frontmatter defining non-empty paths: or globs:."""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            if fh.readline().lstrip("\ufeff").rstrip() != "---":
                return False
            fm_lines: list[str] = []
            for line in fh:
                if line.rstrip() in ("---", "..."):
                    return _frontmatter_has_scope_key(fm_lines)
                fm_lines.append(line.rstrip("\r\n"))
    except OSError:
        return False
    return False


def _is_linked_dir(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    if callable(is_junction) and is_junction():
        return True
    mount_tag = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", None)
    if mount_tag is not None:
        return getattr(os.lstat(str(path)), "st_reparse_tag", 0) == mount_tag
    return False


def _collect_instruction_scope(
    root: Path,
    *,
    scope: str,
    rel_files: tuple[str, ...],
    rel_rule_dirs: tuple[str, ...],
    display_prefix: str,
    seen_realpaths: set[str],
    entries: list[dict[str, Any]],
    skipped_symlinks: list[dict[str, str]],
    max_file_bytes: int,
    bytes_per_token: int,
) -> None:
    if not root.is_dir():
        return
    try:
        allowed_root = Path(os.path.realpath(str(root)))
    except OSError:
        return

    def _record_candidate(candidate: Path, rel_posix: str, *, check_path_scoped: bool = False) -> None:
        display = f"{display_prefix}{rel_posix}"
        resolved, skip_reason = _safe_resolve_instruction_file(candidate, allowed_root)
        if skip_reason is not None:
            skipped_symlinks.append({"path": display, "reason": skip_reason})
            return
        if resolved is None:
            return
        if check_path_scoped and _is_path_scoped_rule(resolved):
            return
        canon_key = os.path.normcase(str(resolved))
        if canon_key in seen_realpaths:
            return
        try:
            size_bytes = resolved.stat().st_size
        except OSError:
            return
        seen_realpaths.add(canon_key)
        entries.append({
            "path": display,
            "scope": scope,
            "bytes": size_bytes,
            "est_tokens": estimate_context_tokens(size_bytes, bytes_per_token),
            "exceeds_file_threshold": size_bytes > max_file_bytes,
        })

    for rel in rel_files:
        _record_candidate(root / rel, rel)

    for rel_dir in rel_rule_dirs:
        rule_dir = root / rel_dir
        try:
            if not rule_dir.exists() and not rule_dir.is_symlink():
                continue
            resolved_dir = Path(os.path.realpath(str(rule_dir)))
            if not _is_within_root(resolved_dir, allowed_root):
                skipped_symlinks.append({"path": f"{display_prefix}{rel_dir}", "reason": "symlink outside safe root"})
                continue
            if not resolved_dir.is_dir():
                if rule_dir.is_symlink():
                    skipped_symlinks.append({"path": f"{display_prefix}{rel_dir}", "reason": "symlink outside safe root"})
                continue
        except OSError:
            continue
        for dirpath, dirnames, filenames in os.walk(str(rule_dir), followlinks=False):
            dirnames.sort()
            current = Path(dirpath)
            for dname in list(dirnames):
                sub = current / dname
                try:
                    is_link = _is_linked_dir(sub)
                    outside = not _is_within_root(Path(os.path.realpath(str(sub))), allowed_root)
                except OSError:
                    dirnames.remove(dname)
                    continue
                if is_link or outside:
                    dirnames.remove(dname)
                    rel_sub = sub.relative_to(root).as_posix()
                    reason = "symlink outside safe root" if outside else "symlinked rule directory skipped"
                    skipped_symlinks.append({"path": f"{display_prefix}{rel_sub}", "reason": reason})
            for fname in sorted(filenames):
                if not fname.lower().endswith(".md"):
                    continue
                fpath = current / fname
                rel_posix = fpath.relative_to(root).as_posix()
                _record_candidate(fpath, rel_posix, check_path_scoped=True)


def audit_context_bloat(
    repo_root: Path,
    *,
    home_dir: Path | None = None,
    include_global: bool = True,
    max_total_bytes: int = CONTEXT_BLOAT_WARN_TOTAL_BYTES,
    max_file_bytes: int = CONTEXT_BLOAT_WARN_FILE_BYTES,
    top_n: int = CONTEXT_BLOAT_TOP_OFFENDERS,
    bytes_per_token: int = CONTEXT_BLOAT_BYTES_PER_TOKEN,
) -> dict[str, Any]:
    """Discover and measure always-loaded instruction/rule files for a repo (and optional user home)."""
    seen_realpaths: set[str] = set()
    entries: list[dict[str, Any]] = []
    skipped_symlinks: list[dict[str, str]] = []

    _collect_instruction_scope(
        Path(repo_root),
        scope="repo",
        rel_files=REPO_ALWAYS_LOADED_FILES,
        rel_rule_dirs=REPO_ALWAYS_LOADED_RULE_DIRS,
        display_prefix="",
        seen_realpaths=seen_realpaths,
        entries=entries,
        skipped_symlinks=skipped_symlinks,
        max_file_bytes=max_file_bytes,
        bytes_per_token=bytes_per_token,
    )
    if include_global:
        resolved_home = Path(home_dir) if home_dir is not None else Path.home()
        _collect_instruction_scope(
            resolved_home,
            scope="global",
            rel_files=GLOBAL_ALWAYS_LOADED_FILES,
            rel_rule_dirs=GLOBAL_ALWAYS_LOADED_RULE_DIRS,
            display_prefix="~/",
            seen_realpaths=seen_realpaths,
            entries=entries,
            skipped_symlinks=skipped_symlinks,
            max_file_bytes=max_file_bytes,
            bytes_per_token=bytes_per_token,
        )

    entries.sort(key=lambda item: (-item["bytes"], item["path"]))
    total_bytes = sum(item["bytes"] for item in entries)
    est_tokens = estimate_context_tokens(total_bytes, bytes_per_token)
    exceeds_total = total_bytes > max_total_bytes
    exceeds_file = any(item["exceeds_file_threshold"] for item in entries)
    top_offenders = entries[:max(1, top_n)]

    return {
        "total_bytes": total_bytes,
        "est_tokens": est_tokens,
        "bytes_per_token": bytes_per_token,
        "file_count": len(entries),
        "thresholds": {
            "max_total_bytes": max_total_bytes,
            "max_total_tokens": estimate_context_tokens(max_total_bytes, bytes_per_token),
            "max_file_bytes": max_file_bytes,
            "max_file_tokens": estimate_context_tokens(max_file_bytes, bytes_per_token),
        },
        "exceeds_total": exceeds_total,
        "exceeds_file": exceeds_file,
        "over_budget": exceeds_total or exceeds_file,
        "files": entries,
        "top_offenders": top_offenders,
        "skipped_symlinks": skipped_symlinks,
    }


def _format_offender(item: dict[str, Any]) -> str:
    return f"{item['path']} ({item['bytes']:,} B / ~{item['est_tokens']:,} tok)"


def check_context_bloat(
    repo_root: Path,
    *,
    home_dir: Path | None = None,
    include_global: bool = True,
    max_total_bytes: int = CONTEXT_BLOAT_WARN_TOTAL_BYTES,
    max_file_bytes: int = CONTEXT_BLOAT_WARN_FILE_BYTES,
    top_n: int = CONTEXT_BLOAT_TOP_OFFENDERS,
    strict: bool = False,
) -> CheckResult:
    """Evaluate always-loaded instruction context bloat (PASS within budget, WARN or strict FAIL above)."""
    report = audit_context_bloat(
        repo_root,
        home_dir=home_dir,
        include_global=include_global,
        max_total_bytes=max_total_bytes,
        max_file_bytes=max_file_bytes,
        top_n=top_n,
    )
    total_bytes = report["total_bytes"]
    est_tokens = report["est_tokens"]
    file_count = report["file_count"]
    thresholds = report["thresholds"]
    data = {**report, "strict": strict}

    if not report["over_budget"]:
        if file_count == 0:
            detail = (
                f"0 always-loaded instruction files (0 B / ~0 tok/turn; "
                f"budget <={thresholds['max_total_bytes']:,} B)"
            )
        else:
            largest = _format_offender(report["top_offenders"][0])
            detail = (
                f"{file_count} file(s), {total_bytes:,} B (~{est_tokens:,} tok/turn; "
                f"budget <={thresholds['max_total_bytes']:,} B); largest: {largest}"
            )
        return CheckResult("context_bloat", PASS, detail, data=data)

    reasons: list[str] = []
    if report["exceeds_total"]:
        reasons.append(
            f"total {total_bytes:,} B (~{est_tokens:,} tok/turn) exceeds budget "
            f"{thresholds['max_total_bytes']:,} B (~{thresholds['max_total_tokens']:,} tok/turn)"
        )
    if report["exceeds_file"]:
        over_files = sum(1 for item in report["files"] if item["exceeds_file_threshold"])
        reasons.append(
            f"{over_files} file(s) exceed single-file budget "
            f"{thresholds['max_file_bytes']:,} B (~{thresholds['max_file_tokens']:,} tok)"
        )
    top_summary = ", ".join(_format_offender(item) for item in report["top_offenders"])
    detail = f"{'; '.join(reasons)} across {file_count} file(s); top: {top_summary}"
    fix = (
        "Trim always-loaded instruction files (AGENTS.md, CLAUDE.md, .claude/rules/*) "
        "or move deep guidance into on-demand docs/skills."
    )
    status = FAIL if strict else WARN
    return CheckResult("context_bloat", status, detail, fix, data=data)


def emit_context_bloat_warnings(
    repo_path: str | Path | None,
    stream,
    *,
    home_dir: Path | None = None,
    include_global: bool = True,
) -> dict[str, Any] | None:
    """Emit a non-blocking context-bloat warning on Lead/Coordinator launch or registration."""
    if not repo_path:
        return None
    root = Path(repo_path)
    if not root.is_dir():
        return None
    result = check_context_bloat(root, home_dir=home_dir, include_global=include_global, strict=False)
    if result.status != PASS:
        print(f"context-bloat warning: {result.detail} (fix: {result.fix})", file=stream)
    return result.data


def _has_flowstate_skills(folder: Path) -> bool:
    return any((folder / name / "SKILL.md").is_file() for name in REQUIRED_SKILLS)


def _has_flowstate_agents(folder: Path) -> bool:
    return any((folder / f"{name}.md").is_file() for name in REQUIRED_AGENTS)


def _resolve_dir(explicit: Path | None, repo_root: Path | None, rel: str, home_dir: Path, predicate) -> Path | None:
    if explicit is not None:
        return explicit if explicit.is_dir() else None
    candidates = []
    if repo_root is not None:
        candidates.append(repo_root / ".claude" / rel)
    candidates.append(home_dir / ".claude" / rel)
    for cand in candidates:
        if cand.is_dir() and predicate(cand):
            return cand
    for cand in candidates:
        if cand.is_dir():
            return cand
    return None


def _parse_frontmatter_tools(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if not lines or lines[0].strip() != "---":
        return []
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return []
    fm = lines[1:end_idx]
    raw_items: list[str] = []
    for idx, line in enumerate(fm):
        stripped = line.strip()
        if not stripped.startswith("tools:"):
            continue
        after = stripped.split(":", 1)[1].strip()
        if after:
            cleaned = after.strip("[]")
            raw_items.extend(part.strip() for part in cleaned.split(",") if part.strip())
        else:
            for item_line in fm[idx + 1:]:
                if item_line and not item_line[0].isspace():
                    break
                item = item_line.strip()
                if item.startswith("-"):
                    val = item[1:].strip()
                    if val:
                        raw_items.append(val)
        break
    normalized: list[str] = []
    for item in raw_items:
        unquoted = item.strip().strip("\"'")
        base = unquoted.split("(", 1)[0].strip()
        if base:
            normalized.append(base)
    return normalized


def check_skills(skills_dir: Path | None) -> CheckResult:
    if skills_dir is None:
        return CheckResult(
            "skills",
            FAIL,
            "Flowstate skills folder not found (.claude/skills or ~/.claude/skills)",
            "Run `python setup.py --project <repo>` or `python setup.py --user` to install skills.",
        )
    missing = [name for name in REQUIRED_SKILLS if not (skills_dir / name / "SKILL.md").is_file()]
    if missing:
        return CheckResult(
            "skills",
            FAIL,
            f"missing skill(s) in {skills_dir}: {', '.join(missing)}",
            "Re-run setup to install the flowstate and lead skills.",
        )
    return CheckResult("skills", PASS, f"installed in {skills_dir}")


def check_agents(agents_dir: Path | None) -> CheckResult:
    if agents_dir is None:
        return CheckResult(
            "agents",
            WARN,
            "agents folder not found (.claude/agents or ~/.claude/agents)",
            "Install builder.md, reviewer.md, and qa.md so Claude Code enforces read-only review/QA roles.",
        )
    for role in READ_ONLY_AGENTS:
        role_file = agents_dir / f"{role}.md"
        if not role_file.is_file():
            continue
        tools = set(_parse_frontmatter_tools(role_file))
        leaked = sorted(tools & FORBIDDEN_READ_ONLY_TOOLS)
        if not tools or leaked:
            return CheckResult(
                "agents",
                FAIL,
                f"role {role}.md is missing a read-only tools allowlist (leaked={leaked or 'none'})",
                f"Restore {role}.md from Flowstate so reviewer and qa cannot edit files or dispatch agents.",
            )
    missing = [name for name in REQUIRED_AGENTS if not (agents_dir / f"{name}.md").is_file()]
    if missing:
        return CheckResult(
            "agents",
            WARN,
            f"missing role agent(s) in {agents_dir}: {', '.join(missing)}",
            "Install builder.md, reviewer.md, and qa.md via `python setup.py`.",
        )
    return CheckResult("agents", PASS, f"builder, reviewer, qa verified in {agents_dir}")


def check_config(config_dir: Path, init: bool) -> CheckResult:
    cfg = config_dir / "config.json"
    if cfg.is_file():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return CheckResult("config", FAIL, f"invalid JSON in {cfg}: {exc}", f"Fix or recreate {cfg}.")
        if not isinstance(data, dict):
            return CheckResult("config", FAIL, f"{cfg} must be a JSON object", f"Replace {cfg} with a JSON object.")
        store = data.get("store", "default")
        return CheckResult("config", PASS, f"{cfg} (store={store})")
    if init:
        config_dir.mkdir(parents=True, exist_ok=True)
        cfg.write_text(json.dumps({"store": "repo"}, indent=2) + "\n", encoding="utf-8")
        return CheckResult("config", PASS, f"created {cfg} (store=repo)")
    return CheckResult(
        "config",
        PASS,
        f"optional ({cfg} not present; defaults apply)",
    )


def check_ledger_smoke(skills_dir: Path | None, repo_root: Path | None) -> CheckResult:
    if skills_dir is None:
        return CheckResult("ledger_cli", FAIL, "skipped because skills folder was not found",
                           "Install Flowstate skills first.")
    cli = skills_dir / "flowstate" / "scripts" / "flowstate.py"
    if not cli.is_file():
        return CheckResult("ledger_cli", FAIL, f"missing {cli}", "Reinstall Flowstate skills.")
    res = _run([sys.executable, str(cli), "store-path"], cwd=repo_root)
    if res.returncode != 0:
        err = (res.stderr or res.stdout).strip()
        return CheckResult("ledger_cli", FAIL, f"flowstate.py store-path failed: {err}",
                           "Check Python environment and ~/.flowstate/config.json.")
    return CheckResult("ledger_cli", PASS, f"store-path -> {res.stdout.strip()}")


def run_preflight(
    repo: Path,
    skills_dir: Path | None = None,
    agents_dir: Path | None = None,
    config_dir: Path | None = None,
    init: bool = False,
    home_dir: Path | None = None,
    strict_context_bloat: bool = False,
) -> list[CheckResult]:
    home = home_dir or Path.home()
    cfg_dir = config_dir or (home / ".flowstate")
    git_check = check_git()
    results = [check_python(), git_check, check_agent_cli()]
    repo_root: Path | None = None
    if git_check.status == PASS:
        git_res, repo_root = check_repo_git(repo)
        results.append(git_res)
        if repo_root is not None:
            results.append(check_repo_remote(repo_root))
            results.append(check_worktree_gitignore(repo_root, init=init))
            results.append(check_test_command(repo_root))
            results.append(check_test_strategy_conformance(repo_root))
            results.append(check_context_bloat(repo_root, home_dir=home, strict=strict_context_bloat))
    resolved_skills = _resolve_dir(skills_dir, repo_root, "skills", home, _has_flowstate_skills)
    resolved_agents = _resolve_dir(agents_dir, repo_root, "agents", home, _has_flowstate_agents)
    results.append(check_skills(resolved_skills))
    results.append(check_agents(resolved_agents))
    results.append(check_config(cfg_dir, init=init))
    results.append(check_ledger_smoke(resolved_skills, repo_root))
    return results


def format_report(results: list[CheckResult], *, dispatch: bool = False) -> str:
    lines = []
    for r in results:
        lines.append(f"{r.status:4s}  {r.name:16s}  {r.detail}")
        if r.fix and r.status != PASS:
            lines.append(f"      {'':16s}  fix: {r.fix}")
    fails = sum(1 for r in results if r.status == FAIL)
    warns = sum(1 for r in results if r.status == WARN)
    if fails:
        lines.append(f"\nPreflight blocked: {fails} failed, {warns} warning(s). Fix the FAIL item(s) above and re-run.")
    elif dispatch:
        if warns:
            lines.append(f"\nReady for dispatch with {warns} warning(s).")
        else:
            lines.append("\nReady for dispatch.")
    elif warns:
        lines.append(f"\nReady with {warns} warning(s). Start Claude Code in this repo and type: /flowstate <your goal>")
    else:
        lines.append("\nReady. Start Claude Code in this repo and type: /flowstate <your goal>")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Preflight readiness check for Flowstate.")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="target Git repository (default: current folder)")
    parser.add_argument("--skills", type=Path, default=None, help="explicit skills directory")
    parser.add_argument("--agents", type=Path, default=None, help="explicit agents directory")
    parser.add_argument("--config-dir", type=Path, default=None, help="config directory (default: ~/.flowstate)")
    parser.add_argument("--init", action="store_true", help="add missing .claude/worktrees/ gitignore and default config")
    parser.add_argument("--dispatch", action="store_true",
                        help="run T3 dispatch preflight anchored on origin/main instead of requiring a clean main checkout")
    parser.add_argument("--isolation", choices=DISPATCH_ISOLATION_MODES, default=None,
                        help="dispatch isolation mode (used with --dispatch; default: worktree)")
    parser.add_argument("--worktree", type=Path, default=None,
                        help="target isolated worktree path to validate (used with --dispatch)")
    parser.add_argument("--base-ref", type=str, default=None,
                        help="explicit base ref for dispatch preflight (used with --dispatch)")
    parser.add_argument("--fetch", action="store_true",
                        help="fetch origin before resolving dispatch base (used with --dispatch)")
    parser.add_argument("--strict-context-bloat", action="store_true",
                        help="treat context-bloat threshold violations as FAIL instead of non-blocking WARN")
    parser.add_argument("--json", dest="as_json", action="store_true", help="emit JSON report")
    return parser


def _validate_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    if args.dispatch:
        if args.init:
            parser.error("--init cannot be combined with --dispatch")
        return
    dispatch_only = [
        flag
        for flag, used in (
            ("--isolation", args.isolation is not None),
            ("--worktree", args.worktree is not None),
            ("--base-ref", args.base_ref is not None),
            ("--fetch", args.fetch),
        )
        if used
    ]
    if dispatch_only:
        parser.error(f"{', '.join(dispatch_only)} require --dispatch")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _validate_args(parser, args)
    if args.dispatch:
        results = run_dispatch_preflight(
            repo=args.repo,
            isolation=args.isolation or DISPATCH_ISOLATION_WORKTREE,
            worktree=args.worktree,
            base_ref=args.base_ref,
            fetch=args.fetch,
            strict_context_bloat=args.strict_context_bloat,
        )
    else:
        results = run_preflight(
            repo=args.repo,
            skills_dir=args.skills,
            agents_dir=args.agents,
            config_dir=args.config_dir,
            init=args.init,
            strict_context_bloat=args.strict_context_bloat,
        )
    if args.as_json:
        print(json.dumps([_result_to_dict(r) for r in results], indent=2))
    else:
        print(format_report(results, dispatch=args.dispatch))
    return EXIT_FAIL if any(r.status == FAIL for r in results) else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
