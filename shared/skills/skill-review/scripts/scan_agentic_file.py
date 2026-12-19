#!/usr/bin/env python3
"""Deterministic form checks for an agentic file (SKILL.md, rule, command, prompt).

Emits JSON findings for the mechanical items the review lenses lean on: frontmatter
schema, entrypoint length, unresolved cross-references (references, scripts, skills,
commands, rules, hooks, design docs, plus any other backticked repo-relative path),
bundled scripts with no paired test, duplicated helpers across bundled scripts, and
all-caps directive count. Each result is labeled as a deterministic finding or an
investigation lead. Substance (does the prose actually instruct well, is the script's
logic correct) is the reviewer's job, not this script.

Usage:
    python scripts/scan_agentic_file.py <path> --repo-root <dir>
"""
import argparse
import json
import os
import re
import sys

ALLOWED_KEYS = {
    "name", "description", "when_to_use", "argument-hint", "arguments",
    "disable-model-invocation", "user-invocable", "allowed-tools",
    "disallowed-tools", "model", "effort", "context", "agent", "background",
    "hooks", "paths", "shell", "metadata", "license", "compatibility",
}
# Common in community skills; accepted without a finding but not part of the
# current Claude Code schema.
SILENT_KEYS = {"version", "author"}

# The combined triggering text Claude Code reads is description + when_to_use.
# Anything past this length is truncated, so the tail never reaches the model.
COMBINED_MAX = 1536
COMBINED_LEAD = 1200

NAME_MAX = 64
DEFAULT_MAX_LINES = 500
REDUCED_MAX_LINES = 200
# An instruction file read as a rule, not a skill entrypoint, gets the tighter
# budget: it is injected whole, more often, with no references/ escape valve.
REDUCED_BUDGET_NAMES = {
    "claude.md", "agents.md", "instructions.md",
}

# Cited paths the reviewer is told to read. Each is resolved via _ref_resolves,
# including the repo's actual layout: skills live once in shared/skills/<name>/
# and are junction-linked as ~/.claude/skills/<name>/ and ~/.agents/skills/<name>/;
# hooks live in shared/hooks/ (linked as ~/.agents/hooks/) with adapters in
# claude/hooks/ (linked as ~/.claude/hooks/); rules are shared/instructions.md
# and claude/CLAUDE.md.
# The left boundary prevents an absolute or nested path from being truncated and then
# incorrectly resolved relative to the current skill. Placeholder ends (`<X>/`, `{x}/`, `$X/`) count
# too: `<FLOWSTATE_HOME>/shared/instructions.md` names a shape, not `/shared/instructions.md`.
REF_LEFT_BOUNDARY = r"(?<![\w./~+<>{}$-])"
REF_PATTERNS = [
    re.compile(REF_LEFT_BOUNDARY + r"`?((?:\./)?references/[\w./-]+\.md)`?"),
    re.compile(
        REF_LEFT_BOUNDARY
        + r"`?((?:~/(?:\.claude|\.agents)|\.claude|\.agents|shared)"
        r"/(?:skills|hooks|rules|commands)/[\w./-]+)`?"
    ),
    re.compile(REF_LEFT_BOUNDARY + r"`?((?:\./)?scripts/[\w.-]+\.py)`?"),
    re.compile(REF_LEFT_BOUNDARY + r"`?((?:\./)?(?:docs/)?designs/[\w./-]+\.md)`?"),
    re.compile(
        REF_LEFT_BOUNDARY
        + r"`?([\w./~-]*(?:shared/instructions\.md|claude/CLAUDE\.md))`?"
    ),
]
GLOB_METACHARS = "*?["

# The patterns above allowlist known citation shapes, so a cited path outside them is not
# checked at all — `docs/reference/x.md`, `shared/skills/example/SKILL.md`, and
# `shared/scripts/gate.sh` all slipped through as dead links. This matcher inverts that:
# any backticked repo-relative path with a known extension is a candidate, and only the
# shapes below are excluded. Backticks are required because unquoted prose paths are too
# noisy; candidates that fail to resolve are emitted as leads rather than findings, since
# a legitimate cross-repo citation cannot resolve from here and is not a defect.
CITED_EXTENSIONS = (
    ".md", ".py", ".sh", ".json", ".jsonc", ".yaml", ".yml", ".txt", ".toml", ".sql",
)
BROAD_REF_PATTERN = re.compile(r"`([^`\s]+/[^`\s]+)`")
# A placeholder path (`<workspace-root>/...`, `$HOME/...`, `{repo}/...`) names a shape, not
# a file; an absolute or URL path is not this repo's to resolve.
REF_PLACEHOLDER_CHARS = "<>{}$*?[]|"
REF_EXTERNAL_PREFIXES = ("http://", "https://", "git@", "//", "~/", "/")

