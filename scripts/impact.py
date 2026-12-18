#!/usr/bin/env python3
"""Which suites a branch's diff can break. `run_suites.py --base` and the land's `test_skip` read this.

    python scripts/impact.py --base origin/main --skips testsched   # exit 0: the diff cannot reach that suite

scripts/impact.json owns the explicit map, read as committed at the base. A path may sit in several areas;
each adds its suites. The core always runs. A test file an area claims runs itself. An opted-in area with only
test changes adds their readers instead of its usual suites. Static imports can establish a suite for an
unmapped Python module. Import and filename references can add other readers through tracked helpers.
Unresolved paths, shared gate files, an empty diff or an empty selection run everything.
The nightly full regression covers dependencies outside the map and static analysis."""
import argparse
import ast
import fnmatch
import json
import pathlib
import re
import subprocess
import sys
import tokenize
from collections import defaultdict

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "testsched"))
from testsched.repoconf import GATE_FILES  # noqa: E402

MAP_PATH = "scripts/impact.json"
MAP = ROOT / MAP_PATH
NO_MAP = {"core": [], "everything": [], "areas": {}}     # no area claims anything, so every path runs everything
TESTSCHED = "testsched"     # the land's test step: testsched/tests, not one file on disk
TEST_PREFIX = "test_"
TEST_FILES_KEY = "test_files"
READERS_MODE = "readers"
TESTSCHED_TESTS = "testsched/tests/"
FALLBACK_WARNING_PREFIX = "WARNING: full-suite fallback"
REASON_EMPTY_DIFF = "empty_diff"
REASON_SHARED_PATH = "shared_path"
REASON_NO_MAP = "no_map"
REASON_UNMAPPED_PATH = "unmapped_path"
REASON_UNRESOLVED_HELPER = "unresolved_helper"
REASON_AMBIGUOUS_IMPORT = "ambiguous_import"
REASON_IMPLICIT_PYTEST_READER = "implicit_pytest_reader"
REASON_STATIC_ANALYSIS_ERROR = "static_analysis_error"
REASON_EMPTY_SELECTION = "empty_selection"


def load():
    return json.loads(MAP.read_text(encoding="utf-8"))


def ref_map(ref, root=None):
    """The map as committed at `ref`; NO_MAP when that ref has none or invalid JSON."""
    target = ROOT if root is None else root
    shown = subprocess.run(["git", "-C", str(target), "show", f"{ref}:{MAP_PATH}"], capture_output=True, text=True,
                           encoding="utf-8")
    if shown.returncode != 0:
        return NO_MAP
    try:
        return json.loads(shown.stdout)
    except ValueError:
        return NO_MAP


def base_map(base, root=None):
    """The map as committed at `base`; NO_MAP when that ref has none."""
    return ref_map(base, root)


def _valid_strings(value):
    return isinstance(value, list) and all(isinstance(item, str) and bool(item.strip()) for item in value)


def _valid_new_paths(paths, added, forbidden):
    return all(not p.endswith("/") and p in added and p not in forbidden for p in paths)


def additive_new_file_map(base_cfg, head_cfg, added):
    """Return `head_cfg` only when it strictly adds exact mappings for newly added files."""
    if not added or base_cfg == NO_MAP or head_cfg == NO_MAP:
        return None
    try:
        if {k: v for k, v in base_cfg.items() if k != "areas"} != {k: v for k, v in head_cfg.items() if k != "areas"}:
            return None
        base_areas, head_areas = base_cfg["areas"], head_cfg["areas"]
        if not isinstance(base_areas, dict) or not isinstance(head_areas, dict):
            return None
        forbidden = set(GATE_FILES) | set(base_cfg.get("everything", ()))
        mapped_new = False
        for name, base_area in base_areas.items():
            head_area = head_areas.get(name)
            if not isinstance(head_area, dict):
                return None
            if ({k: v for k, v in base_area.items() if k not in ("paths", "suites")}
                    != {k: v for k, v in head_area.items() if k not in ("paths", "suites")}):
                return None
            bp, hp = base_area["paths"], head_area["paths"]
            bs, hs = base_area["suites"], head_area["suites"]
            if not (_valid_strings(bp) and _valid_strings(hp) and _valid_strings(bs) and _valid_strings(hs)):
                return None
            if not (set(bp) <= set(hp) and set(bs) <= set(hs)):
                return None
            extra = set(hp) - set(bp)
            if extra and not hs:
                return None
            if not _valid_new_paths(extra, added, forbidden):
                return None
            mapped_new = mapped_new or bool(extra)
        for name, head_area in head_areas.items():
            if name in base_areas:
                continue
            if not isinstance(head_area, dict) or set(head_area) != {"paths", "suites"}:
                return None
            hp, hs = head_area["paths"], head_area["suites"]
            if not (_valid_strings(hp) and _valid_strings(hs) and hp and hs):
                return None
            if not _valid_new_paths(hp, added, forbidden):
                return None
            mapped_new = True
        return head_cfg if mapped_new else None
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def owners(path, areas):
    """The areas that claim `path`: a trailing `/` is a directory, anything else a file."""
    return [name for name, area in areas.items()
            if any(path.startswith(p) if p.endswith("/") else path == p for p in area["paths"])]


