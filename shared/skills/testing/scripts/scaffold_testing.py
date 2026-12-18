#!/usr/bin/env python3
"""Give a new project working test commands: the stack's native runner, lanes and a Testing section.

    scaffold_testing.py --stack python|node [--repo PATH]

The test half of build-right's day-one files. It writes what is missing and keeps what exists, printing what
it kept. It writes no test: the first real behavior starts with a failing test of its own.
"""
import argparse
import json
import pathlib
import sys

TEMPLATES = pathlib.Path(__file__).resolve().parent.parent / "templates" / "scaffold"
REPORT_ARGS = {"python": ["python", "-m", "pytest", "--junitxml={junit}"],
               "node": ["node", "--test", "--test-reporter=junit", "--test-reporter-destination={junit}"]}
ALL_TESTS = {"python": [], "node": ["tests/**/*.test.js"]}
PREREQUISITES = {"python": [["python", "-m", "pytest", "--version"]], "node": [["node", "--version"]]}
PREREQUISITE_TEXT = {"python": "Python and pytest", "node": "Node 22 or newer (its runner is built in)"}
EXAMPLE = {"python": "tests/test_core.py", "node": "tests/core.test.js"}
REUSE = {"python": {"tools": [["python", "--version"]], "deps": [["python", "-m", "pip", "freeze"]]},
         "node": {"tools": [["node", "--version"]], "deps": [["node", "--version"]]}}
CHEAP_TIMEOUT_S = 300  # five times the 60-second land target: a hang, not a slow day
FULL_TIMEOUT_S = 1800
READ_ONLY_CHECKS = ("lint", "magic", "rule-lint", "shape", "freeze", "diff-assertions")
LOCKFILES = {
    "python": ["uv.lock", "poetry.lock", "requirements.txt", "pyproject.toml"],
    "node": ["package-lock.json", "pnpm-lock.yaml", "yarn.lock"],
}
DEP_DIRS = {"python": [".venv"], "node": ["node_modules"]}
FILES = {
    "python": {
        "pytest.ini": "pytest.ini.txt",
        "tests/conftest.py": "conftest.py.txt",
        "scripts/select_tests.py": "select_tests.py.txt",
        "scripts/reuse_worktree_deps.py": "reuse_worktree_deps.py.txt",
    },
    "node": {
        "scripts/select_tests.py": "select_tests.py.txt",
        "scripts/reuse_worktree_deps.py": "reuse_worktree_deps.py.txt",
    },
}


def lanes_for(stack):
    base, everything = REPORT_ARGS[stack], ALL_TESTS[stack]
    shared = {"prerequisites": PREREQUISITES[stack], "reuse": REUSE[stack]}
    cheap_argv = ["python", "scripts/select_tests.py", "--stack", stack, "--junit", "{junit}"]
    return {"focused": {"argv": [*base, "{target}"], "prerequisites": PREREQUISITES[stack]},
            "cheap": {"argv": cheap_argv, "timeout_s": CHEAP_TIMEOUT_S,
                      "selection": {"mode": "active", "discovery": "static", "fallback_warning": True}, **shared},
            "full": {"argv": [*base, *everything], "timeout_s": FULL_TIMEOUT_S, **shared}}


def strategy_for(stack):
    return {
        "selection": {"mode": "active", "discovery": "static", "fallback_warning": True},
        "checks": {"execution": "parallel", "read_only": list(READ_ONLY_CHECKS)},
        "worktree_deps": {
            "enabled": True,
            "base_ref": "origin/main",
            "link_mode": "junction_or_symlink",
            "lockfiles": list(LOCKFILES[stack]),
            "paths": list(DEP_DIRS[stack]),
        },
        "ui_evidence": {"scoped_exemptions": True},
    }


def _write_config(root, stack, kept):
    path = root / ".testing.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    updated = dict(data)
    if "lanes" in updated:
        kept.append(".testing.json lanes")
    else:
        updated["lanes"] = lanes_for(stack)
    if "strategy" in updated:
        kept.append(".testing.json strategy")
    else:
        updated["strategy"] = strategy_for(stack)
    if updated != data or not path.is_file():
        path.write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8")


def _write_section(root, stack, kept):
    path = next((p for p in (root / "AGENTS.md", root / "CLAUDE.md") if p.is_file()), root / "CLAUDE.md")
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if "## Testing" in text:
        kept.append(f"{path.name} Testing section")
        return
    section = (TEMPLATES / "testing-section.md").read_text(encoding="utf-8")
    section = (section.replace("{example}", EXAMPLE[stack])
               .replace("{prerequisites}", PREREQUISITE_TEXT[stack])
               .replace("{stack}", stack))
    path.write_text((text + "\n" if text else "") + section, encoding="utf-8")


def scaffold(root, stack):
    """Write the stack's files into `root`; the names it kept instead of writing."""
    if stack not in REPORT_ARGS:
        raise ValueError(f"unknown stack {stack}; known: {', '.join(REPORT_ARGS)}")
    root = pathlib.Path(root)
    kept = []
    for rel, template in FILES[stack].items():
        target = root / rel
        if target.exists():
            kept.append(rel)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text((TEMPLATES / template).read_text(encoding="utf-8"), encoding="utf-8")
    (root / "tests").mkdir(exist_ok=True)
    _write_config(root, stack, kept)
    _write_section(root, stack, kept)
    return kept


def main(argv=None):
    ap = argparse.ArgumentParser(description="Write a new project's test commands.")
    ap.add_argument("--repo", default=".", help="repository path (default: current directory)")
    ap.add_argument("--stack", required=True, choices=sorted(REPORT_ARGS))
    a = ap.parse_args(argv)
    for name in scaffold(a.repo, a.stack):
        print(f"kept {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
