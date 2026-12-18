"""Archive personal jobs from a pre-upgrade checkout for installer cutover."""

import ast
from collections.abc import Mapping
from hashlib import sha256
import json
import ntpath
from os.path import lexists
from pathlib import Path, PureWindowsPath
import stat
from tempfile import TemporaryDirectory


LEGACY_CATALOG = "scripts/jobs.ps1"
MANIFEST = "manifest.json"
MANIFEST_VERSION = 1
_IS_WINDOWS_RESERVED = getattr(ntpath, "isreserved", None)


def legacy_scripts(source: Path) -> tuple[str, ...]:
    """Read the old checkout's script inventory without executing its Python."""
    inventory = source / "scripts/personal_jobs.py"
    if not inventory.is_file():
        return ()
    for node in ast.parse(inventory.read_bytes()).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "PERSONAL_SCRIPT_PATHS" for t in node.targets
        ):
            paths = ast.literal_eval(node.value)
            if not isinstance(paths, tuple) or not all(
                isinstance(p, str) and p.startswith("scripts/") and p.count("/") == 1
                and p.endswith(".ps1") and not _unsafe_part(p.split("/")[1]) for p in paths
            ):
                raise ValueError("invalid legacy script inventory")
            return paths
    return ()


def export_personal_jobs(
    source: Path | None, destination: Path, *, config: Mapping[str, Path] | None = None,
) -> Path | None:
    """Publish a verified bundle, or return None for a fresh install (source=None).

    Pass the pre-upgrade checkout before changing its legacy paths. Config maps
    portable relative names to explicit files (overrides, saved task XML, etc.).
    The raw catalog retains legacy arguments and the bundle keeps script-relative
    paths. An identical retry returns the existing bundle; divergent contents
    raise FileExistsError. A forced termination can leave an unpublished temporary
    sibling, which a subsequent invocation ignores. The only writes go to the
    destination and its staging directory.
    """
    if source is None:
        return None

    payload = _read_payload(source, config or {})
    manifest = {
        "version": MANIFEST_VERSION,
        "files": {name: sha256(data).hexdigest() for name, data in payload.items()},
    }
    payload[MANIFEST] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")

    if lexists(destination):
        return _existing_bundle(destination, payload)

    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=f".{destination.name}-", dir=destination.parent) as staging:
        stage = Path(staging)
        for name, data in payload.items():
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as output:
                output.write(data)
        if not _matches(stage, payload):
            raise OSError(f"personal bundle failed verification: {stage}")
        return _publish(stage, destination, payload)


def _read_payload(source: Path, config: Mapping[str, Path]) -> dict[str, bytes]:
    inputs = {name: source / name for name in (*legacy_scripts(source), LEGACY_CATALOG)}
    config_names: set[str] = set()
    for name, path in config.items():
        parts = name.split("/")
        if any(_unsafe_part(part) for part in parts):
            raise ValueError(f"unsafe config path: {name}")
        folded = name.casefold()
        if folded in config_names:
            raise ValueError(f"duplicate config path: {name}")
        config_names.add(folded)
        inputs[f"config/{name}"] = path
    return {name: path.read_bytes() for name, path in inputs.items()}


def _unsafe_part(part: str) -> bool:
    if not part or part.endswith((".", " ")):
        return True
    if any(char in '\\:<>"|?*' or ord(char) < ord(" ") for char in part):
        return True
    if _IS_WINDOWS_RESERVED is not None:
        return _IS_WINDOWS_RESERVED(part)
    return PureWindowsPath(part).is_reserved()


def _ordinary(path: Path, kind) -> bool:
    info = path.lstat()
    attributes = getattr(info, "st_file_attributes", 0)
    return kind(info.st_mode) and not attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT


def _matches(bundle: Path, payload: Mapping[str, bytes]) -> bool:
    if not _ordinary(bundle, stat.S_ISDIR):
        return False
    for name, data in payload.items():
        relative = Path(name)
        if any(not _ordinary(bundle / parent, stat.S_ISDIR) for parent in reversed(relative.parents)):
            return False
        target = bundle / relative
        if not _ordinary(target, stat.S_ISREG) or target.read_bytes() != data:
            return False
    return True


def _existing_bundle(destination: Path, payload: Mapping[str, bytes]) -> Path:
    try:
        if _matches(destination, payload):
            return destination
    except FileNotFoundError:
        pass
    raise FileExistsError(f"personal bundle differs: {destination}")


def _publish(stage: Path, destination: Path, payload: Mapping[str, bytes]) -> Path:
    if lexists(destination):
        return _existing_bundle(destination, payload)
    try:
        return stage.rename(destination)
    except OSError:
        if lexists(destination):
            return _existing_bundle(destination, payload)
        raise