# Skill layouts that all resolve to the one real source directory.
SKILL_LAYOUT_PREFIXES = (".claude/skills/", ".agents/skills/", "shared/skills/")
# Hook install locations map back to their one real source location.
HOOK_LAYOUTS = {
    ".agents/hooks/": "shared/hooks/",
    ".claude/hooks/": "claude/hooks/",
}

# Phrases where the file describes how it is invoked at runtime. When present, the
# claim must be checked against the orchestrator/mode that actually dispatches the
# skill — a self-description that contradicts the caller means the stated behaviour
# never happens (the caller-contract failure class).
DISPATCH_PATTERN = re.compile(
    r"\b(non-fork|fresh subagent|as a subagent|runs? in-session|runs? inline|"
    r"inline in the (authoring |)session|fork inherits|parallel subagent)\b",
    re.IGNORECASE,
)

# A bundled script that shells out but never inspects the outcome can read a failed
# or empty run as success — a gate that fails open, worse than no gate.
SUBPROCESS_PATTERN = re.compile(r"\bsubprocess\.(run|call|Popen)\b")
ERROR_HANDLING_TOKENS = (
    "check=True", "check =True", "check= True", "check = True",
    ".returncode", ".check_returncode", "check_output",
    "CalledProcessError", "SubprocessError",
)

# Same fail-open concern as SUBPROCESS_PATTERN/ERROR_HANDLING_TOKENS, but for a PowerShell
# bundled script (scripts/*.ps1) instead of a Python one.
PS1_SHELLOUT_PATTERN = re.compile(
    r"\b(Start-Process|Invoke-Expression|Invoke-Command)\b", re.IGNORECASE
)
PS1_ERROR_HANDLING_PATTERN = re.compile(
    r"\$LASTEXITCODE|-ErrorAction\s+Stop|\btrap\s*\{|\btry\s*\{", re.IGNORECASE
)

# Directive tokens the ALWAYS/NEVER counter should not count: the pattern named as prose
# (`ALWAYS/NEVER`, "cargo-culted ALWAYS/NEVER") rather than used as a directive, and any
# occurrence inside a backticked code span.
BACKTICK_SPAN_PATTERN = re.compile(r"`[^`\n]*`")


def _in_backticks(text, pos, spans=None):
    for span in (spans if spans is not None else BACKTICK_SPAN_PATTERN.finditer(text)):
        if span.start() < pos < span.end():
            return True
    return False


def _count_directive_caps(text):
    """Count standalone ALWAYS/NEVER directives, skipping the pattern merely being named
    (immediately adjacent to a slash, e.g. `ALWAYS/NEVER`) or quoted in a code span."""
    spans = list(BACKTICK_SPAN_PATTERN.finditer(text))
    count = 0
    for m in re.finditer(r"\b(ALWAYS|NEVER)\b", text):
        start, end = m.start(), m.end()
        before = text[start - 1] if start > 0 else ""
        after = text[end] if end < len(text) else ""
        if before == "/" or after == "/":
            continue
        if _in_backticks(text, start, spans):
            continue
        count += 1

    return count


SUPPORT_SCRIPT_FILES = {"__init__.py", "conftest.py", "setup.py"}


def _is_script_under_scan(name):
    lower = name.lower()
    if lower in SUPPORT_SCRIPT_FILES:
        return False
    if lower.startswith("test_") or lower.endswith(("_test.py", "_test.ps1")):
        return False
    return lower.endswith((".py", ".ps1"))


def _split_frontmatter(text):
    if not text.startswith("---"):
        return None, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None, text

    return parts[1], parts[2]


def _top_level_keys(frontmatter):
    return re.findall(r"^([a-z][a-z-]*):", frontmatter, re.MULTILINE)


