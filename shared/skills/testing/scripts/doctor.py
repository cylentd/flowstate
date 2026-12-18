#!/usr/bin/env python3
"""Audit a repository's fast test-strategy defaults and Flowstate scope conformance.

    doctor.py [--repo PATH] [--json] [--strict]

Checks both newly scaffolded and existing repositories for:
  - CHEAP_EQUALS_FULL          cheap test lane equals full test command
  - SHADOW_ONLY_SELECTOR       selector stuck in shadow/dry-run mode
  - MISSING_SCOPE_LAND_LANE    declared Flowstate scope has no land lane
  - MISSING_SCOPED_UI_EVIDENCE UI evidence lacks scoped exemptions across scopes
  - HAND_LISTED_IMPACT_MAP     hand-listed impact map instead of static discovery
  - SERIAL_READ_ONLY_CHECKS    independent read-only checks run serially
  - MISSING_WORKTREE_DEP_REUSE missing lockfile-matched worktree dependency reuse
  - MISSING_FALLBACK_WARNING   missing full-suite fallback warning contract

Exit 0 when clean (or warnings only without --strict), 1 when findings fail, 2 on config/git error.
"""
import argparse
import json
import os
import pathlib
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import land_gate as gate  # noqa: E402

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_ERROR = 2
FAIL = "fail"
WARN = "warn"
MIN_PARALLEL_CHECKS = 2
CONFORMANCE_TRIGGERS = ("flowstate.json", "land-lanes.json", "conductor-scopes.json")
EXEMPT_RE = re.compile(r"^\s*Conformance-Exempt:[ \t]*(\S.*)$", re.IGNORECASE | re.MULTILINE)
DEP_MANIFESTS = (
    "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "package.json",
    "pyproject.toml", "requirements.txt", "poetry.lock", "uv.lock",
    "Cargo.lock", "go.sum",
)
SHADOW_MODES = frozenset({"shadow", "dry-run", "dry_run", "observe", "passive"})
SHADOW_FLAGS = frozenset({"--shadow", "--dry-run", "--shadow-only"})
MANUAL_DISCOVERY_MODES = frozenset({"manual", "hand_listed", "hand-listed", "map", "static_map"})


def _read_optional_json(root, rel):
    """Return parsed dict for `root/rel`, None if absent, or raise ValueError if malformed."""
    path = pathlib.Path(root) / rel
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{rel}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{rel}: must be a JSON object")
    return data


def _finding(code, severity, source, message, remediation):
    return {
        "code": code,
        "severity": severity,
        "source": source,
        "message": message,
        "remediation": remediation,
    }


def _norm_cmd(cmd):
    if isinstance(cmd, list):
        return [str(part).strip() for part in cmd if str(part).strip()]
    if isinstance(cmd, str):
        return cmd.strip().split()
    return []


def _check_cheap_equals_full(testing, testsched, land_lanes):
    findings = []
    lanes = (testing or {}).get("lanes")
    if isinstance(lanes, dict):
        cheap_argv = _norm_cmd((lanes.get("cheap") or {}).get("argv"))
        full_argv = _norm_cmd((lanes.get("full") or {}).get("argv"))
        if cheap_argv and full_argv and cheap_argv == full_argv:
            findings.append(_finding(
                "CHEAP_EQUALS_FULL", FAIL, ".testing.json",
                "lanes.cheap.argv equals lanes.full.argv; cheap lane runs the full suite",
                "Point lanes.cheap at a static-impact selector (e.g. scripts/select_tests.py) "
                "and keep lanes.full for the complete suite.",
            ))
    if isinstance(testsched, dict):
        test_cmd = _norm_cmd(testsched.get("test"))
        full_cmd = _norm_cmd(testsched.get("test_full"))
        has_selector = bool(testsched.get("test_skip") or testsched.get("selector"))
        if test_cmd and full_cmd and test_cmd == full_cmd and not has_selector:
            findings.append(_finding(
                "CHEAP_EQUALS_FULL", FAIL, ".testsched.json",
                "test command equals test_full with no active test_skip/selector",
                "Add a static-impact test_skip or selector command so land runs only impacted tests.",
            ))
    if isinstance(land_lanes, dict):
        entries = land_lanes.get("lanes") if isinstance(land_lanes.get("lanes"), dict) else land_lanes
        for name, cfg in entries.items():
            if not isinstance(cfg, dict):
                continue
            cheap_cmd = _norm_cmd(cfg.get("cheap") or cfg.get("test"))
            full_cmd = _norm_cmd(cfg.get("full") or cfg.get("test_full"))
            if cheap_cmd and full_cmd and cheap_cmd == full_cmd:
                findings.append(_finding(
                    "CHEAP_EQUALS_FULL", FAIL, "land-lanes.json",
                    f"lane '{name}' sets cheap command equal to full command",
                    f"Give lane '{name}' a statically scoped cheap command distinct from its full suite.",
                ))
    return findings


