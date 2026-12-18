"""Lightweight scope conformance bridge for Flowstate preflight and registration hooks."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SCOPE_CONFIG_FILES = ("flowstate.json", "land-lanes.json", "conductor-scopes.json")
TESTING_SCRIPTS_REL = Path("testing") / "scripts" / "doctor.py"
SKILLS_ANCESTOR_DEPTH = 3  # .../skills/flowstate/scripts/flowstate_core/scope_conformance.py -> parents[3] is .../skills


def has_scope_config(repo_root: Path) -> bool:
    return any((repo_root / name).is_file() for name in SCOPE_CONFIG_FILES)


def _load_doctor_module():
    skills_dir = Path(__file__).resolve().parents[SKILLS_ANCESTOR_DEPTH]
    candidate = skills_dir / TESTING_SCRIPTS_REL
    if not candidate.is_file():
        return None
    spec = importlib.util.spec_from_file_location("_flowstate_testing_doctor", str(candidate))
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fallback_audit(repo_root: Path) -> dict:
    """Minimal built-in scope conformance audit when the testing skill is not co-located."""
    findings = []
    flowstate_path = repo_root / "flowstate.json"
    lanes_path = repo_root / "land-lanes.json"
    scopes = {}
    if flowstate_path.is_file():
        data = json.loads(flowstate_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("scopes"), dict):
            scopes = data["scopes"]
    lane_names = set()
    if lanes_path.is_file():
        lanes_data = json.loads(lanes_path.read_text(encoding="utf-8"))
        entries = lanes_data.get("lanes") if isinstance(lanes_data.get("lanes"), dict) else lanes_data
        if isinstance(entries, dict):
            lane_names.update(k for k, v in entries.items() if isinstance(v, dict))
    for name, cfg in scopes.items():
        if isinstance(cfg, dict) and (cfg.get("land_lane") or cfg.get("lane")):
            lane_names.add(name)
    missing = sorted(name for name in scopes if name not in lane_names)
    if missing:
        findings.append({
            "code": "MISSING_SCOPE_LAND_LANE",
            "severity": "fail",
            "source": "flowstate.json",
            "message": f"declared scope(s) missing a land lane: {', '.join(missing)}",
            "remediation": "Add per-scope entries to land-lanes.json (or scopes.<name>.land_lane in flowstate.json).",
        })
    fail_count = sum(1 for f in findings if f["severity"] == "fail")
    return {
        "repo": str(repo_root),
        "status": "fail" if fail_count else "pass",
        "findings": findings,
        "counts": {"fail": fail_count, "warn": 0, "total": len(findings)},
    }


def audit_repo_conformance(repo_root: Path) -> dict | None:
    """Return a structured conformance report when scope/lane configs exist, else None."""
    root = Path(repo_root)
    if not root.is_dir() or not has_scope_config(root):
        return None
    doctor = _load_doctor_module()
    if doctor is not None:
        return doctor.audit(root)
    return _fallback_audit(root)


def emit_registration_warnings(repo_path: str | None, stream) -> list[dict]:
    """Emit non-blocking conformance warnings on scope registration; returns findings list."""
    if not repo_path:
        return []
    try:
        report = audit_repo_conformance(Path(repo_path))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"conformance warning: unable to audit {repo_path}: {exc}", file=stream)
        return []
    if not report or not report["findings"]:
        return []
    for item in report["findings"]:
        print(
            f"conformance warning [{item['code']}] {item['source']}: {item['message']} "
            f"(fix: {item['remediation']})",
            file=stream,
        )
    return report["findings"]
