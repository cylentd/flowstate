"""Scan repository paths and contents, or a committed Git tree with --ref."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

# Regex character classes keep the rule definitions from matching themselves.
RULES = {
    "windows user path": r"C:[/\\]+Users[/\\]+Da[v]id",
    "private repo name": r"flowstate[-_]private",
    "legacy private checkout": r"Github[/\\]+agent-config\b|Projects[/\\]+flowstate\b",
    "private project name": (
        r"lof[t]io|ff[-_]jarvis|tcg[-_]restock|strike[-_]?craft|gojo[-_]cat|team[-_]lock|"
        r"team[-_]watch|gallery[-_]scraper|earnings[-_]options[-_]copilot|payroll[-_]automation|"
        r"grid[-_]blaze|staffing[-_]tools|cylent[l]abs|jotunn[-_]forge|vroid[-_]re"
    ),
    "local host url": r"localhost[:]8000|[.]ts[.]net",
    "personal name": r"da[v]id",
}
PATTERNS = {label: re.compile(pattern, re.I) for label, pattern in RULES.items()}
COMPAT = re.compile(r"(?<![\w-])(?:needs-david|--david)(?![\w-])")
# Third-party icon name that merely contains the personal-name pattern: Phosphor's "star-of-..." religious-symbol glyph
# (drawings.tsv keys it without hyphens).
# Allowed only as that exact token, and only in the vendored Phosphor tables of the synced
# iphone-widget-builder skill (a stray copy or any other use of the name elsewhere still flags).
PHOSPHOR_ICON = re.compile(r"(?<![\w-])star-?of-?da[v]id(?![\w-])", re.I)
PHOSPHOR_TABLES = re.compile(
    r"^shared/skills/synced/[^/]+/(?:\.staging/\d+/iphone-widget-builder/)?"
    r"iphone-widget-builder/phosphor(?:-names|/[^/]+)\.tsv$"
)
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache"}


def findings(name, raw):
    text = raw.decode("utf-8", errors="replace")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", errors="replace")
    icon_table = bool(PHOSPHOR_TABLES.match(name))
    for number, line in enumerate([name, *text.splitlines()]):
        clean = COMPAT.sub("", line)
        if icon_table and number:
            clean = PHOSPHOR_ICON.sub("", clean)
        for label, pattern in PATTERNS.items():
            if pattern.search(clean):
                # Never echo potentially sensitive content into a CI log.
                yield f"{name}:{number or 'path'}: {label}"


def repository_files(root):
    for path in root.iterdir():
        if path.is_symlink():
            yield path
        elif path.is_dir() and path.name not in SKIP_DIRS:
            yield from repository_files(path)
        elif path.is_file() and path.name != ".git":
            yield path


def scan_for_leaks(root):
    hits = []
    for path in sorted(repository_files(root)):
        rel = path.relative_to(root)
        if path.is_symlink():
            data = os.fsencode(os.readlink(path))
        elif path.is_file():
            data = path.read_bytes()
        else:
            continue
        hits.extend(findings(rel.as_posix(), data))
    return hits


def scan_commit(ref):
    """Read blobs directly so attributes, ignored paths and local edits cannot hide leaks."""
    rows = subprocess.check_output(["git", "ls-tree", "-rz", "--full-tree", ref])
    hits = []
    blobs = []
    for row in rows.split(b"\0"):
        if row:
            meta, name = row.split(b"\t", 1)
            _, kind, oid = meta.split()
            if kind == b"blob":
                blobs.append((oid, os.fsdecode(name)))
            else:
                hits.extend(findings(os.fsdecode(name), b""))
    with subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as proc:
        for oid, name in blobs:
            proc.stdin.write(oid + b"\n")
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            if header[:2] != [oid, b"blob"]:
                raise ValueError("Cannot read committed blob")
            data = proc.stdout.read(int(header[2]))
            if proc.stdout.read(1) != b"\n":
                raise ValueError("Incomplete committed blob")
            hits.extend(findings(name, data))
        proc.stdin.close()
        if proc.wait():
            raise ValueError("Git object scan failed")
    return hits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", help="scan a commit instead of the working directory")
    args = parser.parse_args()
    hits = scan_commit(args.ref) if args.ref else scan_for_leaks(Path(__file__).resolve().parents[1])
    for hit in hits:
        print(hit, file=sys.stderr)
    print(f"Leak scan: {len(hits)} leaks")
    return int(bool(hits))


if __name__ == "__main__":
    sys.exit(main())