def _extract_field(frontmatter, field):
    """Pull a (possibly multi-line, block-scalar) frontmatter field's text value."""
    lines = frontmatter.splitlines()
    out, capturing = [], False
    start = re.compile(r"^" + re.escape(field) + r":")
    for line in lines:
        if start.match(line):
            capturing = True
            first = line.split(":", 1)[1].strip().lstrip(">").strip()
            if first:
                out.append(first)
            continue
        if capturing:
            if re.match(r"^[a-z][a-z-]*:", line):
                break
            out.append(line.strip())

    value = " ".join(p for p in out if p).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]

    return value


def _is_entrypoint(path):
    """Files the line budget applies to: SKILL.md, the named rule files, or anything
    under a rules/ directory."""
    base = os.path.basename(path).lower()
    if base == "skill.md" or base in REDUCED_BUDGET_NAMES:
        return True
    parts = os.path.normpath(os.path.dirname(os.path.abspath(path))).split(os.sep)
    return "rules" in (p.lower() for p in parts)


def _default_max_lines(path):
    return DEFAULT_MAX_LINES if os.path.basename(path).lower() == "skill.md" else REDUCED_MAX_LINES


def _find_repo_root(start):
    cur = os.path.abspath(start)
    while cur != os.path.dirname(cur):
        if os.path.isdir(os.path.join(cur, ".git")):
            return cur
        cur = os.path.dirname(cur)

    return None


def _reference_variants(ref):
    """Return equivalent source and installed paths without discarding path prefixes."""
    normalized = ref[2:] if ref.startswith("./") else ref
    variants = {normalized}

    if normalized.startswith("~/"):
        variants.add(os.path.expanduser(normalized))
        normalized = normalized[2:]

    for prefix in SKILL_LAYOUT_PREFIXES:
        if normalized.startswith(prefix):
            suffix = normalized[len(prefix):]
            variants.update(f"{p}{suffix}" for p in SKILL_LAYOUT_PREFIXES)
            break
    else:
        for prefix, canonical in HOOK_LAYOUTS.items():
            if normalized.startswith(prefix):
                variants.add(f"{canonical}{normalized[len(prefix):]}")
                break

    return variants


def _ref_resolves(ref, file_dir, repo_root):
    """Resolve a cited path relative to its skill, repository, or installed location."""
    for variant in _reference_variants(ref):
        if os.path.isabs(variant) and os.path.exists(variant):
            return True
        if os.path.isabs(variant):
            continue
        for base in (file_dir, repo_root):
            if os.path.exists(os.path.join(base, variant)):
                return True

    return False


def _iter_references(text):
    """Yield complete non-glob references without matching suffixes of larger paths."""
    for pattern in REF_PATTERNS:
        for match in pattern.finditer(text):
            if match.end(1) < len(text) and text[match.end(1)] in GLOB_METACHARS:
                continue
            yield match.group(1).rstrip(".,;:")


def _iter_broad_references(text):
    """Yield backticked repo-relative paths the allowlisted patterns do not cover."""
    for match in BROAD_REF_PATTERN.finditer(text):
        ref = match.group(1).rstrip(".,;:")
        if not ref.lower().endswith(CITED_EXTENSIONS):
            continue
        if any(c in ref for c in REF_PLACEHOLDER_CHARS):
            continue
        if ref.startswith(REF_EXTERNAL_PREFIXES):
            continue
        yield ref


def _has_paired_test(base, script_dir, file_dir):
    """A bundled script such as tool.py is covered if test_tool.py exists next to it, under
    a tests subdir, or in the skill's own tests dir — flat placement or a nested tests
    subdir both count, so the check does not punish either layout."""
    name = "test_" + base
    search_dirs = {
        script_dir,
        os.path.join(script_dir, "tests"),
        os.path.join(file_dir, "tests"),
    }
    for d in search_dirs:
        if os.path.isfile(os.path.join(d, name)):
            return True

    return False


def scan(path, repo_root=None, max_lines=None):
    """Scan a single agentic file, or every relevant file in a skill folder.

    A directory is treated as a skill folder: SKILL.md at its root is the entrypoint
    (a missing one is a finding, not a not-found error), plus every reference doc under
    references/ and every script under scripts/ get the checks that apply to them.
    """
    if os.path.isdir(path):
        return _scan_skill_dir(path, repo_root, max_lines)

    return _scan_file(path, repo_root, max_lines)


