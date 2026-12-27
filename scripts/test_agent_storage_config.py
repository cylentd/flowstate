"""CLI integration with Flowstate's user config and explicit storage config files."""
import json
from pathlib import Path

import pytest

from agent_storage_fixture import NORMAL, storage  # noqa: F401


EMPTY = '{"summary":"empty","rows":[]}'
RESULT = {"outcomes": {}, "manual_review": [], "protected": []}


@pytest.mark.parametrize("config", [None, "{}", '{"agent_storage":{}}'])
def test_AC4_default_report_and_sample_work_without_scratch(storage, config):
    if config is None:
        storage.config.unlink()
    else:
        storage.config.write_text(config, encoding="utf-8")
    storage.report.write_text(EMPTY, encoding="utf-8")
    assert json.loads(storage.success("review")) == RESULT
    assert storage.success("sample", 2).split() == ["0", "1"]


def test_AC4_configured_report_works_without_scratch(storage):
    report = storage.base / "custom.json"
    report.write_text(EMPTY, encoding="utf-8")
    storage.configure(sweep_report=str(report))
    assert json.loads(storage.success("review")) == RESULT


def test_AC1_explicit_config_selects_its_own_root_and_report(storage):
    override = storage.base / "override.json"
    alternate = storage.base / "alternate"
    alternate.mkdir()
    storage.free[alternate] = NORMAL
    report = storage.base / "custom.json"
    report.write_text(EMPTY, encoding="utf-8")
    override.write_text(json.dumps(dict(scratch_root=str(alternate), sweep_report=str(report))), encoding="utf-8")
    job = Path(storage.success("--config", override, "start", "render-2"))
    assert job.is_absolute() and job.is_dir()
    assert alternate in job.resolve().parents
    assert not list(storage.root.iterdir())
    assert json.loads(storage.success("--config", override, "review")) == RESULT


@pytest.mark.parametrize("raw", [None, "{"])
def test_AC1_bad_explicit_config_never_falls_back_to_default(storage, raw):
    override = storage.base / "override.json"
    if raw is not None:
        override.write_text(raw, encoding="utf-8")
    storage.rejected("config", "--config", override, "start", "render")
    assert not list(storage.root.iterdir())


def test_AC1_explicit_report_only_does_not_inherit_default_scratch(storage):
    override = storage.base / "override.json"
    storage.report.write_text(EMPTY, encoding="utf-8")
    override.write_text(json.dumps({"sweep_report": str(storage.report)}), encoding="utf-8")
    before = storage.snapshot()
    storage.rejected("config|scratch", "--config", override, "start", "render")
    assert storage.snapshot() == before


@pytest.mark.parametrize("nested", [False, True])
def test_AC1_top_level_scratch_in_default_config_is_unrelated(storage, nested):
    data = {"scratch_root": str(storage.root)}
    if nested:
        data["agent_storage"] = {}
    storage.config.write_text(json.dumps(data), encoding="utf-8")
    before = storage.snapshot()
    storage.rejected("config|scratch", "start", "render")
    assert storage.snapshot() == before


@pytest.mark.parametrize("raw", ["{", '{"agent_storage":[]}', '{"agent_storage":{"scratch_root":"scratch"}}'])
def test_AC1_rejects_malformed_or_relative_default_storage_config(storage, raw):
    storage.config.write_text(raw, encoding="utf-8")
    before = storage.snapshot()
    storage.rejected("config|scratch|absolute", "start", "render")
    assert storage.snapshot() == before
