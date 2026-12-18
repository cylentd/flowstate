"""The hashing half of freeze.py: one test file's source -> {entry key: hash}.

What one entry is. A test's oracle is its body, its decorators (parametrize cases), and the
module-level names it reads: constants, fixtures, helpers, page objects. Hashing a test together
with everything it reads would make one edit to a shared helper re-approve hundreds of tests, so
each top-level definition is its own entry instead, and deleting an expected value changes exactly
the one entry that held it:
  - `path::name`        every top-level function (tests, fixtures, helpers) and non-test class
  - `path::Cls::test_x` each test method of a `Test*` class; `path::Cls` holds the class's
                        decorators, bases and every other statement in its body
  - `path::A` / `path::a,b`  a top-level assignment to plain names
  - `path::<module>`    everything else at top level (imports, `if` blocks, attribute or item
                        assignments), as one entry
  - a repeated name gets `#2`, `#3` in source order
A Python entry hashes a canonical dump of its AST (fields that are None or empty are left out, so
a Python upgrade that adds an empty field changes nothing), so comments, whitespace and docstrings
do not count. A file that does not parse, and every non-Python test file (JS, TS, Go, ...), is one
entry per file, keyed by its path, hashing the bytes with CRLF folded to LF.
"""
import ast
import hashlib
import re

DOC_OWNERS = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def digest(text):
    data = text.encode("utf-8") if isinstance(text, str) else text
    return hashlib.sha256(data).hexdigest()[:16]


def file_hash(data):
    return digest(data.replace(b"\r\n", b"\n"))


def strip_doc(body):
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        return body[1:]
    return body


def canon(node):
    """A stable text form of an AST: no positions, no docstrings, None and [] fields left out."""
    if isinstance(node, ast.AST):
        parts = [type(node).__name__]
        for name, value in ast.iter_fields(node):
            if name == "body" and isinstance(node, DOC_OWNERS):
                value = strip_doc(value)
            if value is None or value == []:
                continue
            parts.append(f"{name}={canon(value)}")
        return "(" + " ".join(parts) + ")"
    if isinstance(node, list):
        return "[" + ",".join(canon(x) for x in node) + "]"
    return repr(node)


def assigned_names(node):
    """'a' or 'a,b' for an assignment to plain names only, else None."""
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, ast.AnnAssign):
        targets = [node.target]
    else:
        return None
    names = []
    for t in targets:
        elts = t.elts if isinstance(t, (ast.Tuple, ast.List)) else [t]
        if not all(isinstance(e, ast.Name) for e in elts):
            return None
        names.append(",".join(e.id for e in elts))
    return "=".join(names)


def py_units(tree):
    """[(name, canonical text)] for one module, in source order."""
    units, rest = [], []
    for node in strip_doc(tree.body):
        if isinstance(node, FUNCS):
            units.append((node.name, canon(node)))
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            others = []
            for item in strip_doc(node.body):
                if isinstance(item, FUNCS) and item.name.startswith("test"):
                    units.append((f"{node.name}::{item.name}", canon(item)))
                else:
                    others.append(item)
            shell = ast.ClassDef(name=node.name, bases=node.bases, keywords=node.keywords,
                                 body=others, decorator_list=node.decorator_list)
            units.append((node.name, canon(shell)))
        elif isinstance(node, ast.ClassDef):
            units.append((node.name, canon(node)))
        elif assigned_names(node):
            units.append((assigned_names(node), canon(node)))
        else:
            rest.append(node)
    if rest:
        units.append(("<module>", canon(rest)))
    return units


def entries_for(path, data):
    """{key: hash} for one frozen file."""
    if path.endswith(".py"):
        try:
            tree = ast.parse(data, filename=path)
        except (SyntaxError, ValueError):
            return {path: file_hash(data)}
        out, seen = {}, {}
        for name, text in py_units(tree):
            seen[name] = seen.get(name, 0) + 1
            key = f"{path}::{name}" + (f"#{seen[name]}" if seen[name] > 1 else "")
            out[key] = digest(text)
        return out
    return {path: file_hash(data)}


def constant_entry(path, name, data):
    """(key, hash) of the top-level assignment to `name` in `data`, or None."""
    try:
        tree = ast.parse(data, filename=path)
    except (SyntaxError, ValueError):
        return None
    for node in tree.body:
        names = assigned_names(node)
        if names and name in re.split(r"[,=]", names):
            return f"{path}::{name}", digest(canon(node))
    return None
