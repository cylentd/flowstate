#!/usr/bin/env python3
"""Find magic numbers on the lines a branch adds.

    magic_numbers.py [--repo PATH] [--base origin/main] [--json]

The rule (shared instructions, Architecture): a threshold, limit or weight is a named constant in
the module's constants file, with a comment saying where the number came from. A bare number in
logic is a bug, except 0, 1, -1 and 2, and rounding digits. Only lines added in base...HEAD to `source` files (the
land_gate.py globs) are judged, so old code never fails a land.

A finding is a numeric literal (int, float, hex, `_` separators, a leading minus when unary) in the
code of an added line, after strings and comments are removed for the file's language. Not a
finding: 0, 1, -1, 2, -2; the last argument of round(), .round(), .toFixed() or .toPrecision(); a line defining an UPPER_CASE constant; any file under the constants globs; a
line whose comment says `magic-ok: <reason>` (a reason is required); a number in `allow`. Dependency files marked linguist-vendored (set or true) in the
audited commit are excluded from this check only; other source gates still apply.

`.testing.json` block `"magic"`, every key optional:
    allow       numbers that are never findings
    constants   globs of constants files (replaces the defaults)
    fail_after  "YYYY-MM-DD"; before it findings print as WARN and the check passes (default 2026-10-15)

The land gate's `magic` check is `gate_check(root, base, config, today=None)`. Exit 0 pass or warn,
1 findings on or after fail_after, 2 usage, git or config error.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import tempfile
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import land_gate as gate  # noqa: E402

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_ERROR = 2
MAX_SHOWN = 30  # findings printed before "+N more"; keeps a land log readable
DEFAULT_FAIL_AFTER = "2026-10-15"  # a 7-day warning from the rule's approval, like the browser gate
DEFAULT_CONSTANTS = ["**/constants*", "**/config*", "**/settings*", "**/tokens*"]
BLOCK_KEYS = ("allow", "constants", "fail_after")
# Never findings. 2 joined 0, 1 and -1 on Owner's yes (2026-10-07): halves, squares, pairs and exit
# code 2 are idiom, not tuning; it was the commonest false alarm in worker-app and sample-api.
ALWAYS_ALLOWED = {0.0, 1.0, -1.0, 2.0, -2.0}
# Their last argument is display precision, not a threshold (Owner, 2026-10-07).
ROUNDING_CALLS = {"round", "toFixed", "toPrecision"}
HEX_BASE = 16
HEX_PREFIX = 2  # the length of 0x
ESCAPE_WIDTH = 2  # a backslash and the character it escapes
JSON_INDENT = 2
TRIPLE = 3  # length of a triple quote
FIX = ("Fix: name it in a constants file with a comment saying where it came from, "
       "or end the line with `# magic-ok: <reason>`.")

HASH_LANGS = {"py", "ps1", "sh"}
LANG = {".py": "py", ".ps1": "ps1", ".sh": "sh", ".js": "c", ".mjs": "c", ".ts": "c", ".tsx": "c",
        ".jsx": "c", ".java": "c", ".go": "c"}
NUMBER = re.compile(r"(?<![\w.$])(?:0[xX][0-9a-fA-F_]+|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d+)?)"
                    r"[uUlLfFdDnN]{0,2}(?![\w])")
SUPPRESS = re.compile(r"magic-ok:\s*\S")
UPPER = r"[A-Z][A-Z0-9_]*"
CONSTANT_DEF = {
    "py": re.compile(rf"^\s*{UPPER}(?:\s*,\s*{UPPER})*\s*(?::[^=]+)?=(?!=)"),
    "sh": re.compile(rf"^\s*(?:(?:readonly|export|declare\s+-r)\s+)?{UPPER}="),
    "ps1": re.compile(rf"^\s*\${UPPER}\s*="),
    "c": re.compile(rf"^\s*(?:(?:export\s+)?const\s+{UPPER}\b|[\w\s]*\bfinal\b[^=;]*\b{UPPER}\s*=)"),
}


# ------------------------------------------------------------------ strip strings and comments


class Scanner:
    """Walks a file once and splits each line into its code and its comment text."""

    def __init__(self, text, lang):
        self.text, self.lang = text, lang
        self.code, self.comment = [""], [""]
        self.quote = None  # the open string's delimiter
        self.block_end = None  # the open block comment's terminator

    def newline(self):
        self.code.append("")
        self.comment.append("")
        shellish = self.lang in ("ps1", "sh")
        if self.quote in ('"', "'") and not shellish:
            self.quote = None  # an unclosed one-line string must not swallow the file

    def in_string(self, i):
        ch = self.text[i]
        if ch == "\\" and self.lang != "ps1" and self.text[i + 1:i + ESCAPE_WIDTH] not in ("\n", ""):
            return i + ESCAPE_WIDTH
        if self.text.startswith(self.quote, i):
            end = i + len(self.quote)
            self.quote = None
            return end
        return i + 1

    def opener(self, i):
        """The string delimiter or block start at i: ('quote'|'block', text), or None."""
        t, lang = self.text, self.lang
        if lang == "c" and t.startswith("/*", i):
            return "block", ("/*", "*/")
        if lang == "ps1" and t.startswith("<#", i):
            return "block", ("<#", "#>")
        if lang in ("py", "c") and t[i:i + TRIPLE] in ('"""', "'''"):
            return "quote", t[i:i + TRIPLE]
        if t[i] in "\"'" or (t[i] == "`" and lang == "c"):
            return "quote", t[i]
        return None

    def comment_starts(self, i):
        t, lang = self.text, self.lang
        if lang == "c":
            return t.startswith("//", i)
        return t[i] == "#" and (lang == "py" or i == 0 or t[i - 1] in " \t\n")

    def in_code(self, i):
        t = self.text
        if self.comment_starts(i):
            end = t.find("\n", i)
            end = len(t) if end == -1 else end
            self.comment[-1] += t[i:end]
            return end
        found = self.opener(i)
        if found is None:
            self.code[-1] += t[i]
            return i + 1
        kind, delim = found
        self.code[-1] += " "
        if kind == "block":
            self.block_end = delim[1]
            return i + len(delim[0])
        self.quote = delim
        return i + len(delim)

    def run(self):
        i, n = 0, len(self.text)
        while i < n:
            ch = self.text[i]
            if ch == "\n":
                self.newline()
                i += 1
            elif ch == "\r":
                i += 1
            elif self.block_end:
                if self.text.startswith(self.block_end, i):
                    i += len(self.block_end)
                    self.block_end = None
                else:
                    self.comment[-1] += ch
                    i += 1
            elif self.quote:
                i = self.in_string(i)
            else:
                i = self.in_code(i)
        return self.code, self.comment


