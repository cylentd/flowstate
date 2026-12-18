"""Write a project's lifecycle documents once, or report which are missing or unfilled.

    python scaffold_docs.py <repo> [--name NAME]     write the templates that are absent
    python scaffold_docs.py <repo> --check [--ui]    exit 1 when one is missing or unfilled

Never overwrites: a document that exists is kept as it is, and a repo whose instructions are
still in CLAUDE.md gets no AGENTS.md until they are moved. `--ui` also requires PRODUCT.md and
DESIGN.md, which the impeccable skill writes in its own format, so this script only checks them.
Run it before scaffold_testing.py, which appends the Testing section to the AGENTS.md written here.
What each document is for and who reads it: ../references/lifecycle.md.
"""
import argparse
import datetime
import sys
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent.parent / "templates" / "lifecycle"
# Template path under TEMPLATES, which is also the path under the repo root.
DOCS = ("AGENTS.md", "CLAUDE.md", "VISION.md", "ARCHITECTURE.md", "TODO.md",
        "docs/TEST-PLAN.md", "docs/MAINTENANCE.md")
UI_DOCS = ("PRODUCT.md", "DESIGN.md")
# Every line a template leaves for the author starts its blank with this.
MARKER = "FILL:"


# The whole of a CLAUDE.md that defers to AGENTS.md, and the line --check looks for.
IMPORT_LINE = "@AGENTS.md"
MOVE_HINT = f"move its content there, leave the line {IMPORT_LINE}"


def legacy_claude(root: Path) -> bool:
    """True when CLAUDE.md exists and does not import AGENTS.md: the instructions still live
    in it, so a new AGENTS.md beside it would be a second copy no tool is told to read."""
    path = root / "CLAUDE.md"
    if not path.is_file():
        return False
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    return not any(line.strip() == IMPORT_LINE for line in lines)


def scaffold(root: Path, name: str, today: str) -> tuple[list[str], list[str]]:
    written, kept = [], []
    for rel in DOCS:
        target = root / rel
        if target.exists():
            kept.append(rel)
            continue
        if rel == "AGENTS.md" and legacy_claude(root):
            continue
        text = (TEMPLATES / rel).read_text(encoding="utf-8")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text.replace("{{name}}", name).replace("{{date}}", today), encoding="utf-8")
        written.append(rel)
    return written, kept


def check(root: Path, ui: bool) -> list[str]:
    problems = []
    for rel in DOCS + (UI_DOCS if ui else ()):
        path = root / rel
        if not path.is_file():
            problems.append(f"{rel}: missing")
            continue
        unfilled = path.read_text(encoding="utf-8", errors="replace").count(MARKER)
        if unfilled and rel in DOCS:
            problems.append(f"{rel}: {unfilled} unfilled placeholder(s)")
        if rel == "CLAUDE.md" and legacy_claude(root):
            problems.append(f"{rel}: does not import AGENTS.md ({MOVE_HINT})")
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repo", type=Path)
    parser.add_argument("--name", help="project name for the titles (default: the folder name)")
    parser.add_argument("--check", action="store_true", help="report, write nothing")
    parser.add_argument("--ui", action="store_true", help="with --check: also require PRODUCT.md and DESIGN.md")
    args = parser.parse_args(argv)
    root = args.repo.resolve()
    if not root.is_dir():
        print(f"scaffold_docs: no folder {root}")
        return 2
    if args.check:
        problems = check(root, args.ui)
        for line in problems:
            print(line)
        print(f"lifecycle docs: {'ok' if not problems else f'{len(problems)} to fix'}")
        return 1 if problems else 0
    written, kept = scaffold(root, args.name or root.name, datetime.date.today().isoformat())
    for rel in written:
        print(f"wrote {rel}")
    for rel in kept:
        print(f"kept  {rel}")
    if legacy_claude(root):
        print(f"CLAUDE.md holds the instructions and AGENTS.md was not written: {MOVE_HINT}")
    print(f"next: replace every '{MARKER}' line, then run with --check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
