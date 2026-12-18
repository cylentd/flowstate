"""python audit.py <repo-path> -- read-only repo measurement for build-right.
Read-only, stdlib only, exit 0. Only git call: `git -C <repo> ls-files`.
"""
import ast
import fnmatch
import json
import re
import subprocess
import sys
from pathlib import Path

SRC_EXTS = {".py", ".js", ".ts", ".css", ".html", ".ps1"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv"}
JS_FUNC_RE = re.compile(
    r"(?:function\s+(\w+)\s*\(|(\w+)\s*=\s*\([^)]*\)\s*=>|(\w+)\s*\([^)]*\)\s*\{)"
)
COLOR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
CUSTOM_PROP_RE = re.compile(r"--[A-Za-z0-9_-]+\s*:")
SECRET_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{36}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(password|secret|token|api_key)\s*[=:]\s*['\"][^'\"]{8,}", re.I),
]

def read_lines(path: Path):
    try:
        return path.read_text(errors="ignore").splitlines()
    except Exception:
        return []
def get_files(repo: Path):
    try:
        r = subprocess.run(["git", "-C", str(repo), "ls-files"],
                            capture_output=True, text=True, check=True)
        mode = "git ls-files"
        all_files = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
    except Exception:
        mode = "os.walk (not a git repo)"
        all_files = [str(p.relative_to(repo)).replace("\\", "/") for p in repo.rglob("*")
                     if p.is_file() and not any(part in SKIP_DIRS for part in p.parts)]
    src_files = [f for f in all_files if Path(f).suffix in SRC_EXTS]
    return all_files, src_files, mode
def worst_files(src_files, repo):
    sized = sorted(((len(read_lines(repo / f)), f) for f in src_files), reverse=True)
    print("== worst files == (top 10 by line count, worst first)")
    for n, f in sized[:10]:
        flag = " OVER" if n > 500 else ""
        print(f"{f}: {n} lines{flag}")
    over = sum(1 for n, _ in sized if n > 500)
    print(f"summary: {over} file(s) over 500 lines")
    return over
def py_long_functions(path: Path):
    try:
        tree = ast.parse(path.read_text(errors="ignore"))
    except SyntaxError:
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = getattr(node, "end_lineno", None)
            if end is None:
                continue
            length = end - node.lineno + 1
            if length > 60:
                out.append((node.lineno, node.name, length))
    return out

def js_long_functions(path: Path):
    lines = read_lines(path)
    stack, depth, out = [], 0, []
    for i, line in enumerate(lines, 1):
        m = JS_FUNC_RE.search(line)
        opens, closes = line.count("{"), line.count("}")
        if m and depth <= 1 and opens > 0:
            name = m.group(1) or m.group(2) or m.group(3)
            stack.append((name, i, depth))
        depth += opens - closes
        while stack and depth <= stack[-1][2]:
            name, start, _ = stack.pop()
            length = i - start + 1
            if length > 60:
                out.append((start, name, length))
    return out

def long_functions(src_files, repo):
    print("== long functions == (over 60 lines; Python via ast, JS/TS via a brace-depth heuristic)")
    findings = []
    for f in sorted(src_files):
        p = repo / f
        if p.suffix == ".py":
            hits = py_long_functions(p)
        elif p.suffix in (".js", ".ts"):
            hits = js_long_functions(p)
        else:
            continue
        for lineno, name, length in hits:
            findings.append((length, f, lineno, name))
    findings.sort(reverse=True)
    for length, f, lineno, name in findings:
        print(f"{f}:{lineno} {name} ({length} lines)")
    print(f"summary: {len(findings)} function(s) over 60 lines")
    return len(findings)

def tests_section(repo: Path):
    has_dir = (repo / "tests").is_dir()
    count = 0
    for pat in ("test_*.py", "*.test.js", "*.test.ts", "*.spec.*"):
        count += len(list(repo.rglob(pat)))
    pytest_ini = (repo / "pytest.ini").exists()
    pyproject = repo / "pyproject.toml"
    pytest_toml = pyproject.exists() and "[tool.pytest" in pyproject.read_text(errors="ignore")
    pkg_test = False
    pkg = repo / "package.json"
    if pkg.exists():
        try:
            script = json.loads(pkg.read_text(errors="ignore")).get("scripts", {}).get("test", "")
            pkg_test = bool(script) and "no test specified" not in script
        except Exception:
            pass
    print("== tests/ ==")
    print(f"tests/: {'yes' if has_dir else 'no'}, {count} test file(s) found, "
          f"runner config: pytest.ini={pytest_ini} pyproject={pytest_toml} package.json={pkg_test}")
    print(f"summary: {'has' if has_dir else 'missing'} tests/, {count} test file(s)")
    return 0 if has_dir else 1