def _scan_skill_dir(dir_path, repo_root=None, max_lines=None):
    repo_root = repo_root or _find_repo_root(dir_path) or os.path.join(os.path.expanduser("~"), "Github", "agent-config")
    findings = []

    skill_md = os.path.join(dir_path, "SKILL.md")
    if os.path.isfile(skill_md):
        findings.extend(_scan_file(skill_md, repo_root, max_lines,
                                    file_label="SKILL.md", skip_bundled=True))
    else:
        findings.append({
            "severity": "breaking", "lens": "structure", "kind": "finding",
            "message": f"SKILL.md not found in {dir_path}", "file": "SKILL.md",
        })

    references_dir = os.path.join(dir_path, "references")
    if os.path.isdir(references_dir):
        for root, _dirs, files in os.walk(references_dir):
            for name in sorted(files):
                if name.lower().endswith(".md"):
                    fp = os.path.join(root, name)
                    findings.extend(_scan_non_entrypoint(
                        fp, dir_path, repo_root, os.path.relpath(fp, dir_path)))

    scripts_dir = os.path.join(dir_path, "scripts")
    if os.path.isdir(scripts_dir):
        for root, _dirs, files in os.walk(scripts_dir):
            for name in sorted(files):
                if _is_script_under_scan(name):
                    fp = os.path.join(root, name)
                    findings.extend(_scan_non_entrypoint(
                        fp, dir_path, repo_root, os.path.relpath(fp, dir_path)))

    dup_findings = []

    def add_dup(severity, lens, message, kind="finding"):
        dup_findings.append({"severity": severity, "lens": lens, "kind": kind, "message": message})

    _duplicate_helper_lead(dir_path, add_dup)
    findings.extend(dup_findings)

    return findings


