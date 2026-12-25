"""Report what a repo, or a root folder of repos, lacks for agentic development. Read-only.

    python readiness.py <repo>                        one repo
    python readiness.py <root> [--skip NAME ...]      every repo directly under a root folder

Exit 1 when any gap is found, 0 when none. It never writes: each gap names its fix, and
SKILL.md section 3 says who applies it and whether Owner's yes is needed.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from collections import namedtuple
from pathlib import Path

HERE = Path(__file__).resolve().parent
# This file sits at <agent-config>/shared/skills/agentic-foundation/scripts/.
AGENT_CONFIG = HERE.parents[3]
sys.path.insert(0, str(HERE.parents[1] / "build-right" / "scripts"))
import scaffold_docs  # noqa: E402

# The land auto-approval list is the source of truth for which folders are repo roots.
sys.path.insert(0, str(AGENT_CONFIG / "shared" / "hooks"))
from git_c_check import REPO_ROOTS  # noqa: E402

# ok=False is a gap and fails the run; ok=True with a detail is information only.
Finding = namedtuple("Finding", "check ok detail fix")

# Tracked files with these suffixes mean the repo has a UI, so PRODUCT.md and DESIGN.md apply.
UI_SUFFIXES = ("*.css", "*.html", "*.tsx", "*.jsx", "*.vue", "*.svelte")
WORKTREE_SUFFIX = "-worktrees"
ROOT_INSTRUCTIONS = ("AGENTS.md", "CLAUDE.md")
TESTING_HEADING = "## Testing"


def _git(repo: Path, *args) -> subprocess.CompletedProcess:
    # --no-optional-locks: never refresh .git/index, so a live session's index.lock is safe.
    return subprocess.run(["git", "--no-optional-locks", "-C", str(repo), *args],
                          capture_output=True, text=True)


def owner_of(url: str) -> str:
    """The account in a remote URL (https://host/<owner>/repo or git@host:<owner>/repo), lowercased."""
    m = re.match(r"^(?:[a-z+]+://[^/]+/|[^@\s]+@[^:]+:)([^/]+)/", url.strip(), re.IGNORECASE)
    return m.group(1).lower() if m else ""


def _origin(repo: Path) -> str:
    result = _git(repo, "remote", "get-url", "origin")
    return result.stdout.strip() if result.returncode == 0 else ""


def default_owner() -> str:
    """Owner's account: the owner of agent-config's own origin."""
    return owner_of(_origin(AGENT_CONFIG))


def _norm(path) -> str:
    return os.path.normcase(os.path.realpath(str(path)))


def _is_link(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def has_ui(repo: Path) -> bool:
    return bool(_git(repo, "ls-files", "--", *UI_SUFFIXES).stdout.strip())


def _agents_md(repo: Path) -> Finding:
    if scaffold_docs.legacy_claude(repo):
        return Finding("agents-md", False, "CLAUDE.md holds the instructions",
                       f"move them to AGENTS.md; CLAUDE.md keeps one line, {scaffold_docs.IMPORT_LINE}")
    if not (repo / "AGENTS.md").is_file():
        return Finding("agents-md", False, "no AGENTS.md", "build-right scaffold_docs.py <repo>")
    return Finding("agents-md", True, "", "")


def _lifecycle(repo: Path, ui: bool) -> Finding:
    problems = scaffold_docs.check(repo, ui)
    if problems:
        return Finding("lifecycle-docs", False, "; ".join(problems),
                       "scaffold_docs.py <repo>, then fill every FILL: line")
    return Finding("lifecycle-docs", True, "UI documents included" if ui else "", "")


def _testing_section(repo: Path) -> Finding:
    text = ""
    for name in ("AGENTS.md", "CLAUDE.md"):
        path = repo / name
        if path.is_file():
            text += path.read_text(encoding="utf-8", errors="replace")
    ok = any(line.strip() == TESTING_HEADING for line in text.splitlines())
    return Finding("testing-section", ok, "" if ok else f"no '{TESTING_HEADING}' section",
                   "" if ok else "testing skill: scaffold_testing.py --stack python|node")


def _conductor(repo: Path) -> Finding:
    """Information only: the ledger gains an entry the first time a conductor says hello."""
    cli = HERE.parents[1] / "flowstate" / "scripts" / "flowstate.py"
    try:
        store = subprocess.check_output([sys.executable, "-X", "utf8", str(cli), "store-path"], cwd=repo,
                                        stderr=subprocess.DEVNULL, encoding="utf-8").strip()
        data = json.loads((Path(store) / "ledger.json").read_text(encoding="utf-8"))
        known = repo.name in (data.get("conductors") or {})
    except (OSError, ValueError, AttributeError, subprocess.CalledProcessError):
        known = False
    detail = "ledger entry present" if known else f"no ledger entry yet; first run: claude-conductor {repo.name}"
    return Finding("conductor", True, detail, "")


def check_repo(repo: Path, roots=None, owner: str = "") -> list:
    """Every finding for one repo. With an owner, a clone of another account's repo gets one
    info line instead: the folder rules exempt third-party clones."""
    repo = Path(repo)
    roots = REPO_ROOTS if roots is None else roots
    url = _origin(repo)
    theirs = owner_of(url)
    if owner and theirs and theirs != owner.lower():
        return [Finding("third-party", True, f"clone of {theirs}'s repo; folder rules do not apply", "")]
    out = []
    origin = bool(url)
    out.append(Finding("origin", origin, "" if origin else "no origin remote",
                       "" if origin else "create the GitHub repo, then git remote add origin <url>"))
    out.append(_agents_md(repo))
    out.append(_lifecycle(repo, has_ui(repo)))
    testing = (repo / ".testing.json").is_file()
    out.append(Finding("testing-config", testing, "" if testing else "no .testing.json",
                       "" if testing else "testing skill: scaffold_testing.py"))
    out.append(_testing_section(repo))
    land = any((repo / "scripts" / name).is_file() for name in ("land.py", "land.ps1"))
    out.append(Finding("land-script", land, "" if land else "no scripts/land.py or scripts/land.ps1",
                       "" if land else "build-right references/scaffold.md, the land.py skeleton"))
    in_root = _norm(repo.parent) in {_norm(r) for r in roots}
    out.append(Finding("repo-root", in_root, "" if in_root else f"{repo.parent} is not a repo root",
                       "" if in_root else "move the repo under a root, or add the folder to REPO_ROOTS "
                                          "(SKILL.md section 6; needs Owner's yes)"))
    dirty = _git(repo, "status", "--porcelain").stdout.strip()
    out.append(Finding("clean-main", not dirty, "uncommitted changes" if dirty else "",
                       "report to Owner or the repo's conductor; never commit or discard unasked"
                       if dirty else ""))
    out.append(_conductor(repo))
    return out


def check_root(root: Path) -> tuple:
    """Folder-level findings, and the repos directly under the root, links skipped."""
    root = Path(root)
    folder = []
    has_stub = any((root / n).is_file() for n in ROOT_INSTRUCTIONS)
    folder.append(Finding("root-instructions", has_stub, "" if has_stub else "no AGENTS.md or CLAUDE.md",
                          "" if has_stub else "install.py writes the stubs with the house rules; add the root there"))
    repos = []
    for child in sorted(p for p in root.iterdir() if p.is_dir() and not _is_link(p)):
        if child.name.endswith(WORKTREE_SUFFIX):
            folder.append(Finding("stray-worktrees", False, child.name,
                                  "report; after Owner's yes, git worktree move each into <repo>/.claude/worktrees"))
        elif (child / ".git").exists():
            repos.append(child)
    return folder, repos


def _print(title: str, findings: list) -> int:
    gaps = [f for f in findings if not f.ok]
    print(f"{title}: {'ready' if not gaps else f'{len(gaps)} gap(s)'}")
    for f in findings:
        if not f.ok:
            print(f"  GAP  {f.check}: {f.detail} -> {f.fix}")
        elif f.detail:
            print(f"  info {f.check}: {f.detail}")
    return len(gaps)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path)
    parser.add_argument("--skip", action="append", default=[], help="repo folder name to leave out")
    parser.add_argument("--roots", nargs="+", type=Path, help="override REPO_ROOTS (tests)")
    parser.add_argument("--owner", help="account whose repos are checked (default: agent-config's origin owner)")
    args = parser.parse_args(argv)
    path = args.path.resolve()
    if not path.is_dir():
        print(f"readiness: no folder {path}")
        return 2
    roots = args.roots if args.roots else None
    owner = args.owner if args.owner is not None else default_owner()
    if (path / ".git").exists():
        return 1 if _print(path.name, check_repo(path, roots, owner)) else 0
    folder, repos = check_root(path)
    total = _print(f"{path} (folder)", folder)
    for repo in repos:
        if repo.name not in args.skip:
            total += _print(repo.name, check_repo(repo, roots, owner))
    print(f"total: {total} gap(s)")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