POLICY = '.testing.json'


def approvals_only(before, after):
    try:
        old, new = json.loads(before), json.loads(after)
        left = old['freeze'].pop('approvals')
        right = new['freeze'].pop('approvals')
        return (type(left) is bool and type(right) is bool and left != right
                and json.dumps(old, sort_keys=True) == json.dumps(new, sort_keys=True))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def policy_toggle(base, head, root):
    fork = subprocess.run(['git', '-C', str(root), 'merge-base', base, head], capture_output=True, text=True)
    if fork.returncode:
        return False
    revisions = (fork.stdout.strip(), head)
    blobs = [subprocess.run(['git', '-C', str(root), 'show', f'{revision}:{POLICY}'],
                            capture_output=True) for revision in revisions]
    return all(blob.returncode == 0 for blob in blobs) and approvals_only(*(blob.stdout for blob in blobs))


def is_test_file(path):
    return pathlib.PurePosixPath(path).name.startswith(TEST_PREFIX)


def suite_sources():
    # Import lazily because the runner imports this selector.
    from run_suites import suite_paths

    return {path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8-sig", errors="replace")
            for path in suite_paths(ROOT)}


def reader_name(path):
    file = pathlib.PurePosixPath(path)
    return file.parent.name if file.stem == "__init__" else file.stem


def reader_closure(paths, sources=None, imports=None):
    """Follow source references and any supplied reverse import edges."""
    sources = suite_sources() if sources is None else sources
    imports = {} if imports is None else imports
    seen = set(paths)
    pending = list(seen)
    while pending:
        path = pending.pop()
        name = reader_name(path)
        readers = set(imports.get(path, ())) - seen
        if name:
            word = re.compile(rf"\b{re.escape(name)}\b")
            readers.update(candidate for candidate, source in sources.items()
                           if candidate not in seen and word.search(source))
        seen.update(readers)
        pending.extend(readers)
    return seen


def tracked_python():
    output = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z", "--", "*.py"])
    return {path for path in output.decode("utf-8", errors="surrogateescape").split("\0") if path}


def module_index(paths):
    """Index exact paths for relative imports and suffixes for repo-local import roots."""
    exact, absolute = defaultdict(set), defaultdict(set)
    for path in paths:
        file = pathlib.PurePosixPath(path)
        module = file.parent.parts if file.stem == "__init__" else file.with_suffix("").parts
        exact[module].add(path)
        for offset in range(len(module)):
            absolute[module[offset:]].add(path)
    return exact, absolute


def import_names(node):
    if isinstance(node, ast.Import):
        return [tuple(alias.name.split(".")) for alias in node.names]
    module = tuple(node.module.split(".")) if node.module else ()
    return [module, *(module + (alias.name,) for alias in node.names if alias.name != "*")]


def import_candidates(node, path, exact, absolute):
    level = node.level if isinstance(node, ast.ImportFrom) else 0
    parent = pathlib.PurePosixPath(path).parts[:-level] if level else ()
    index = exact if level else absolute
    for name in import_names(node):
        # Importing a submodule also loads its ancestor packages.
        for length in range(0 if level else 1, len(name) + 1):
            yield index.get(parent + name[:length], ())


def python_sources(paths):
    sources = {}
    for path in paths:
        with tokenize.open(ROOT / path) as source:
            sources[path] = source.read()
    return sources