def _scan_non_entrypoint(fp, dir_path, repo_root, file_label):
    """Checks for a non-entrypoint file found while scanning a skill folder: reference
    resolution for everything, plus (for a script) paired-test and shell-out checks."""
    findings = []
    try:
        with open(fp, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return findings

    def add(severity, lens, message, kind="finding"):
        findings.append({"severity": severity, "lens": lens, "kind": kind,
                          "message": message, "file": file_label})

    base = os.path.basename(fp)
    if base.lower().endswith(".md"):
        seen = set()
        for ref in _iter_references(text):
            if ref in seen:
                continue
            seen.add(ref)
            if not _ref_resolves(ref, dir_path, repo_root):
                add("needed", "consistency", f"unresolved cross-reference: {ref}")

        for ref in _iter_broad_references(text):
            if ref in seen:
                continue
            seen.add(ref)
            if not _ref_resolves(ref, dir_path, repo_root):
                add("needed", "consistency",
                    f"cited path does not resolve here: {ref}; lead — confirm it exists, or "
                    "that it is a deliberate cross-repo citation the consumer can reach",
                    kind="lead")

    if _is_script_under_scan(base):
        if not _has_paired_test(base, os.path.dirname(fp), dir_path):
            add("needed", "grounding",
                f"bundled script {base} has no paired test (test_{base}); lead — new or "
                "branching logic ships uncovered; confirm it is trivial or add a unit test",
                kind="lead")
        if base.lower().endswith(".py"):
            if SUBPROCESS_PATTERN.search(text) and not any(t in text for t in ERROR_HANDLING_TOKENS):
                add("nit", "grounding",
                    f"bundled script {base} shells out with no exit/error "
                    "check; lead — verify a non-zero exit or empty output is not read as clean "
                    "(fail-open gate)",
                    kind="lead")
        elif base.lower().endswith(".ps1"):
            if PS1_SHELLOUT_PATTERN.search(text) and not PS1_ERROR_HANDLING_PATTERN.search(text):
                add("nit", "grounding",
                    f"bundled script {base} shells out with no exit/error check; lead — "
                    "verify a non-zero exit is not read as clean (fail-open gate)",
                    kind="lead")

    return findings


def _scan_file(path, repo_root=None, max_lines=None, file_label=None, skip_bundled=False):
    findings = []

    def add(severity, lens, message, kind="finding"):
        entry = {
            "severity": severity,
            "lens": lens,
            "kind": kind,
            "message": message,
        }
        if file_label is not None:
            entry["file"] = file_label
        findings.append(entry)

    if not os.path.isfile(path):
        add("breaking", "structure", f"file not found: {path}")
        return findings

    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()

    file_dir = os.path.dirname(os.path.abspath(path))
    repo_root = repo_root or _find_repo_root(file_dir) or os.path.join(os.path.expanduser("~"), "Github", "agent-config")
    is_skill = os.path.basename(path).lower() == "skill.md"

    frontmatter, body = _split_frontmatter(text)

    if is_skill and frontmatter is None:
        add("breaking", "triggering", "SKILL.md has no YAML frontmatter block")

    skill_name = ""
    if frontmatter is not None:
        nm = re.search(r"^name:\s*(.+)$", frontmatter, re.MULTILINE)
        if nm:
            skill_name = nm.group(1).strip()

    if frontmatter is not None:
        keys = _top_level_keys(frontmatter)
        for k in keys:
            if k not in ALLOWED_KEYS and k not in SILENT_KEYS:
                add("needed", "triggering", f"unknown frontmatter key: '{k}'")
        if "name" not in keys:
            add("breaking", "triggering", "frontmatter missing 'name'")
        else:
            if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", skill_name):
                add("needed", "triggering", f"name not kebab-case: '{skill_name}'")
            if len(skill_name) > NAME_MAX:
                add("needed", "triggering", f"name over {NAME_MAX} chars")
        if "description" not in keys:
            add("breaking", "triggering", "frontmatter missing 'description'")
        else:
            desc = _extract_field(frontmatter, "description")
            when_to_use = _extract_field(frontmatter, "when_to_use") if "when_to_use" in keys else ""
            combined_len = len(desc) + len(when_to_use)
            if combined_len > COMBINED_MAX:
                add("needed", "triggering",
                    f"description + when_to_use is {combined_len} chars, over {COMBINED_MAX} "
                    "(Claude Code truncates beyond this)")
            elif combined_len > COMBINED_LEAD:
                add("nit", "triggering",
                    f"description + when_to_use is {combined_len} chars, approaching the "
                    f"{COMBINED_MAX} truncation limit; lead — trim before it gets cut mid-sentence",
                    kind="lead")
            if not re.search(r"\bnot\b", desc, re.IGNORECASE):
                add("nit", "scope",
                    "description states no NOT-triggers; confirm no sibling overlap",
                    kind="lead")

    line_count = text.count("\n") + 1
    effective_max_lines = max_lines if max_lines is not None else _default_max_lines(path)
    if _is_entrypoint(path) and line_count > effective_max_lines:
        add("needed", "structure",
            f"{os.path.basename(path)} is {line_count} lines (> {effective_max_lines}); "
            "move depth into references/")

    caps = _count_directive_caps(body or text)
    if caps > 3:
        add("nit", "clarity",
            f"{caps} all-caps ALWAYS/NEVER; keep for safety-critical rules with a stated reason",
            kind="lead")

    seen = set()
    for ref in _iter_references(text):
        if ref in seen:
            continue
        seen.add(ref)
        if not _ref_resolves(ref, file_dir, repo_root):
            add("needed", "consistency", f"unresolved cross-reference: {ref}")

    for ref in _iter_broad_references(text):
        if ref in seen:
            continue
        seen.add(ref)
        if not _ref_resolves(ref, file_dir, repo_root):
            add("needed", "consistency",
                f"cited path does not resolve here: {ref}; lead — confirm it exists, or "
                "that it is a deliberate cross-repo citation the consumer can reach",
                kind="lead")

    if DISPATCH_PATTERN.search(body or text):
        add("nit", "consistency",
            "describes its own dispatch/execution mode (subagent/inline/fork); lead — "
            "verify it matches the orchestrator/mode that invokes it (caller-contract agreement)",
            kind="lead")

    if not skip_bundled:
        for script in _bundled_scripts(file_dir):
            base = os.path.basename(script)
            if not _has_paired_test(base, os.path.dirname(script), file_dir):
                add("needed", "grounding",
                    f"bundled script {base} has no paired test (test_{base}); lead — new or "
                    "branching logic ships uncovered; confirm it is trivial or add a unit test",
                    kind="lead")
            try:
                with open(script, encoding="utf-8", errors="replace") as sh:
                    src = sh.read()
            except OSError:
                continue
            if SUBPROCESS_PATTERN.search(src) and not any(t in src for t in ERROR_HANDLING_TOKENS):
                add("nit", "grounding",
                    f"bundled script {base} shells out with no exit/error "
                    "check; lead — verify a non-zero exit or empty output is not read as clean "
                    "(fail-open gate)",
                    kind="lead")

        _duplicate_helper_lead(file_dir, add)

    if path.endswith(".json"):
        for f in _json_findings(text):
            add(f["severity"], f["lens"], f["message"], kind=f["kind"])

    return findings


def _duplicate_helper_lead(file_dir, add):
    """Flag a distinctive private helper defined in 2+ bundled scripts — the place a
    fix-one-miss-the-sibling defect hides (a bug patched in one copy, left in the other,
    e.g. an unbounded-lookahead parser duplicated across two scanners). The scan sees only
    name-identical copies; same-logic-different-name duplication is the reviewer's job."""
    helper_locs = {}
    for script in _bundled_scripts(file_dir):
        try:
            with open(script, encoding="utf-8", errors="replace") as sh:
                src = sh.read()
        except OSError:
            continue
        for m in re.finditer(r"^def (_[a-z][a-z0-9_]{3,})\(", src, re.MULTILINE):
            helper_locs.setdefault(m.group(1), set()).add(os.path.basename(script))
    for helper, files in sorted(helper_locs.items()):
        if len(files) >= 2:
            add("nit", "consistency",
                f"private helper {helper}() defined in {len(files)} bundled scripts "
                f"({', '.join(sorted(files))}); lead — if you fix a defect in one copy, "
                "check the sibling(s) for the same bug",
                kind="lead")


OS_OVERRIDE_KEYS = ("windows", "osx", "linux")


def _json_findings(text):
    """Deterministic checks for a JSON config (hook file, settings). Parses once and
    flags: duplicate keys (a parser silently keeps the last value and drops the rest, so
    two `PreToolUse` keys lose one set of hooks with no error), and inconsistent OS
    overrides across hook command entries (a new entry lacking a `windows`/`osx` variant
    that its siblings carry silently does not run on that OS)."""
    dups = []
    command_objs = []

    def hook(pairs):
        seen = set()
        for k, _ in pairs:
            if k in seen:
                dups.append(k)
            seen.add(k)
        d = dict(pairs)
        if "command" in d:
            command_objs.append(d)
        return d

    try:
        json.loads(text, object_pairs_hook=hook)
    except ValueError:
        return [{"severity": "nit", "lens": "consistency",
                 "kind": "lead",
                 "message": "does not parse as strict JSON (comments / JSONC?); "
                            "config checks skipped — verify by hand"}]

    findings = [{"severity": "needed", "lens": "consistency",
                 "kind": "finding",
                 "message": f"duplicate JSON key '{k}' — a parser silently keeps one value "
                            "and drops the rest (silent config loss)"}
                for k in sorted(set(dups))]

    with_os = [d for d in command_objs if any(k in d for k in OS_OVERRIDE_KEYS)]
    if command_objs and 0 < len(with_os) < len(command_objs):
        findings.append({"severity": "nit", "lens": "consistency",
                         "kind": "lead",
                         "message": f"{len(with_os)} of {len(command_objs)} hook command "
                         f"entries carry an OS override (windows/osx/linux), "
                         f"{len(command_objs) - len(with_os)} do not; lead — verify the "
                         "entries without one run on every target OS or are intentionally "
                         "POSIX-only"})

    return findings


def _bundled_scripts(file_dir):
    roots = [file_dir, os.path.join(file_dir, "scripts")]
    for root in roots:
        if not os.path.isdir(root):
            continue
        for entry in sorted(os.listdir(root)):
            if entry.endswith(".py") and _is_script_under_scan(entry):
                yield os.path.join(root, entry)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--repo-root", default=None,
                    help="defaults to the file's containing git repo, else the legacy checkout")
    ap.add_argument("--max-lines", type=int, default=None,
                    help="defaults to 500 for SKILL.md, 200 for a rule/instruction file")
    args = ap.parse_args()

    findings = scan(args.path, args.repo_root, args.max_lines)
    order = {"breaking": 0, "needed": 1, "nit": 2}
    findings.sort(key=lambda f: order.get(f["severity"], 3))
    print(json.dumps({"path": args.path, "findings": findings,
                      "counts": {s: sum(1 for f in findings if f["severity"] == s)
                                 for s in ("breaking", "needed", "nit")}}, indent=2))

    return 0


if __name__ == "__main__":
    sys.exit(main())
