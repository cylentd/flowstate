"""honest_tests checks for JS/TS and Java test files, which are matched as masked text."""
import re

from honest_core import MESSAGES, Finding, Source, match_close, split_args, squash

# ------------------------------------------------------------------ JS / TS

JS_BLOCK = re.compile(r"(?<![\w$.])(it|test|describe|context|suite|specify)((?:\.[A-Za-z_]\w*)*)\s*\(")
JS_X = re.compile(r"(?<![\w$.])(xit|xdescribe|xtest|xspecify|fit|fdescribe|ftest)\s*\(")
JS_ASSERT = re.compile(r"(?<![A-Za-z0-9_$])(?:expect|assert|check|verify)\w*\s*[.(]"
                       r"|\.\s*(?:should|expect)\b|\bfail\s*\(|\bwaitForFunction\s*\(")
JS_SLEEP = re.compile(r"\.waitForTimeout\s*\(|(?<![\w$])sleep\s*\("
                      r"|\bawait\s+(?:timers\s*\.\s*)?setTimeout\s*\(|promisify\s*\(\s*setTimeout")
JS_EXPECT = re.compile(r"(?<![\w$.])expect\s*\(")
JS_MATCHER = re.compile(r"\s*\.\s*(not\s*\.\s*)?(toBe|toEqual|toStrictEqual|toBeTruthy)\s*\(")
JS_ASSERT_EQ = re.compile(r"(?<![\w$.])assert\s*\.\s*(equal|strictEqual|deepEqual|deepStrictEqual|ok)\s*\(")
JS_NODE_EQ = re.compile(r"(?<![\w$.])assert\s*\.\s*(?:strict\s*\.\s*)?"
                        r"(?:equal|strictEqual|deepEqual|deepStrictEqual)\s*\(")
JS_BRACKETS = re.compile(r"\([^()\[\]{}]+\)|\[[^()\[\]{}]+\]|\{[^()\[\]{}]+\}")
# A member chain ending in a three.js or DOM lookup: the value is the node, not a property of it.
JS_LOOKUP = re.compile(r"(?:await\s+)?(?:[\w$]+(?:\(\)|\[\])*\s*[?!]?\.\s*)+"
                       r"(?:getObjectBy(?:Name|Id|Property)|getElementById|querySelector(?:All)?)\(\)!?")
FN_ARG = re.compile(r"=>|\bfunction\b")
PLAIN_CHAIN = {"", "only", "skip", "concurrent", "serial", "fails"}


def js_skip_is_conditional(args):
    """Playwright's test.skip(condition, 'reason'): a runtime skip that says why."""
    if len(args) < 2 or args[0][:1] in "'\"`":
        return False
    last = args[-1]
    return last[:1] in "'\"`" and last[1:-1].strip() != "" and not FN_ARG.search(last)


def js_block_findings(src, add):
    for m in JS_BLOCK.finditer(src.masked):
        name, chain = m.group(1), [c for c in m.group(2).split(".") if c]
        open_idx = m.end() - 1
        close, args = src.call(open_idx)
        if close is None:
            continue
        if "only" in chain:
            add(m.start(), "FOCUS")
        if "skip" in chain:
            if name == "describe" or not js_skip_is_conditional(args):
                add(m.start(), "SKIP")
            continue
        runnable = name in ("it", "test") and set(chain) <= PLAIN_CHAIN
        if runnable and FN_ARG.search(src.masked[open_idx:close]) \
                and not JS_ASSERT.search(src.masked[open_idx:close]):
            add(m.start(), "NOASSERT")
    for m in JS_X.finditer(src.masked):
        add(m.start(), "SKIP" if m.group(1).startswith("x") else "FOCUS")


def js_sleep_findings(src, add):
    for m in JS_SLEEP.finditer(src.masked):
        add(m.start(), "SLEEP")
    for m in re.finditer(r"new\s+Promise\s*\(", src.masked):
        close = match_close(src.masked, m.end() - 1)
        inner = re.search(r"\bsetTimeout\s*\(", src.masked[m.end():close if close > 0 else None])
        if inner:
            add(m.end() + inner.start(), "SLEEP")


def js_tautology_findings(src, add):
    for m in JS_EXPECT.finditer(src.masked):
        close, args = src.call(m.end() - 1)
        mm = JS_MATCHER.match(src.masked, close + 1) if close is not None else None
        if not mm or mm.group(1) or len(args) != 1:
            continue
        _, inner = src.call(mm.end() - 1)
        if mm.group(2) == "toBeTruthy":
            hit = squash(args[0]) == "true"
        else:
            hit = len(inner) == 1 and squash(args[0]) != "" and squash(args[0]) == squash(inner[0])
        if hit:
            add(m.start(), "TAUTOLOGY")
    for m in JS_ASSERT_EQ.finditer(src.masked):
        _, args = src.call(m.end() - 1)
        if m.group(1) == "ok":
            hit = len(args) >= 1 and squash(args[0]) == "true"
        else:
            hit = len(args) >= 2 and squash(args[0]) != "" and squash(args[0]) == squash(args[1])
        if hit:
            add(m.start(), "TAUTOLOGY")


