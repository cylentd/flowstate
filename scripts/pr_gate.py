"""Check the committed PR range from the repository root. No installed skills required."""
import argparse
import ast
from collections import Counter
from fnmatch import fnmatchcase
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

# python -I leaves the script dir off sys.path; the sibling comes from the same trusted base.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import leak_scan  # noqa: E402

# Flowstate handwritten additions budget.
WARN, MAX = 1200, 2500
IGNORED = ("*.lock", "*-lock.json", "pnpm-lock.yaml", "npm-shrinkwrap.json", "go.sum",
           "*.min.*", "*.generated.*", "*.gen.*", "*_generated.*", "*.g.*", "*.map")
TEST = re.compile(r"(^|/)(tests?|__tests__|specs?)/|(^|/)test_|[._](test|spec|tests)\.", re.I)
ASSERT = re.compile(r"\b(?:assert\w*|expect|require|pytest\.(?:raises|warns))\s*(?:\.|\()")


def git(*args, data=None):
    result = subprocess.run(["git", *args], input=data, stdout=subprocess.PIPE, check=True)
    return result.stdout.decode("utf-8", "surrogateescape")


def changes(stats):
    fields = iter(stats.rstrip("\0").split("\0")) if stats else iter(())
    for row in fields:
        added, _, path = row.split("\t", 2)
        old, new = (path, path) if path else (next(fields), next(fields))
        yield old, new, added


def size(stats, generated=()):
    total = 0
    for _, path, added in changes(stats):
        file = PurePosixPath(path)
        if added == "-" or path in generated or "generated" in file.parts:
            continue
        if not any(fnmatchcase(file.name, pattern) for pattern in IGNORED):
            total += int(added)
    return ("fail" if total > MAX else "warn" if total >= WARN else "pass"), total


def generated_paths(base, paths):
    data = "".join(path + "\0" for path in paths).encode("utf-8", "surrogateescape")
    attrs = git("check-attr", "--source=" + base, "-z", "--stdin", "linguist-generated", data=data)
    fields = iter(attrs.split("\0"))
    return {path for path, _, value in zip(fields, fields, fields) if value in ("set", "true")}


def ownership(scopes, paths):
    owners = set()
    for path in paths:
        matches = []
        for key, scope in scopes.items():
            include, exclude = scope["paths"], scope.get("exclude", [])
            if not isinstance(include, list) or not isinstance(exclude, list):
                raise ValueError(f"Invalid paths or exclude in scope {key}")
            if any(fnmatchcase(path, p) for p in include) and not any(fnmatchcase(path, p) for p in exclude):
                matches.append(key)
        if len(matches) > 1:
            return [f"{path} has overlapping scopes. Adjust exclude in flowstate.json."]
        owners.update(matches)
    if len(owners) > 1:
        return ["Split changes by owner: " + ", ".join(sorted(owners))]
    return []


def assertions(path, source):
    if not path.endswith(".py"):
        return Counter({"file": len(ASSERT.findall(source))})
    counts = Counter()
    for func in ast.walk(ast.parse(source, filename=path)):
        if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for node in ast.walk(func):
                if isinstance(node, ast.Assert):
                    counts[func.name] += 1
                elif isinstance(node, ast.Call):
                    name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                    if name.startswith("assert") or name in ("raises", "warns"):
                        counts[func.name] += 1
    return counts


def disclosures(path, before, after, trailers):
    lost = assertions(path, before) - assertions(path, after)
    kinds = "Reapproved" if lost else "(?:Reapproved|Tightened)"
    missing = []
    if not re.search(rf"^Test-{kinds}:[ \t]+{re.escape(path)}(?:::\S+)?[ \t]+\S", trailers, re.M):
        missing.append(f"Test-{kinds}: {path} <reason>")
    if lost and not re.search(r"^Assertion-Removed:[ \t]+\S", trailers, re.M):
        missing.append("Assertion-Removed: <reason>")
    return missing


def config(ref, path):
    if not git("ls-tree", ref, "--", path):
        return {}
    value = json.loads(git("show", f"{ref}:{path}"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return value


def check(base, head, event="pull_request"):
    fork = git("merge-base", base, head).strip()
    # Head attributes can also hide text additions from numstat with -diff.
    stats = git("--attr-source=" + fork, "diff", "--numstat", "-z", "-M", fork, head, "--")
    errors = []
    if event == "pull_request":
        paths = {p for old, new, _ in changes(stats) for p in (old, new)}
        level, lines = size(stats, generated_paths(fork, paths))
        print(f"Size {level}: {lines} handwritten additions")
        scopes = config(fork, "flowstate.json").get("scopes", {})
        errors = ownership(scopes, sorted(paths))
        if level == "fail":
            errors.append(f"Split the PR to stay within {MAX} additions.")
    frozen = {key.split("::")[0] for key in config(fork, "tests/.frozen.json").get("entries", {})}
    errors.extend(leak_scan.scan_commit(head))
    trailers = git("log", "--format=%(trailers:unfold)", f"{fork}..{head}", "--")
    for old, new, added in changes(stats):
        if old not in frozen and not TEST.search(old):
            continue
        if not git("ls-tree", fork, "--", old):
            continue
        before = after = ""
        if added != "-":
            before = git("show", f"{fork}:{old}")
            if git("ls-tree", head, "--", new):
                after = git("show", f"{head}:{new}")
        for missing in disclosures(old, before, after, trailers):
            errors.append(f"{old}: add commit trailer {missing}")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--event", choices=("pull_request", "merge_group"), default="pull_request")
    args = parser.parse_args()
    try:
        errors = check(args.base, args.head, args.event)
    except (OSError, subprocess.CalledProcessError, ValueError, SyntaxError, KeyError, TypeError, AttributeError) as exc:
        errors = [f"Cannot inspect PR. Check history and config: {exc}"]
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