def generated_files(repo: Path, all_files, mode):
    print("== tracked generated files ==")
    if mode != "git ls-files":
        print("summary: not a git repo, skipping tracked-file check")
        return 0
    marked = set()
    ga = repo / ".gitattributes"
    if ga.exists():
        for line in ga.read_text(errors="ignore").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            parts = s.split()
            if "-diff" in parts[1:] or any("merge=ours" in a for a in parts[1:]):
                marked.add(parts[0])
    findings = []
    for f in all_files:
        if f.replace("\\", "/").startswith("tests/golden/"):
            continue
        p = repo / f
        size = p.stat().st_size if p.exists() else 0
        tagged = any(fnmatch.fnmatch(f, patt) or Path(f).name == patt for patt in marked)
        if tagged or size > 500 * 1024:
            findings.append((size, f, "gitattributes" if tagged else "size"))
    findings.sort(reverse=True)
    for size, f, why in findings:
        print(f"{f}: {size} bytes ({why})")
    print(f"summary: {len(findings)} tracked generated/oversized file(s)")
    return len(findings)

def unpinned_deps(repo: Path):
    print("== unpinned deps ==")
    out = []
    for req in repo.glob("requirements*.txt"):
        for i, line in enumerate(read_lines(req), 1):
            s = line.strip()
            if s and not s.startswith("#") and "==" not in s:
                out.append(f"{req.relative_to(repo)}:{i}")
    pkg = repo / "package.json"
    if pkg.exists():
        try:
            data = json.loads(pkg.read_text(errors="ignore"))
        except Exception:
            data = {}
        for key in ("dependencies", "devDependencies"):
            for name, ver in data.get(key, {}).items():
                if isinstance(ver, str) and (ver.startswith(("^", "~")) or ver in ("*", "latest")):
                    out.append(f"package.json:{name}")
    in_deps, in_array = False, False
    for i, line in enumerate(read_lines(repo / "pyproject.toml"), 1):
        s = line.strip()
        if s.startswith("["):
            in_deps, in_array = "dependencies" in s, False
        elif not in_array and re.match(r"dependencies\s*=\s*\[", s):
            in_deps, in_array = True, not s.rstrip().endswith("]")
        elif in_array and s.startswith("]"):
            in_array = False
        elif (in_deps or in_array) and s and not s.startswith("#") and "==" not in s:
            out.append(f"pyproject.toml:{i}")
    for item in out:
        print(item)
    print(f"summary: {len(out)} unpinned dependency line(s)")
    return len(out)

def colour_literals(src_files, repo):
    print("== colour literals ==")
    counts = {}
    for f in src_files:
        if Path(f).suffix not in (".css", ".html", ".js", ".ts", ".py"):
            continue
        if "token" in Path(f).name.lower():
            continue
        lines = read_lines(repo / f)
        hits = [i for i, ln in enumerate(lines, 1)
                if COLOR_RE.search(ln) and not CUSTOM_PROP_RE.search(ln)]
        if hits:
            counts[f] = hits
    ranked = sorted(counts.items(), key=lambda kv: len(kv[1]), reverse=True)
    total = 0
    for f, hits in ranked[:10]:
        print(f"{f}: {len(hits)} match(es), lines {','.join(str(h) for h in hits[:20])}")
        total += len(hits)
    total_all = sum(len(h) for h in counts.values())
    print(f"summary: {total_all} colour literal(s) across {len(counts)} file(s)")
    return total_all

def secret_patterns(src_files, repo, self_path):
    print("== secret patterns ==")
    out = []
    for f in src_files:
        p = repo / f
        if "tests/fixtures" in f.replace("\\", "/"):
            continue
        if p.name.endswith((".example", ".sample")) or p.resolve() == self_path:
            continue
        for i, line in enumerate(read_lines(p), 1):
            if any(pat.search(line) for pat in SECRET_PATTERNS):
                out.append(f"{f}:{i}")
    for item in out:
        print(item)
    print(f"summary: {len(out)} possible secret(s)")
    return len(out)

FIX_ORDER = [("secret patterns", "secrets"), ("tracked generated files", "generated"),
             ("tests/", "tests"), ("unpinned deps", "deps"), ("worst files", "worst"),
             ("long functions", "funcs"), ("colour literals", "colour")]

def fix_order(counts):
    print("== fix order ==")
    for name, key in FIX_ORDER:
        if counts[key]:
            print(f"{name}: {counts[key]}")

def main():
    if len(sys.argv) != 2:
        print("usage: python audit.py <repo-path>")
        return 0
    repo = Path(sys.argv[1]).resolve()
    all_files, src_files, mode = get_files(repo)
    print(f"audit: {repo} (file discovery: {mode}, {len(all_files)} files, {len(src_files)} source files)")
    counts = {}
    counts["worst"] = worst_files(src_files, repo)
    counts["funcs"] = long_functions(src_files, repo)
    counts["tests"] = tests_section(repo)
    counts["generated"] = generated_files(repo, all_files, mode)
    counts["deps"] = unpinned_deps(repo)
    counts["colour"] = colour_literals(src_files, repo)
    counts["secrets"] = secret_patterns(src_files, repo, Path(__file__).resolve())
    fix_order(counts)
    return 0

if __name__ == "__main__":
    sys.exit(main())
