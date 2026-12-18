"""Flag AI-slop phrases and em-dash overuse in reader-facing copy.

Usage: python slop_scan.py <file> [<file> ...] [--json]
Exit codes: 0 clean, 1 findings, 2 could not run.
"""

import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

PATTERNS_PATH = Path(__file__).with_name("slop_patterns.json")

SKIP_TAGS = {"script", "style", "code", "pre", "svg", "noscript", "template"}
TEXT_ATTRS = {"alt", "title", "aria-label", "placeholder"}
# Inline tags do not end a block, so "<strong>not just</strong> fast, but" stays one sentence.
INLINE_TAGS = {
    "a", "abbr", "b", "bdi", "bdo", "cite", "data", "dfn", "em", "i", "kbd",
    "mark", "q", "s", "samp", "small", "span", "strong", "sub", "sup", "time",
    "u", "var", "wbr",
}
EM_DASH = "—"
WORD = re.compile(r"[A-Za-z0-9']+")


def load_patterns(path=PATTERNS_PATH):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    # A literal space in a pattern matches any whitespace run, so line wraps still match.
    phrases = [
        (p["label"], re.compile(p["regex"].replace(" ", r"\s+"), re.IGNORECASE))
        for p in data["phrases"]
    ]

    return phrases, data["limits"]


class Block:
    """A run of copy the reader sees as one unit, with a map back to source lines."""

    def __init__(self):
        self.segments = []

    def add(self, line, text):
        self.segments.append((line, text))

    @property
    def text(self):
        return "".join(text for _, text in self.segments)

    def line_at(self, offset):
        for line, text in self.segments:
            if offset < len(text):
                return line + text.count("\n", 0, offset)
            offset -= len(text)

        return self.segments[-1][0] if self.segments else 0


class _HtmlBlocks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self._current = Block()
        self._skip_depth = 0

    def _flush(self):
        if self._current.text.strip():
            self.blocks.append(self._current)
        self._current = Block()

    def handle_starttag(self, tag, attrs):
        if tag not in INLINE_TAGS:
            self._flush()
        if tag in SKIP_TAGS:
            self._skip_depth += 1
        if self._skip_depth:
            return
        for name, value in attrs:
            if name in TEXT_ATTRS and value:
                block = Block()
                block.add(self.getpos()[0], value)
                self.blocks.append(block)

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1
        if tag not in INLINE_TAGS:
            self._flush()

    def handle_data(self, data):
        if not self._skip_depth:
            self._current.add(self.getpos()[0], data)

    def close(self):
        super().close()
        self._flush()


def _blank_out(pattern, text, flags=0):
    """Remove matches but keep their newlines, so line numbers stay true."""
    return re.sub(pattern, lambda m: "\n" * m.group(0).count("\n"), text, flags=flags)


def _paragraph_blocks(lines):
    """Group [(line, text or None)] into blocks; None or blank text ends a block."""
    blocks, current = [], Block()
    for number, text in lines:
        if text is None or not text.strip():
            if current.segments:
                blocks.append(current)
            current = Block()
            continue
        current.add(number, text + "\n")
    if current.segments:
        blocks.append(current)

    return blocks


def _markdown_blocks(text):
    text = _blank_out(r"\A---\n.*?\n---\n", text, re.DOTALL)
    text = _blank_out(r"<!--.*?-->", text, re.DOTALL)
    lines, in_fence, previous_blank = [], False, True
    for number, line in enumerate(text.split("\n"), start=1):
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            lines.append((number, None))
            continue
        indented_code = previous_blank and line.startswith(("    ", "\t"))
        if in_fence or indented_code:
            lines.append((number, None))
            continue
        previous_blank = not line.strip()
        line = re.sub(r"`[^`]*`", "", line)
        line = re.sub(r"\]\([^)]*\)", "]", line)
        lines.append((number, line))

    return _paragraph_blocks(lines)


def extract_blocks(path):
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix in {".html", ".htm"}:
        parser = _HtmlBlocks()
        parser.feed(text)
        parser.close()
        return parser.blocks
    if suffix in {".md", ".markdown"}:
        return _markdown_blocks(text)

    return _paragraph_blocks(list(enumerate(text.split("\n"), start=1)))


def _finding(path, line, kind, label, excerpt):
    return {"file": str(path), "line": line, "kind": kind, "label": label, "excerpt": excerpt}


def scan(path, patterns=None):
    """Return (findings, words_scanned) for one file."""
    phrases, limits = patterns or load_patterns()
    blocks = extract_blocks(path)
    findings = []
    for block in blocks:
        text = block.text
        for label, regex in phrases:
            for match in regex.finditer(text):
                excerpt = " ".join(match.group(0).split())
                findings.append(_finding(path, block.line_at(match.start()), "phrase", label, excerpt))

    words = sum(len(WORD.findall(block.text)) for block in blocks)
    dash_lines = [
        block.line_at(m.start()) for block in blocks for m in re.finditer(EM_DASH, block.text)
    ]
    if words >= limits["em_dash_min_words"] and dash_lines:
        density = len(dash_lines) * 100 / words
        if density > limits["em_dash_per_100_words"]:
            label = f"{density:.1f} em-dashes per 100 words (limit {limits['em_dash_per_100_words']})"
            excerpt = f"{len(dash_lines)} in {words} words, lines {sorted(set(dash_lines))}"
            findings.append(_finding(path, dash_lines[0], "em-dash", label, excerpt))

    is_html = Path(path).suffix.lower() in {".html", ".htm"}
    if is_html and words < limits["html_min_words"]:
        label = f"only {words} words of visible copy"
        excerpt = "copy may be rendered by JavaScript; scan the file that holds it"
        findings.append(_finding(path, 1, "low-copy", label, excerpt))

    findings.sort(key=lambda f: f["line"])

    return findings, words


def main(argv):
    as_json = "--json" in argv
    files = [a for a in argv if a != "--json"]
    if not files:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        patterns = load_patterns()
        results = [scan(file, patterns) for file in files]
    except (OSError, ValueError, KeyError, re.error) as exc:
        print(f"slop_scan: {exc}", file=sys.stderr)
        return 2

    findings = [f for file_findings, _ in results for f in file_findings]
    words = sum(count for _, count in results)
    if as_json:
        print(json.dumps({"findings": findings, "words_scanned": words}, indent=2))
    else:
        for f in findings:
            print(f"{f['file']}:{f['line']}  {f['label']}  \"{f['excerpt']}\"")
        print(f"{len(findings)} finding(s) in {len(files)} file(s), {words} words scanned")

    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