def _is_shadow_obj(obj):
    if not isinstance(obj, dict):
        return False
    mode = str(obj.get("mode", "")).strip().lower()
    if mode in SHADOW_MODES:
        return True
    return bool(obj.get("shadow") or obj.get("shadow_only") or obj.get("dry_run"))


def _has_shadow_flag(cmd):
    return bool(set(_norm_cmd(cmd)) & SHADOW_FLAGS)


def _check_shadow_selectors(testing, testsched, land_lanes):
    findings = []
    strategy_sel = ((testing or {}).get("strategy") or {}).get("selection")
    cheap_lane = ((testing or {}).get("lanes") or {}).get("cheap") or {}
    cheap_sel = cheap_lane.get("selection")
    if (_is_shadow_obj(strategy_sel) or _is_shadow_obj(cheap_sel)
            or _has_shadow_flag(cheap_lane.get("argv"))):
        findings.append(_finding(
            "SHADOW_ONLY_SELECTOR", FAIL, ".testing.json",
            "test selector is configured in shadow/dry-run mode instead of active selection",
            "Graduate selection.mode to 'active' and remove --shadow/--dry-run flags once parity is confirmed.",
        ))
    if isinstance(testsched, dict):
        if _is_shadow_obj(testsched.get("selector")) or _has_shadow_flag(testsched.get("test_skip")):
            findings.append(_finding(
                "SHADOW_ONLY_SELECTOR", FAIL, ".testsched.json",
                "test_skip/selector runs in shadow/dry-run mode only",
                "Graduate the selector to active mode so skipped tests are actually omitted on cheap runs.",
            ))
    if isinstance(land_lanes, dict):
        entries = land_lanes.get("lanes") if isinstance(land_lanes.get("lanes"), dict) else land_lanes
        for name, cfg in entries.items():
            if not isinstance(cfg, dict):
                continue
            if (_is_shadow_obj(cfg.get("selection")) or _is_shadow_obj(cfg.get("selector"))
                    or _has_shadow_flag(cfg.get("cheap") or cfg.get("test"))):
                findings.append(_finding(
                    "SHADOW_ONLY_SELECTOR", FAIL, "land-lanes.json",
                    f"lane '{name}' uses a shadow-only test selector",
                    f"Graduate lane '{name}' selector to active selection.",
                ))
    return findings


def _declared_lane_names(land_lanes, testing, testsched, scopes):
    names = set()
    if isinstance(land_lanes, dict):
        entries = land_lanes.get("lanes") if isinstance(land_lanes.get("lanes"), dict) else land_lanes
        names.update(k for k, v in entries.items() if isinstance(v, dict))
    if isinstance(testing, dict) and isinstance(testing.get("scope_lanes"), dict):
        names.update(testing["scope_lanes"].keys())
    if isinstance(testsched, dict) and isinstance(testsched.get("scopes"), dict):
        names.update(testsched["scopes"].keys())
    for scope_name, cfg in scopes.items():
        if isinstance(cfg, dict) and (cfg.get("land_lane") or cfg.get("lane")):
            names.add(scope_name)
    return names