def import_readers(sources):
    """Collect reverse import edges and flag module names with multiple local candidates."""
    exact, absolute = module_index(sources)
    readers, ambiguous = defaultdict(set), set()
    for path, source in sources.items():
        tree = ast.parse(source, filename=path)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for candidates in import_candidates(node, path, exact, absolute):
                if len(candidates) > 1:
                    ambiguous.update(candidates)
                for dependency in candidates:
                    readers[dependency].add(path)
    return readers, ambiguous


def import_closure(path, readers):
    seen, pending = {path}, [path]
    while pending:
        found = readers.get(pending.pop(), set()) - seen
        seen.update(found)
        pending.extend(found)
    return seen


def _resolve_static_suites(paths):
    """Return ({path: suites}, {path: failure_reason}) for unmapped Python modules."""
    eligible = {path for path in paths if path.endswith(".py") and (ROOT / path).is_file()}
    if not eligible:
        return {}, {}
    try:
        tracked = tracked_python()
        tracked_sources = python_sources(tracked)
        readers, ambiguous = import_readers(tracked_sources)
        suites = suite_sources()
        suite_names = suites.keys() | {path for path in tracked
                                      if path.startswith(TESTSCHED_TESTS) and is_test_file(path)}
        sources = {**suites, **tracked_sources}
    except (OSError, subprocess.CalledProcessError, SyntaxError, ValueError, RecursionError):
        return {}, {path: REASON_STATIC_ANALYSIS_ERROR for path in eligible}
    selected, failed = {}, {}
    for path in eligible & tracked:
        imported = import_closure(path, readers)
        if not (imported & suite_names):
            failed[path] = REASON_UNMAPPED_PATH
            continue
        reached = reader_closure(imported, sources, readers)
        if reached & ambiguous:
            failed[path] = REASON_AMBIGUOUS_IMPORT
            continue
        if any(pathlib.PurePosixPath(name).name == "conftest.py" for name in reached):
            failed[path] = REASON_IMPLICIT_PYTEST_READER
            continue
        # Every tracked non-suite helper reached must have a static suite reader, or its callers may be unresolved.
        helpers = (reached & tracked) - {path} - suite_names
        if any(not (import_closure(helper, readers) & suite_names) for helper in helpers):
            failed[path] = REASON_UNRESOLVED_HELPER
            continue
        selected[path] = {TESTSCHED if name.startswith(TESTSCHED_TESTS) else name for name in reached & suite_names}
    return selected, failed


def static_suites(paths):
    """Map unmapped modules to runnable suites when static imports establish a reader."""
    return _resolve_static_suites(paths)[0]


def _build_fallback(triggers):
    if not triggers:
        return None
    reasons = list(dict.fromkeys(item["reason"] for item in triggers))
    paths = list(dict.fromkeys(item["path"] for item in triggers if item["path"]))
    return {
        "reason": reasons[0] if len(reasons) == 1 else "multiple",
        "reasons": reasons,
        "paths": paths,
        "details": [item["detail"] for item in triggers],
    }


def format_fallback_warning(fallback):
    """Format a prominent single-line workflow warning for a full-suite fallback."""
    if not fallback:
        return None
    paths = ", ".join(fallback["paths"]) if fallback["paths"] else "<none>"
    details = "; ".join(fallback["details"])
    return f"{FALLBACK_WARNING_PREFIX} ({fallback['reason']}): paths=[{paths}] | {details}"


def emit_fallback_warning(pick, stream=None):
    """Write a full-suite fallback warning to stderr (or `stream`) when `pick` fell back."""
    line = format_fallback_warning(pick.get("fallback"))
    if line:
        print(line, file=sys.stderr if stream is None else stream, flush=True)
    return line