def strip(text, lang):
    """([code per line], [comment text per line]); strings are blanked, comments moved aside."""
    return Scanner(text, lang).run()


# ------------------------------------------------------------------ literals


def value(literal):
    """The number a literal spells, signs and suffixes included."""
    s = literal.lstrip("-").replace("_", "")
    try:
        num = int(s, HEX_BASE) if s[:HEX_PREFIX].lower() == "0x" else float(s.rstrip("uUlLfFdDnN"))
    except ValueError:
        return float("nan")  # never equal to an allowed number, so it is a finding
    return -num if literal.startswith("-") else num


def is_unary_minus(code, start):
    """True when the `-` just before start negates the literal rather than subtracting it."""
    j = start - 1
    if j < 0 or code[j] != "-":
        return False
    k = j - 1
    while k >= 0 and code[k] in " \t":
        k -= 1
    return k < 0 or not (code[k].isalnum() or code[k] in "_)]")


def enclosing_call(code, start):
    """The name of the call whose argument list holds position `start`, or ''."""
    depth = 0
    for i in range(start - 1, -1, -1):
        if code[i] == ")":
            depth += 1
        elif code[i] == "(":
            if depth == 0:
                return re.search(r"[\w$]*\s*$", code[:i]).group(0).strip()
            depth -= 1
    return ""