def _has_scoped_ui_evidence(testing, land_lanes, scopes):
    ui_cfg = ((testing or {}).get("strategy") or {}).get("ui_evidence")
    if isinstance(ui_cfg, dict):
        if ui_cfg.get("scoped_exemptions") is False:
            return False
        if ui_cfg.get("scoped_exemptions") is True:
            return True
    evidence = (testing or {}).get("evidence")
    if not isinstance(evidence, dict):
        return True
    paths = evidence.get("paths") or []
    if any(isinstance(p, str) and p.startswith("!") for p in paths):
        return True
    if any(isinstance(cfg, dict) and ("ui_evidence" in cfg or "evidence_exempt" in cfg)
           for cfg in scopes.values()):
        return True
    if isinstance(land_lanes, dict):
        entries = land_lanes.get("lanes") if isinstance(land_lanes.get("lanes"), dict) else land_lanes
        if any(isinstance(cfg, dict) and ("ui_evidence" in cfg or "evidence_exempt" in cfg)
               for cfg in entries.values()):
            return True
    return False


def _check_scopes_and_ui_evidence(flowstate, legacy_scopes, testing, testsched, land_lanes):
    findings = []
    scope_src = "flowstate.json" if flowstate is not None else "conductor-scopes.json"
    scope_doc = flowstate if flowstate is not None else legacy_scopes
    scopes = (scope_doc or {}).get("scopes") if isinstance((scope_doc or {}).get("scopes"), dict) else {}
    if scopes:
        lane_names = _declared_lane_names(land_lanes, testing, testsched, scopes)
        missing = sorted(name for name in scopes if name not in lane_names)
        if missing:
            findings.append(_finding(
                "MISSING_SCOPE_LAND_LANE", FAIL, scope_src,
                f"declared scope(s) missing a land lane: {', '.join(missing)}",
                "Add per-scope entries to land-lanes.json (or scopes.<name>.land_lane in flowstate.json).",
            ))
        if not _has_scoped_ui_evidence(testing, land_lanes, scopes):
            findings.append(_finding(
                "MISSING_SCOPED_UI_EVIDENCE", FAIL, ".testing.json",
                "UI evidence is configured across multiple scopes without scoped UI evidence exemptions",
                "Set strategy.ui_evidence.scoped_exemptions: true or declare per-scope ui_evidence/evidence_exempt rules.",
            ))
    elif (((testing or {}).get("strategy") or {}).get("ui_evidence") or {}).get("scoped_exemptions") is False:
        findings.append(_finding(
            "MISSING_SCOPED_UI_EVIDENCE", FAIL, ".testing.json",
            "strategy.ui_evidence.scoped_exemptions is explicitly disabled",
            "Set strategy.ui_evidence.scoped_exemptions: true to keep UI evidence checks scoped.",
        ))
    return findings


