"""honest_tests checks for Python test files (pytest, unittest), built on the ast module."""
import ast
import re

from honest_core import MESSAGES, Finding


def dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def has_text(node):
    """An expression that can carry a reason: anything but an empty string literal."""
    if node is None:
        return False
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str) and node.value.strip() != ""
    return True


def kw(call, name):
    return next((k.value for k in call.keywords if k.arg == name), None)


def is_num(node, zero=None):
    ok = isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
        and not isinstance(node.value, bool)
    return ok and (zero is None or (node.value == 0) is zero)


def no_call(node):
    return not any(isinstance(n, ast.Call) for n in ast.walk(node))


def same(a, b):
    return ast.dump(a) == ast.dump(b)


MARKS = {"skip", "skipif", "xfail"}


def py_mark(name):
    """'skip', 'skipif' or 'xfail' for pytest.mark.<x> / mark.<x>, else None."""
    parts = name.split(".")
    if len(parts) >= 2 and parts[-2] == "mark" and parts[-1] in MARKS:
        return parts[-1]
    return None


def py_call_findings(node, add):
    name = dotted(node.func)
    if name is None:
        return
    last = name.rsplit(".", 1)[-1]
    a = node.args
    if name in ("time.sleep", "sleep") and not (a and is_num(a[0], zero=True)):
        add(node, "SLEEP")
    elif name == "asyncio.sleep" and a and is_num(a[0], zero=False):
        add(node, "SLEEP")
    elif last == "wait_for_timeout":
        add(node, "SLEEP")
    mark = py_mark(name)
    if mark == "skip" and not (has_text(a[0] if a else None) or has_text(kw(node, "reason"))):
        add(node, "SKIP")
    elif mark in ("skipif", "xfail") and not has_text(kw(node, "reason")):
        add(node, "SKIP")
    elif name in ("pytest.skip", "pytest.xfail") and not (
            has_text(a[0] if a else None) or has_text(kw(node, "reason"))):
        add(node, "SKIP")
    elif name == "unittest.skip" and not has_text(a[0] if a else None):
        add(node, "SKIP")
    elif name in ("unittest.skipIf", "unittest.skipUnless") and not (
            has_text(a[1] if len(a) > 1 else None) or has_text(kw(node, "reason"))):
        add(node, "SKIP")
    elif last == "skipTest" and not has_text(a[0] if a else None):
        add(node, "SKIP")
    if last in ("assertEqual", "assertEquals", "assertIs") and len(a) >= 2 \
            and same(a[0], a[1]) and no_call(a[0]):
        add(node, "TAUTOLOGY")
    elif last == "assertTrue" and a and isinstance(a[0], ast.Constant) and a[0].value is True:
        add(node, "TAUTOLOGY")


def py_assert_findings(node, add):
    t = node.test
    if isinstance(t, ast.Constant) and t.value:
        add(node, "TAUTOLOGY")
    elif isinstance(t, ast.Compare) and len(t.ops) == 1 and isinstance(t.ops[0], ast.Eq) \
            and same(t.left, t.comparators[0]) and no_call(t.left):
        add(node, "TAUTOLOGY")


# wait_for_function raises on timeout, so a test that ends on one asserts its condition came true.
ASSERTLIKE = {"raises", "warns", "deprecated_call", "fail", "skip", "skipTest", "xfail",
              "wait_for_function"}


def py_has_assertion(func):
    for n in ast.walk(func):
        if isinstance(n, ast.Assert):
            return True
        if isinstance(n, ast.Raise) and n.exc is not None:
            target = n.exc.func if isinstance(n.exc, ast.Call) else n.exc
            if (dotted(target) or "").endswith("AssertionError"):
                return True
        if isinstance(n, ast.Call):
            f = n.func
            last = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if last in ASSERTLIKE or last.lower().startswith(("assert", "check", "expect")):
                return True
    return False


def py_is_skipped(func):
    for d in func.decorator_list:
        name = dotted(d.func if isinstance(d, ast.Call) else d) or ""
        if "skip" in name.lower() or "xfail" in name.lower():
            return True
    return False


TRIES = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)
CONDITIONS = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Match) + TRIES
NESTED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


EXITS = (ast.Return, ast.Break, ast.Continue)


def is_condition(stmt):
    """A statement whose body may not run, or whose failure may be swallowed. A try with no except
    is cleanup (try/finally): every assert in it still runs, so it is transparent like `with`, unless
    its finally returns, breaks or continues, which discards the body's AssertionError."""
    if isinstance(stmt, TRIES):
        exits = any(isinstance(n, EXITS) for s in stmt.finalbody for n in ast.walk(s))
        return bool(stmt.handlers) or exits
    return isinstance(stmt, CONDITIONS)


def is_assertion_stmt(stmt):
    """An `assert`, or a bare `self.assertX(...)` / `m.assert_called...(...)` call statement."""
    if isinstance(stmt, ast.Assert):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        f = stmt.value.func
        last = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
        return last.lower().startswith("assert")
    return False


def cond_asserts(func):
    """Assertion statements in `func` that sit under an if/for/while/try/match body.
    `with` blocks are transparent; nested functions and classes are not the test's own."""
    out = []

    def walk(stmts, inside):
        for s in stmts:
            if isinstance(s, NESTED):
                continue
            if inside and is_assertion_stmt(s):
                out.append(s)
            deeper = inside or is_condition(s)
            for field in ("body", "orelse", "finalbody"):
                walk(getattr(s, field, None) or [], deeper)
            for h in getattr(s, "handlers", None) or []:
                walk(h.body, True)
            for c in getattr(s, "cases", None) or []:
                walk(c.body, True)

    walk(func.body, False)
    return out


def function_spans(tree):
    """[(first line, last line, name)] of each outermost function, decorators included."""
    spans = []

    def walk(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                first = min([child.lineno] + [d.lineno for d in child.decorator_list])
                spans.append((first, child.end_lineno or child.lineno, child.name))
            else:
                walk(child)

    walk(tree)
    return spans


def check_python(path, text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as exc:
        return [Finding(path, getattr(exc, "lineno", None) or 1, "SYNTAX", f"cannot parse ({exc})")]
    out = []
    # Calls inside a `while <condition>` loop: a sleep there is the interval of a poll, not a fixed wait.
    polled = {id(c) for w in ast.walk(tree) if isinstance(w, ast.While)
              and not isinstance(w.test, ast.Constant) for c in ast.walk(w)}

    def add(node, code):
        if code != "SLEEP" or id(node) not in polled:
            out.append(Finding(path, node.lineno, code, MESSAGES[code]))

    call_funcs = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            call_funcs.add(id(node.func))
            py_call_findings(node, add)
        elif isinstance(node, ast.Attribute) and id(node) not in call_funcs:
            if py_mark(dotted(node) or ""):
                add(node, "SKIP")
        elif isinstance(node, ast.Assert):
            py_assert_findings(node, add)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if re.match(r"test(_|[A-Z])", node.name) and not py_is_skipped(node) \
                    and not py_has_assertion(node):
                add(node, "NOASSERT")
            if re.match(r"test(_|[A-Z])", node.name):
                for stmt in cond_asserts(node):
                    add(stmt, "COND_ASSERT")
    spans = function_spans(tree)

    def owner(line):
        return next((n for a, b, n in spans if a <= line <= b), "<module>")

    return [f._replace(func=owner(f.line)) for f in out]
