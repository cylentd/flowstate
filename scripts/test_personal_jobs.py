"""Exercise the installer handoff with a disposable legacy checkout and home."""

from hashlib import sha256
import json
from pathlib import Path

import pytest

from personal_jobs import export_personal_jobs, legacy_scripts


SCRIPT_BYTES = b"\xef\xbb\xbfparam($Kind)\r\nWrite-Output $Kind\r\n"
CATALOG_BYTES = (
    'Name = "sample-morning"; Arguments = "-Kind morning"\r\n'
    'Name = "sample-report"; Arguments = "-Kind waiver"\r\n'
    'Name = "worker-app-flake"; Arguments = "`"C:\\Game Data\\flake_run.py`""\r\n'
).encode("utf-16")


@pytest.fixture
def legacy(tmp_path):
    checkout = tmp_path / "pré-upgrade checkout"
    scripts = checkout / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "personal_jobs.py").write_text('PERSONAL_SCRIPT_PATHS = ("scripts/sample.ps1",)')
    (scripts / "sample.ps1").write_bytes(SCRIPT_BYTES)
    (scripts / "jobs.ps1").write_bytes(CATALOG_BYTES)
    (scripts / "full-regression.ps1").write_bytes(b"shared job")
    return checkout


def test_exports_legacy_scripts_and_raw_arguments(legacy, tmp_path):
    bundle = tmp_path / "home" / "personal-jobs"

    assert export_personal_jobs(legacy, bundle) == bundle
    assert (bundle / "scripts/sample.ps1").read_bytes() == SCRIPT_BYTES
    assert (bundle / "scripts/jobs.ps1").read_bytes() == CATALOG_BYTES
    assert (legacy / "scripts/sample.ps1").read_bytes() == SCRIPT_BYTES
    assert not (bundle / "scripts/full-regression.ps1").exists()


def test_preserves_explicit_config_and_saved_task_xml(legacy, tmp_path):
    override, task = tmp_path / "override.json", tmp_path / "task.xml"
    override.write_bytes(b'{ "operator-edit": true }\r\n')
    task.write_bytes('<Arguments>-Label "Two Words"</Arguments>'.encode("utf-16"))
    bundle = tmp_path / "home" / "personal-jobs"

    export_personal_jobs(legacy, bundle, config={"overrides/jobs.json": override, "tasks/digest.xml": task})

    assert (bundle / "config/overrides/jobs.json").read_bytes() == override.read_bytes()
    assert (bundle / "config/tasks/digest.xml").read_bytes() == task.read_bytes()
    manifest = json.loads((bundle / "manifest.json").read_bytes())
    assert manifest["files"]["config/tasks/digest.xml"] == sha256(task.read_bytes()).hexdigest()


def test_fresh_install_creates_no_personal_bundle(tmp_path):
    bundle = tmp_path / "fresh home" / "personal-jobs"

    assert export_personal_jobs(None, bundle) is None
    assert not bundle.parent.exists()


@pytest.mark.parametrize("path", ["../escape.ps1", "scripts/../escape.ps1", "scripts/a:b.ps1"])
def test_legacy_inventory_rejects_unsafe_scripts(legacy, path):
    (legacy / "scripts/personal_jobs.py").write_text(f"PERSONAL_SCRIPT_PATHS = ({path!r},)")
    with pytest.raises(ValueError, match="invalid legacy script inventory"):
        legacy_scripts(legacy)


def test_interrupted_publish_discards_staging_and_can_retry(legacy, tmp_path, monkeypatch):
    bundle = tmp_path / "personal-jobs"
    with monkeypatch.context() as interrupted:
        def cancel(_stage, _destination):
            raise KeyboardInterrupt("interrupted before publish")

        interrupted.setattr(Path, "rename", cancel)
        with pytest.raises(KeyboardInterrupt, match="interrupted before publish"):
            export_personal_jobs(legacy, bundle)

    assert set(tmp_path.iterdir()) == {legacy}
    assert export_personal_jobs(legacy, bundle) == bundle


def test_repeating_same_export_keeps_snapshot(legacy, tmp_path):
    bundle = tmp_path / "personal-jobs"
    export_personal_jobs(legacy, bundle)

    assert export_personal_jobs(legacy, bundle) == bundle


def test_conflicting_export_preserves_local_edits(legacy, tmp_path):
    bundle = tmp_path / "personal-jobs"
    export_personal_jobs(legacy, bundle)
    target = bundle / "scripts/sample.ps1"
    target.write_bytes(b"personal edit")

    with pytest.raises(FileExistsError, match="personal bundle differs"):
        export_personal_jobs(legacy, bundle)

    assert target.read_bytes() == b"personal edit"


def test_missing_legacy_file_leaves_no_published_bundle(legacy, tmp_path):
    bundle = tmp_path / "personal-jobs"
    (legacy / "scripts/sample.ps1").unlink()

    with pytest.raises(FileNotFoundError, match="sample.ps1"):
        export_personal_jobs(legacy, bundle)

    assert set(tmp_path.iterdir()) == {legacy}


@pytest.mark.parametrize("name", ["../escape", "..\\escape", "C:escape", "tasks/NUL.xml"])
def test_unsafe_config_path_is_refused(legacy, tmp_path, name):
    bundle = tmp_path / "personal-jobs"

    with pytest.raises(ValueError, match="unsafe config path"):
        export_personal_jobs(legacy, bundle, config={name: legacy / "scripts/jobs.ps1"})

    assert set(tmp_path.iterdir()) == {legacy}


def test_existing_empty_directory_is_preserved(legacy, tmp_path):
    bundle = tmp_path / "personal-jobs"
    bundle.mkdir()

    with pytest.raises(FileExistsError, match="personal bundle differs"):
        export_personal_jobs(legacy, bundle)

    assert bundle.is_dir()
    assert list(bundle.iterdir()) == []


def test_retry_ignores_unpublished_staging_from_an_abrupt_exit(legacy, tmp_path):
    bundle = tmp_path / "personal-jobs"
    abandoned = tmp_path / ".personal-jobs-interrupted"
    abandoned.mkdir()
    partial = abandoned / "manifest.json"
    partial.write_bytes(b"partial")

    assert export_personal_jobs(legacy, bundle) == bundle
    assert (bundle / "scripts/jobs.ps1").read_bytes() == CATALOG_BYTES
    assert partial.read_bytes() == b"partial"
