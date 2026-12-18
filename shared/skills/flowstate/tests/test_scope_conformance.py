"""Tests for Flowstate preflight and scope-registration test-strategy conformance hooks."""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import pytest

import preflight  # noqa: E402
from flowstate_core import scope_conformance  # noqa: E402


def _write_json(root: Path, rel: str, data: dict) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


CONFORMANT_TESTING = {
    "lanes": {
        "cheap": {"argv": ["python", "scripts/select_tests.py", "--stack", "python", "--junit", "{junit}"]},
        "full": {"argv": ["python", "-m", "pytest", "--junitxml={junit}"]},
    },
    "strategy": {
        "selection": {"mode": "active", "discovery": "static", "fallback_warning": True},
        "checks": {"execution": "parallel", "read_only": ["lint", "shape"]},
        "worktree_deps": {"enabled": True, "lockfiles": ["pyproject.toml"], "paths": [".venv"]},
        "ui_evidence": {"scoped_exemptions": True},
    },
}
CONFORMANT_LANES = {
    "lanes": {"api": {"cheap": ["pytest", "api"], "full": ["pytest"], "checks": ["lint", "shape"], "parallel": True}},
}


@pytest.fixture()
def conformant_repo(tmp_path: Path) -> Path:
    _write_json(tmp_path, ".testing.json", CONFORMANT_TESTING)
    _write_json(tmp_path, "flowstate.json", {"scopes": {"api": {"paths": ["api/**"]}}})
    _write_json(tmp_path, "land-lanes.json", CONFORMANT_LANES)
    return tmp_path


def test_preflight_passes_when_no_scope_config_present(tmp_path: Path):
    res = preflight.check_test_strategy_conformance(tmp_path)
    assert res.status == preflight.PASS
    assert "no scope/lane config" in res.detail


def test_preflight_fails_when_flowstate_scope_lacks_land_lane(tmp_path: Path):
    _write_json(tmp_path, "flowstate.json", {"scopes": {"api": {"paths": ["api/**"]}}})
    res = preflight.check_test_strategy_conformance(tmp_path)
    assert res.status == preflight.FAIL
    assert "MISSING_SCOPE_LAND_LANE" in res.detail


def test_preflight_passes_on_conformant_scoped_repo(conformant_repo: Path):
    res = preflight.check_test_strategy_conformance(conformant_repo)
    assert res.status == preflight.PASS
    assert "conformance clean" in res.detail


def test_registration_emits_conformance_warning_for_nonconformant_scope(tmp_path: Path):
    _write_json(tmp_path, "flowstate.json", {"scopes": {"web": {"paths": ["web/**"]}}})
    buf = io.StringIO()
    findings = scope_conformance.emit_registration_warnings(str(tmp_path), buf)
    assert any(f["code"] == "MISSING_SCOPE_LAND_LANE" for f in findings)
    assert "MISSING_SCOPE_LAND_LANE" in buf.getvalue()


def test_registration_stays_silent_when_repo_has_no_scope_config(tmp_path: Path):
    buf = io.StringIO()
    findings = scope_conformance.emit_registration_warnings(str(tmp_path), buf)
    assert findings == []
    assert buf.getvalue() == ""