def is_lookup(masked_arg):
    """Whether the whole argument is a lookup call, judged with bracket contents emptied."""
    found = 1
    while found:
        masked_arg, found = JS_BRACKETS.subn(lambda m: m.group()[0] + m.group()[-1], masked_arg)
    return JS_LOOKUP.fullmatch(masked_arg) is not None


def js_big_equal_findings(src, add):
    for m in JS_NODE_EQ.finditer(src.masked):
        close = match_close(src.masked, m.end() - 1)
        if close == -1:
            continue
        compared = split_args(src.masked, src.masked, m.end() - 1, close)[:2]
        if any(is_lookup(arg) for arg in compared):
            add(m.start(), "BIG_EQUAL")


def check_js(path, text):
    src = Source(text, "js")
    out = []

    def add(idx, code):
        out.append(Finding(path, src.line(idx), code, MESSAGES[code]))

    js_block_findings(src, add)
    js_sleep_findings(src, add)
    js_tautology_findings(src, add)
    js_big_equal_findings(src, add)
    return out


# ------------------------------------------------------------------ Java

JAVA_SLEEP = re.compile(r"(?:\bThread|\bTimeUnit\s*\.\s*\w+)\s*\.\s*sleep\s*\(")
JAVA_DISABLED = re.compile(r"@(?:Disabled|Ignore)\b")
JAVA_TEST = re.compile(r"@(?:Test|ParameterizedTest|RepeatedTest)\b")
JAVA_ASSERT = re.compile(r"(?<![A-Za-z0-9_$])(?:assert|verify|expect|check|fail|should|then|andExpect)\w*\s*\("
                         r"|\.\s*should\w*\s*\(")
JAVA_EQ = re.compile(r"(?<![\w$])(assertEquals|assertSame|assertArrayEquals|assertTrue)\s*\(")


def java_annotation_args(src, m):
    """(close, args-as-text) of an annotation's parentheses, or (None, '') when it has none."""
    k = m.end()
    while k < len(src.masked) and src.masked[k] in " \t\r\n":
        k += 1
    if k < len(src.masked) and src.masked[k] == "(":
        close = match_close(src.masked, k)
        if close != -1:
            return close, src.text[k + 1:close]
    return None, ""


def java_method_body(masked, start):
    """(open, close) of the next method body after start, or None."""
    depth = 0
    for k in range(start, len(masked)):
        ch = masked[k]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and ch == ";":
            return None
        elif depth == 0 and ch == "{":
            close = match_close(masked, k)
            return (k, close) if close != -1 else None
    return None


def java_findings(src, add):
    for m in JAVA_SLEEP.finditer(src.masked):
        add(m.start(), "SLEEP")
    for m in JAVA_DISABLED.finditer(src.masked):
        _, args = java_annotation_args(src, m)
        if not re.search(r"\"\s*[^\s\"]", args):
            add(m.start(), "SKIP")
    for m in JAVA_TEST.finditer(src.masked):
        close, args = java_annotation_args(src, m)
        body = java_method_body(src.masked, close + 1 if close else m.end())
        if body is None or "expected" in args:
            continue
        lead = max(src.masked.rfind(c, 0, m.start()) for c in ";{}")
        if JAVA_DISABLED.search(src.masked, lead + 1, body[0]):
            continue
        if not JAVA_ASSERT.search(src.masked[body[0]:body[1]]):
            add(m.start(), "NOASSERT")
    for m in JAVA_EQ.finditer(src.masked):
        _, args = src.call(m.end() - 1)
        pair = args[1:3] if len(args) == 3 and args[0][:1] == '"' else args[:2]
        if m.group(1) == "assertTrue":
            hit = len(args) >= 1 and squash(args[-1] if len(args) == 2 else args[0]) == "true"
        else:
            hit = len(pair) == 2 and "(" not in pair[0] and squash(pair[0]) == squash(pair[1]) != ""
        if hit:
            add(m.start(), "TAUTOLOGY")


def check_java(path, text):
    src = Source(text, "java")
    out = []

    def add(idx, code):
        out.append(Finding(path, src.line(idx), code, MESSAGES[code]))

    java_findings(src, add)
    return out