def is_rounding_digits(code, m):
    """True when the literal is the last argument of round(), .round(), .toFixed() or .toPrecision()."""
    return (re.match(r"\s*\)", code[m.end():]) is not None
            and re.search(r"[(,]\s*$", code[:m.start()]) is not None
            and enclosing_call(code, m.start()) in ROUNDING_CALLS)


def literals(code):
    """[literal text] of every number in a stripped code line, a unary minus included."""
    out = []
    for m in NUMBER.finditer(code):
        if is_rounding_digits(code, m):
            continue
        text = m.group(0)
        out.append("-" + text if is_unary_minus(code, m.start()) else text)
    return out


# ------------------------------------------------------------------ added lines of a branch


def added_lines(root, base):
    """{path: {line number}} of lines added in base...HEAD."""
    out = gate.git(root, "-c", "core.quotepath=false", "diff", "-U0", "--no-color", "--diff-filter=ACMRT",
                   f"{base}...HEAD")
    found, path = {}, None
    for line in out.splitlines():
        if line.startswith("+++ "):
            path = gate.normalise(line[len("+++ b/"):].split("\t")[0]) if line != "+++ /dev/null" else None
        elif line.startswith("@@") and path:
            m = re.match(r"@@ -\S+ \+(?P<start>\d+)(?:,(?P<count>\d+))? @@", line)
            first = int(m.group("start"))
            count = int(m.group("count") if m.group("count") is not None else 1)
            found.setdefault(path, set()).update(range(first, first + count))
    return found


def config_block(config):
    """The validated `magic` block as (allow set, constants globs, fail_after date); ValueError if bad."""
    block = config.get("magic", {}) if isinstance(config, dict) else {}
    if not isinstance(block, dict):
        raise ValueError(".testing.json: magic must be an object")
    unknown = [k for k in block if k not in BLOCK_KEYS]
    if unknown:
        raise ValueError(f".testing.json: magic has unknown key {unknown[0]}")
    allow = block.get("allow", [])
    ok = isinstance(allow, list) and all(isinstance(n, (int, float)) and not isinstance(n, bool) for n in allow)
    if not ok:
        raise ValueError(".testing.json: magic.allow must be a list of numbers")
    constants = block.get("constants", DEFAULT_CONSTANTS)
    if not (isinstance(constants, list) and all(isinstance(g, str) for g in constants)):
        raise ValueError(".testing.json: magic.constants must be a list of glob strings")
    try:
        fail_after = datetime.date.fromisoformat(block.get("fail_after", DEFAULT_FAIL_AFTER))
    except (TypeError, ValueError) as exc:
        raise ValueError(".testing.json: magic.fail_after must be a YYYY-MM-DD date") from exc
    return {float(n) for n in allow}, constants, fail_after


def judge_file(text, lang, wanted, allowed):
    """[(line number, literal, trimmed line)] for the wanted lines of one file."""
    code, comment = strip(text, lang)
    raw = text.split("\n")
    found = []
    for no in sorted(wanted):
        if no > len(code) or SUPPRESS.search(comment[no - 1]) or CONSTANT_DEF[lang].match(code[no - 1]):
            continue
        for lit in literals(code[no - 1]):
            if value(lit) not in allowed:
                found.append((no, lit, raw[no - 1].strip()))
    return found