def _check_hand_listed_impact(root, testing):
    findings = []
    strategy_sel = ((testing or {}).get("strategy") or {}).get("selection") or {}
    discovery = str(strategy_sel.get("discovery", "")).strip().lower()
    if discovery in MANUAL_DISCOVERY_MODES:
        findings.append(_finding(
            "HAND_LISTED_IMPACT_MAP", FAIL, ".testing.json",
            f"strategy.selection.discovery is '{discovery}' instead of static discovery",
            "Switch strategy.selection.discovery to 'static' using AST/import discovery.",
        ))
    mutate = (testing or {}).get("mutate") or {}
    if isinstance(mutate, dict) and mutate.get("tests_for") and not mutate.get("select_command"):
        findings.append(_finding(
            "HAND_LISTED_IMPACT_MAP", WARN, ".testing.json",
            "mutate.tests_for uses a hand-listed glob map without mutate.select_command",
            "Configure mutate.select_command for static test discovery instead of maintaining tests_for by hand.",
        ))
    impact_path = pathlib.Path(root) / "scripts" / "impact.json"
    if impact_path.is_file() and discovery != "static":
        try:
            impact_data = json.loads(impact_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            impact_data = None
        if isinstance(impact_data, dict) and impact_data:
            findings.append(_finding(
                "HAND_LISTED_IMPACT_MAP", WARN, "scripts/impact.json",
                "hand-listed impact map scripts/impact.json present without static discovery",
                "Replace hand-maintained impact maps with static import discovery and set strategy.selection.discovery: 'static'.",
            ))
    return findings


def _check_serial_read_only_checks(testing, testsched, land_lanes):
    findings = []
    checks_cfg = ((testing or {}).get("strategy") or {}).get("checks") or {}
    execution = str(checks_cfg.get("execution", "")).strip().lower()
    if execution == "serial" or checks_cfg.get("parallel") is False:
        findings.append(_finding(
            "SERIAL_READ_ONLY_CHECKS", FAIL, ".testing.json",
            "read-only checks are configured to run serially",
            "Set strategy.checks.execution to 'parallel' for independent read-only checks.",
        ))
    if isinstance(testsched, dict):
        branch_checks = testsched.get("branch_checks")
        if (isinstance(branch_checks, list) and len(branch_checks) >= MIN_PARALLEL_CHECKS
                and not testsched.get("parallel_branch_checks") and execution != "parallel"):
            findings.append(_finding(
                "SERIAL_READ_ONLY_CHECKS", WARN, ".testsched.json",
                f"branch_checks chains {len(branch_checks)} read-only checks serially",
                "Enable parallel_branch_checks in .testsched.json or strategy.checks.execution: 'parallel' in .testing.json.",
            ))
    if isinstance(land_lanes, dict):
        entries = land_lanes.get("lanes") if isinstance(land_lanes.get("lanes"), dict) else land_lanes
        for name, cfg in entries.items():
            if not isinstance(cfg, dict):
                continue
            lane_checks = cfg.get("checks")
            if isinstance(lane_checks, list) and len(lane_checks) >= MIN_PARALLEL_CHECKS and cfg.get("parallel") is not True:
                findings.append(_finding(
                    "SERIAL_READ_ONLY_CHECKS", FAIL, "land-lanes.json",
                    f"lane '{name}' runs {len(lane_checks)} checks serially without parallel: true",
                    f"Set parallel: true on lane '{name}' for independent read-only checks.",
                ))
    return findings


def _has_worktree_dep_reuse(testing, flowstate, land_lanes):
    for doc in (testing, flowstate, land_lanes):
        if not isinstance(doc, dict):
            continue
        block = (doc.get("strategy") or {}).get("worktree_deps") or doc.get("worktree_deps") or doc.get("reuse_deps")
        if isinstance(block, dict) and block.get("enabled") is True and block.get("lockfiles") and block.get("paths"):
            return True
    return False


def _check_worktree_dep_reuse(root, testing, flowstate, land_lanes):
    root_path = pathlib.Path(root)
    has_manifest = any((root_path / name).is_file() for name in DEP_MANIFESTS)
    if not has_manifest and testing is None and flowstate is None and land_lanes is None:
        return []
    if _has_worktree_dep_reuse(testing, flowstate, land_lanes):
        return []
    return [_finding(
        "MISSING_WORKTREE_DEP_REUSE", WARN if testing is None else FAIL, ".testing.json",
        "lockfile-matched worktree dependency reuse is not configured",
        "Configure strategy.worktree_deps (enabled: true, base_ref: 'origin/main', lockfiles, paths) "
        "and reuse node_modules/.venv via junction or symlink on lockfile match.",
    )]


def _check_fallback_warning(testing, land_lanes):
    findings = []
    if isinstance(testing, dict):
        strat_warn = (((testing.get("strategy") or {}).get("selection") or {}).get("fallback_warning") is True)
        lane_warn = ((((testing.get("lanes") or {}).get("cheap") or {}).get("selection") or {}).get("fallback_warning") is True)
        if not (strat_warn or lane_warn):
            findings.append(_finding(
                "MISSING_FALLBACK_WARNING", FAIL, ".testing.json",
                "full-suite fallback warning contract is missing or disabled",
                "Set strategy.selection.fallback_warning: true and emit an explicit warning on full-suite fallback.",
            ))
    if isinstance(land_lanes, dict):
        entries = land_lanes.get("lanes") if isinstance(land_lanes.get("lanes"), dict) else land_lanes
        for name, cfg in entries.items():
            if not isinstance(cfg, dict):
                continue
            has_selector = bool(cfg.get("selector") or cfg.get("selection") or cfg.get("fallback"))
            if has_selector and cfg.get("fallback_warning") is not True:
                findings.append(_finding(
                    "MISSING_FALLBACK_WARNING", FAIL, "land-lanes.json",
                    f"lane '{name}' declares a selector/fallback without fallback_warning: true",
                    f"Set fallback_warning: true on lane '{name}' so full-suite fallbacks are never silent.",
                ))
    return findings


def audit(root):
    """Run all fast test-strategy conformance checks on `root` and return a structured report dict."""
    root_path = pathlib.Path(root).resolve()
    testing = _read_optional_json(root_path, ".testing.json")
    testsched = _read_optional_json(root_path, ".testsched.json")
    flowstate = _read_optional_json(root_path, "flowstate.json")
    legacy_scopes = _read_optional_json(root_path, "conductor-scopes.json") if flowstate is None else None
    land_lanes = _read_optional_json(root_path, "land-lanes.json")

    findings = []
    findings.extend(_check_cheap_equals_full(testing, testsched, land_lanes))
    findings.extend(_check_shadow_selectors(testing, testsched, land_lanes))
    findings.extend(_check_scopes_and_ui_evidence(flowstate, legacy_scopes, testing, testsched, land_lanes))
    findings.extend(_check_hand_listed_impact(root_path, testing))
    findings.extend(_check_serial_read_only_checks(testing, testsched, land_lanes))
    findings.extend(_check_worktree_dep_reuse(root_path, testing, flowstate, land_lanes))
    findings.extend(_check_fallback_warning(testing, land_lanes))

    fail_count = sum(1 for item in findings if item["severity"] == FAIL)
    warn_count = sum(1 for item in findings if item["severity"] == WARN)
    status = FAIL if fail_count else (WARN if warn_count else "pass")
    return {
        "repo": str(root_path),
        "status": status,
        "findings": findings,
        "counts": {"fail": fail_count, "warn": warn_count, "total": len(findings)},
    }


def format_report(report):
    lines = [f"test-strategy doctor: {report['status'].upper()} ({report['repo']})"]
    for item in report["findings"]:
        lines.append(f"[{item['code']}] ({item['severity']}) {item['source']}: {item['message']}")
        lines.append(f"  fix: {item['remediation']}")
    counts = report["counts"]
    lines.append(f"summary: {counts['fail']} fail, {counts['warn']} warn, {counts['total']} total")
    return "\n".join(lines)


def _conformance_exemption(root, base):
    log = gate.git(root, "log", f"{base}..HEAD", "--format=%B")
    match = EXEMPT_RE.search(log)
    return match.group(1).strip() if match else None


def gate_check(root, base, config):
    """land_gate interface: audit conformance when flowstate.json or land-lanes.json changes."""
    del config
    try:
        changed = gate.changed_paths(root, base)
        touched = [p for p in changed if pathlib.PurePosixPath(p).name in CONFORMANCE_TRIGGERS]
        if not touched:
            return EXIT_OK, ["no flowstate.json or land-lanes.json changes"]
        exempt = _conformance_exemption(root, base)
        if exempt:
            return EXIT_OK, [f"Conformance-Exempt: {exempt}"]
        report = audit(root)
    except gate.GitError as exc:
        return EXIT_ERROR, [f"git error: {exc}"]
    except ValueError as exc:
        return EXIT_ERROR, [str(exc)]
    if not report["findings"]:
        return EXIT_OK, [f"ok: fast test-strategy conformance clean ({', '.join(touched)})"]
    lines = [f"[{f['code']}] ({f['severity']}) {f['source']}: {f['message']} | fix: {f['remediation']}"
             for f in report["findings"]]
    code = EXIT_FAIL if report["counts"]["fail"] else EXIT_OK
    return code, lines


def main(argv=None):
    ap = argparse.ArgumentParser(description="Audit fast test-strategy defaults and scope conformance.")
    ap.add_argument("--repo", default=".", help="repository path (default: current directory)")
    ap.add_argument("--json", dest="as_json", action="store_true", help="emit JSON report")
    ap.add_argument("--strict", action="store_true", help="exit 1 on warnings as well as failures")
    args = ap.parse_args(argv)
    try:
        report = audit(args.repo)
    except ValueError as exc:
        print(f"doctor: {exc}", file=sys.stderr)
        return EXIT_ERROR
    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        print(format_report(report))
    if report["counts"]["fail"] or (args.strict and report["counts"]["warn"]):
        return EXIT_FAIL
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
