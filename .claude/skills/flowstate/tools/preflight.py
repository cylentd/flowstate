#!/usr/bin/env python3
"""Preflight check and safe initial configuration for Flowstate setups.

    python preflight.py --repo .                    # read-only readiness check
    python preflight.py --repo . --init             # add missing .gitignore rule & default config
    python preflight.py --repo . --json             # machine-readable report

Exits 0 when every required check passes (warnings allowed) and 1 when any
required check fails.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

MIN_PYTHON = (3, 9)
MIN_GIT = (2, 31)
CMD_TIMEOUT_S = 10
CMD_ERROR_RC = 127
EXIT_OK = 0
EXIT_FAIL = 1

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
REQUIRED_SKILLS = ("flowstate", "lead")
REQUIRED_AGENTS = ("builder", "reviewer", "qa")
READ_ONLY_AGENTS = ("reviewer", "qa")
FORBIDDEN_READ_ONLY_TOOLS = frozenset({"Edit", "MultiEdit", "Write", "NotebookEdit", "Agent", "Task"})
WORKTREE_IGNORE_ENTRY = ".claude/worktrees/"
WORKTREE_PROBE = ".claude/worktrees/preflight-probe"
DEFAULT_BRANCH_CANDIDATES = ("origin/main", "origin/master")
AGENT_CLIS = ("claude", "codex")
GIT_VERSION_RE = re.compile(r"(\d+)\.(\d+)")


@dataclass(frozen=True)
class CheckResult:
    name: str
    status: str
    detail: str
    fix: str = ""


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
    for ref in DEFAULT_BRANCH_CANDIDATES:
        check = _run(["git", "rev-parse", "--verify", "--quiet", ref], cwd=repo_root)
        if check.returncode == 0:
            return CheckResult("repo_remote", PASS, f"origin ready ({ref})")
    return CheckResult(
        "repo_remote",
        WARN,
        "origin exists, but neither origin/main nor origin/master is fetched yet",
        "Run `git fetch origin` (or push an initial main branch) before landing.",
    )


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
    resolved_skills = _resolve_dir(skills_dir, repo_root, "skills", home, _has_flowstate_skills)
    resolved_agents = _resolve_dir(agents_dir, repo_root, "agents", home, _has_flowstate_agents)
    results.append(check_skills(resolved_skills))
    results.append(check_agents(resolved_agents))
    results.append(check_config(cfg_dir, init=init))
    results.append(check_ledger_smoke(resolved_skills, repo_root))
    return results


def format_report(results: list[CheckResult]) -> str:
    lines = []
    for r in results:
        lines.append(f"{r.status:4s}  {r.name:16s}  {r.detail}")
        if r.fix and r.status != PASS:
            lines.append(f"      {'':16s}  fix: {r.fix}")
    fails = sum(1 for r in results if r.status == FAIL)
    warns = sum(1 for r in results if r.status == WARN)
    if fails:
        lines.append(f"\nPreflight blocked: {fails} failed, {warns} warning(s). Fix the FAIL item(s) above and re-run.")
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
    parser.add_argument("--json", dest="as_json", action="store_true", help="emit JSON report")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    results = run_preflight(
        repo=args.repo,
        skills_dir=args.skills,
        agents_dir=args.agents,
        config_dir=args.config_dir,
        init=args.init,
    )
    if args.as_json:
        print(json.dumps([asdict(r) for r in results], indent=2))
    else:
        print(format_report(results))
    return EXIT_FAIL if any(r.status == FAIL for r in results) else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