def vendored_paths(root, paths):
    """Resolve committed attributes without local, global or info/attributes overrides."""
    if not paths:
        return set()
    head = gate.git(root, 'rev-parse', 'HEAD').strip()
    objects = gate.git(root, 'rev-parse', '--path-format=absolute', '--git-path', 'objects').strip()
    env = {key: value for key, value in os.environ.items()
           if key not in {'GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE'}}
    env.update(GIT_OBJECT_DIRECTORY=objects, GIT_ATTR_NOSYSTEM='1')
    with tempfile.TemporaryDirectory(prefix='magic-attributes-') as directory:
        gate.git(root, 'init', '--bare', '--template=', directory)
        command = ['git', f'--git-dir={directory}', '-c', f'core.attributesFile={os.devnull}',
                   'check-attr', f'--source={head}', '-z', '--stdin', 'linguist-vendored']
        try:
            proc = subprocess.run(command, input='\0'.join(paths) + '\0', capture_output=True,
                                  text=True, encoding='utf-8', env=env)
        except OSError as exc:
            raise gate.GitError(f'cannot read vendor attributes: {exc}') from exc
    if proc.returncode != 0:
        raise gate.GitError(proc.stderr.strip() or 'cannot read vendor attributes')
    fields = iter(proc.stdout.rstrip('\0').split('\0'))
    return {path for path, attribute, value in zip(fields, fields, fields) if value in {'set', 'true'}}


def find(root, base, config):
    """([(path, line, literal, text)], count of added source lines judged, fail_after)."""
    allow, constants, fail_after = config_block(config)
    allowed = allow | ALWAYS_ALLOWED
    cfg = gate.parse_config(config)
    found, judged = [], 0
    added = added_lines(root, base)
    vendored = vendored_paths(root, added)
    for path, wanted in sorted(added.items()):
        lang = LANG.get(os.path.splitext(path)[1].lower())
        if lang is None or gate.classify(path, cfg) != "source":
            continue
        if path in vendored or any(gate.glob_match(g, path) for g in constants):
            continue
        text = gate.git(root, "show", f"HEAD:{path}")
        judged += len(wanted)
        found += [(path, *f) for f in judge_file(text, lang, wanted, allowed)]
    return found, judged, fail_after


def report(found, judged, failing):
    """The check's lines: findings (capped), then one fix line; or the ok line."""
    if not found:
        return [f"ok: no magic numbers in {judged} added lines"]
    tag = "" if failing else "WARN "
    lines = [f'{tag}{p}:{no}: {lit} in "{text}"' for p, no, lit, text in found[:MAX_SHOWN]]
    if len(found) > MAX_SHOWN:
        lines.append(f"+{len(found) - MAX_SHOWN} more")
    return lines + [tag + FIX]


def gate_check(root, base, config, today=None):
    """land_gate interface: (code, lines). Findings fail on or after fail_after, warn before it."""
    today = today or datetime.date.today()
    try:
        found, judged, fail_after = find(str(root), base, config)
        gate.changed_paths(str(root), base)  # an unknown base must be an error, not an empty diff
    except gate.GitError as exc:
        return EXIT_ERROR, [f"git error: {exc}"]
    except ValueError as exc:
        return EXIT_ERROR, [str(exc)]
    failing = today >= fail_after
    lines = report(found, judged, failing)
    return (EXIT_FAIL if found and failing else EXIT_PASS), lines


def main(argv=None):
    ap = argparse.ArgumentParser(description="Find magic numbers on the lines a branch adds.")
    ap.add_argument("--repo", default=".", help="repository path (default: current directory)")
    ap.add_argument("--base", default="origin/main", help="base ref (default: origin/main)")
    ap.add_argument("--json", action="store_true", help="print the code and findings as JSON")
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    try:
        root = gate.toplevel(args.repo)
        config = gate.read_json(root)
        if not isinstance(config, dict):
            raise ValueError(".testing.json must be an object")
        found, _, _ = find(root, args.base, config)
        code, lines = gate_check(root, args.base, config)
    except (gate.GitError, ValueError) as exc:
        print(f"magic_numbers: {exc}", file=sys.stderr)
        return EXIT_ERROR
    if args.json:
        rows = [{"path": p, "line": no, "literal": lit, "text": text} for p, no, lit, text in found]
        print(json.dumps({"code": code, "findings": rows, "lines": lines}, indent=JSON_INDENT))
    else:
        print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
