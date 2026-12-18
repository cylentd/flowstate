"""Tests for doctor.py: fast test-strategy audit and land_gate conformance check."""
import json
import subprocess

import pytest

import doctor
import land_gate as gate


def _write_json(root, rel, data):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _clean_testing_config():
    return {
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


def _init_git_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    (repo / ".git" / "nohooks").mkdir()
    for cfg_args in (("user.email", "t@example.com"), ("user.name", "t"),
                     ("commit.gpgsign", "false"), ("core.hooksPath", ".git/nohooks")):
        subprocess.run(["git", "-C", str(repo), "config", *cfg_args], check=True)
    _write_json(repo, ".testing.json", _clean_testing_config())
    _commit_all(repo, "base")
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "-b", "feature"], check=True)
    return repo


def _commit_all(repo, message):
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", message], check=True)


def test_doctor_flags_cheap_equals_full_in_testing_and_testsched(tmp_path):
    cfg = _clean_testing_config()
    cfg["lanes"]["cheap"]["argv"] = list(cfg["lanes"]["full"]["argv"])
    _write_json(tmp_path, ".testing.json", cfg)
    _write_json(tmp_path, ".testsched.json", {"test": ["pytest"], "test_full": ["pytest"]})
    codes = [(f["code"], f["source"]) for f in doctor.audit(tmp_path)["findings"]]
    assert ("CHEAP_EQUALS_FULL", ".testing.json") in codes
    assert ("CHEAP_EQUALS_FULL", ".testsched.json") in codes


def test_doctor_flags_shadow_only_selector(tmp_path):
    cfg = _clean_testing_config()
    cfg["strategy"]["selection"]["mode"] = "shadow"
    _write_json(tmp_path, ".testing.json", cfg)
    _write_json(tmp_path, "land-lanes.json", {"lanes": {"web": {"cheap": ["pytest", "--shadow"]}}})
    codes = [(f["code"], f["source"]) for f in doctor.audit(tmp_path)["findings"]]
    assert ("SHADOW_ONLY_SELECTOR", ".testing.json") in codes
    assert ("SHADOW_ONLY_SELECTOR", "land-lanes.json") in codes


def test_doctor_flags_missing_scope_land_lane_and_unscoped_ui_evidence(tmp_path):
    cfg = _clean_testing_config()
    del cfg["strategy"]["ui_evidence"]
    cfg["evidence"] = {"paths": ["src/ui/**"]}
    _write_json(tmp_path, ".testing.json", cfg)
    _write_json(tmp_path, "flowstate.json", {"scopes": {"api": {"paths": ["api/**"]}, "ui": {"paths": ["src/ui/**"]}}})
    codes = {f["code"] for f in doctor.audit(tmp_path)["findings"]}
    assert "MISSING_SCOPE_LAND_LANE" in codes
    assert "MISSING_SCOPED_UI_EVIDENCE" in codes


def test_doctor_passes_when_scopes_have_lanes_and_scoped_ui_evidence(tmp_path):
    cfg = _clean_testing_config()
    cfg["evidence"] = {"paths": ["src/ui/**"]}
    _write_json(tmp_path, ".testing.json", cfg)
    _write_json(tmp_path, "flowstate.json", {"scopes": {"api": {"paths": ["api/**"]}}})
    _write_json(tmp_path, "land-lanes.json", {
        "lanes": {"api": {"cheap": ["pytest", "api"], "full": ["pytest"], "checks": ["lint", "shape"], "parallel": True}},
    })
    report = doctor.audit(tmp_path)
    assert report["status"] == "pass"
    assert report["findings"] == []


def test_doctor_flags_hand_listed_impact_map_and_mutate_tests_for(tmp_path):
    cfg = _clean_testing_config()
    cfg["strategy"]["selection"]["discovery"] = "manual"
    cfg["mutate"] = {"tests_for": {"src/*.py": ["tests/test_src.py"]}}
    _write_json(tmp_path, ".testing.json", cfg)
    _write_json(tmp_path, "scripts/impact.json", {"src/a.py": ["tests/test_a.py"]})
    sources = [f["source"] for f in doctor.audit(tmp_path)["findings"] if f["code"] == "HAND_LISTED_IMPACT_MAP"]
    assert ".testing.json" in sources
    assert "scripts/impact.json" in sources


def test_doctor_flags_serial_read_only_checks(tmp_path):
    cfg = _clean_testing_config()
    cfg["strategy"]["checks"]["execution"] = "serial"
    _write_json(tmp_path, ".testing.json", cfg)
    _write_json(tmp_path, "land-lanes.json", {"lanes": {"core": {"checks": ["lint", "shape"]}}})
    codes = [(f["code"], f["source"]) for f in doctor.audit(tmp_path)["findings"]]
    assert ("SERIAL_READ_ONLY_CHECKS", ".testing.json") in codes
    assert ("SERIAL_READ_ONLY_CHECKS", "land-lanes.json") in codes


def test_doctor_flags_missing_worktree_dep_reuse_and_fallback_warning(tmp_path):
    _write_json(tmp_path, ".testing.json", {"lanes": {"cheap": {"argv": ["pytest", "a"]}, "full": {"argv": ["pytest"]}}})
    (tmp_path / "package-lock.json").write_text("{}", encoding="utf-8")
    codes = {f["code"] for f in doctor.audit(tmp_path)["findings"]}
    assert "MISSING_WORKTREE_DEP_REUSE" in codes
    assert "MISSING_FALLBACK_WARNING" in codes


def test_doctor_cli_json_and_human_report_include_remediations(tmp_path, capsys):
    _write_json(tmp_path, ".testing.json", {"lanes": {"cheap": {"argv": ["pytest"]}, "full": {"argv": ["pytest"]}}})
    rc_json = doctor.main(["--repo", str(tmp_path), "--json"])
    payload = json.loads(capsys.readouterr().out)
    rc_text = doctor.main(["--repo", str(tmp_path)])
    text = capsys.readouterr().out
    assert rc_json == doctor.EXIT_FAIL and rc_text == doctor.EXIT_FAIL
    assert payload["findings"][0]["remediation"]
    assert "fix:" in text and "CHEAP_EQUALS_FULL" in text


def test_land_gate_conformance_skips_when_scope_files_unchanged(tmp_path):
    repo = _init_git_repo(tmp_path)
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    _commit_all(repo, "touch app")
    code, lines = doctor.gate_check(str(repo), "main", {})
    assert code == 0
    assert "no flowstate.json or land-lanes.json changes" in lines[0]


def test_land_gate_conformance_fails_when_flowstate_json_lacks_scope_lane(tmp_path):
    repo = _init_git_repo(tmp_path)
    _write_json(repo, "flowstate.json", {"scopes": {"billing": {"paths": ["billing/**"]}}})
    _commit_all(repo, "add billing scope")
    code, lines = doctor.gate_check(str(repo), "main", {})
    assert code == 1
    assert any("MISSING_SCOPE_LAND_LANE" in line for line in lines)


def test_land_gate_conformance_honors_exemption_trailer(tmp_path):
    repo = _init_git_repo(tmp_path)
    _write_json(repo, "flowstate.json", {"scopes": {"billing": {"paths": ["billing/**"]}}})
    _commit_all(repo, "add billing scope\n\nConformance-Exempt: lane lands in follow-up")
    code, lines = doctor.gate_check(str(repo), "main", {})
    assert code == 0
    assert "Conformance-Exempt: lane lands in follow-up" in lines[0]


def test_land_gate_registers_conformance_check():
    assert ("conformance", "doctor", "gate_check", False) in gate.CHECKS