def select(paths, cfg=None, *, approvals_only_change=False, additive_map_change=False):
    """{"all": bool, "why": [one reason per line], "suites": [suite names and globs], "fallback": dict | None}"""
    cfg = load() if cfg is None else cfg
    suites, why = list(cfg["core"]), []
    wide = [] if paths else ["the diff is empty"]
    triggers = [] if paths else [{"path": None, "reason": REASON_EMPTY_DIFF, "detail": "the diff is empty"}]
    area_paths, unmapped = {}, []
    for path in paths:
        names = owners(path, cfg["areas"])
        if path == POLICY and approvals_only_change and cfg.get('approval_suites') and path not in cfg['everything']:
            suites.extend(cfg['approval_suites'])
            why.append(f'{path}: only freeze.approvals changed')
        elif path == MAP_PATH and additive_map_change:
            why.append(f'{path}: additive new-file mapping only')
        elif path in GATE_FILES or path in cfg["everything"]:
            detail = f"{path} is shared by every suite"
            wide.append(detail)
            triggers.append({"path": path, "reason": REASON_SHARED_PATH, "detail": detail})
        elif not names and path.endswith('.md') and any(path.startswith(prefix) for prefix in cfg.get('documentation_roots', [])):
            why.append(f'{path}: prose in a declared documentation directory')
        elif not names:
            unmapped.append(path)
        else:
            if is_test_file(path):
                suites.append(path)
            for name in names:
                area_paths.setdefault(name, []).append(path)
            why.append(f"{path}: {', '.join(names)}")
    derived, static_reasons = _resolve_static_suites(unmapped) if unmapped and not wide and cfg != NO_MAP else ({}, {})
    for path in unmapped:
        if path in derived:
            suites.extend(derived[path])
            why.append(f"{path}: static import readers")
        else:
            detail = f"no area owns {path}"
            wide.append(detail)
            reason = REASON_NO_MAP if cfg == NO_MAP else static_reasons.get(path, REASON_UNMAPPED_PATH)
            triggers.append({"path": path, "reason": reason, "detail": detail})
    reader_seeds = set()
    for name, owned_paths in area_paths.items():
        area = cfg["areas"][name]
        if area.get(TEST_FILES_KEY) == READERS_MODE and all(map(is_test_file, owned_paths)):
            reader_seeds.update(owned_paths)
        else:
            suites.extend(area["suites"])
    if reader_seeds and not wide:
        suites.extend(reader_closure(reader_seeds))
    if not suites:
        detail = "no suite was selected"
        if not wide:
            triggers.append({"path": None, "reason": REASON_EMPTY_SELECTION, "detail": detail})
        wide.append(detail)
    return {"all": bool(wide), "why": wide or why, "suites": sorted(set(suites)),
            "fallback": _build_fallback(triggers)}


def chosen(name, pick):
    return pick["all"] or any(fnmatch.fnmatchcase(name, g) for g in pick["suites"])


def changed(base, root=None):
    """The paths HEAD changed since it left `base`. A rename counts as both of its paths."""
    target = ROOT if root is None else root
    out = subprocess.check_output(["git", "-C", str(target), "diff", "--no-renames", "--name-only", "-z", f"{base}...HEAD"])
    return sorted(p for p in out.decode("utf-8", errors="surrogateescape").split("\0") if p)


def added_paths(base, root=None):
    """The paths HEAD added since it left `base` (status A only, no renames)."""
    target = ROOT if root is None else root
    out = subprocess.check_output(
        ["git", "-C", str(target), "diff", "--no-renames", "--diff-filter=A", "--name-only", "-z", f"{base}...HEAD"]
    )
    return {p for p in out.decode("utf-8", errors="surrogateescape").split("\0") if p}


def selection_for(base, root=None):
    if root is None:
        paths, cfg = changed(base), base_map(base)
        target = ROOT
    else:
        paths, cfg = changed(base, root), base_map(base, root)
        target = root
    toggle = POLICY in paths and cfg.get('approval_suites') and policy_toggle(base, 'HEAD', target)
    additive_map = False
    if MAP_PATH in paths and cfg != NO_MAP:
        head_cfg = ref_map('HEAD') if root is None else ref_map('HEAD', root)
        added = added_paths(base) if root is None else added_paths(base, root)
        merged = additive_new_file_map(cfg, head_cfg, added)
        if merged is not None:
            cfg, additive_map = merged, True
    pick = select(paths, cfg, approvals_only_change=toggle, additive_map_change=additive_map)
    emit_fallback_warning(pick)
    return pick


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", required=True)
    ap.add_argument("--skips", required=True, choices=[TESTSCHED], help="exit 0 when the diff leaves this suite out")
    ap.add_argument("--json", action="store_true", dest="as_json", help="print structured selection JSON")
    a = ap.parse_args(argv)
    pick = selection_for(a.base)
    runs = chosen(a.skips, pick)
    if a.as_json:
        print(json.dumps({"suite": a.skips, "runs": runs, **pick}))
        return 1 if runs else 0
    print(f"{a.skips} {'runs' if runs else 'skipped'}")
    for line in pick["why"]:
        print(f"  {line}")
    print(f"  suites: {'everything' if pick['all'] else ', '.join(pick['suites'])}")
    return 1 if runs else 0


if __name__ == "__main__":
    sys.exit(main())
