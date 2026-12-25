"""Shared by the honest_tests checks: the finding shape and the source scanning helpers."""
import bisect
import re
from collections import namedtuple

# `func` is the enclosing test function ("" when the checker does not know it).
Finding = namedtuple("Finding", "path line code message func", defaults=("",))
JAVA_TEXT_BLOCK = '"""'

MESSAGES = {
    "COND_ASSERT": "assertion inside if/for/while/try; one outcome per test, so parametrize "
                   "or split the test",
    "SLEEP": "fixed sleep; wait for the condition instead",
    "SKIP": "skip or disable with no reason; give one or delete the test",
    "FOCUS": "focused test left in; the rest of the suite is not running",
    "NOASSERT": "test has no assertion",
    "TAUTOLOGY": "assertion cannot fail",
    "BIG_EQUAL": "equality assertion on a scene or DOM node can exhaust memory when it fails; "
                 "use assert.ok(!node) or compare one field",
}


def squash(s):
    return re.sub(r"\s+", "", s)


def mask(text, lang, string=None, comment=None):
    """Same length as text, with comments and string contents blanked (newlines kept)."""
    out = list(text)
    n = len(text)

    def blank(a, b):
        for k in range(a, min(b, n)):
            if out[k] not in "\r\n":
                out[k] = " "

    i = 0
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j == -1 else j
            if comment is not None:
                comment(i, text[i + len("//"):j])
            blank(i, j)
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if comment is not None:
                comment(i, text[i + len("/*"):j if j != -1 else n])
            j = n if j == -1 else j + 2
            blank(i, j)
            i = j
        elif lang == "java" and text.startswith(JAVA_TEXT_BLOCK, i):
            start = i + len(JAVA_TEXT_BLOCK)
            j = text.find(JAVA_TEXT_BLOCK, start)
            j = n if j == -1 else j
            if string is not None:
                string(i, text[start:j])
            blank(start, j)
            i = j + len(JAVA_TEXT_BLOCK)
        elif c in "'\"" or (c == "`" and lang == "js"):
            k = i + 1
            while k < n and text[k] != c:
                if text[k] == "\\":
                    k += 1
                elif text[k] == "\n" and c != "`":
                    break
                k += 1
            if string is not None:
                string(i, text[i + 1:k])
            blank(i + 1, k)
            i = k + 1
        else:
            i += 1
    return "".join(out)


def match_close(masked, open_idx):
    """Index of the bracket closing the one at open_idx, or -1."""
    pair = {"(": ")", "{": "}", "[": "]"}
    o = masked[open_idx]
    c = pair[o]
    depth = 0
    for k in range(open_idx, len(masked)):
        if masked[k] == o:
            depth += 1
        elif masked[k] == c:
            depth -= 1
            if depth == 0:
                return k
    return -1


def split_args(masked, orig, open_idx, close_idx):
    """Top-level comma-separated arguments of the call at open_idx, as original text."""
    args, depth, start = [], 0, open_idx + 1
    for k in range(open_idx + 1, close_idx):
        ch = masked[k]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            args.append(orig[start:k].strip())
            start = k + 1
    last = orig[start:close_idx].strip()
    if last or args:
        args.append(last)
    return args


class Source:
    """Text of one file with a masked twin, and index-to-line lookup."""

    def __init__(self, text, lang, string=None, comment=None):
        self.text, self.lang = text, lang
        self.masked = mask(text, lang, string, comment)
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]

    def line(self, idx):
        return bisect.bisect_right(self.starts, idx)

    def call(self, open_idx):
        close = match_close(self.masked, open_idx)
        if close == -1:
            return None, []
        return close, split_args(self.masked, self.text, open_idx, close)
