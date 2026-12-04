"""Shape check for the install manifest: what `setup install` wrote and `uninstall` may undo.

File names are joined to --out and deleted at uninstall, so a name must be a plain file name.
The manifest holds no timestamp and no absolute path: repeat installs stay byte-identical.
"""
import json
import re
from dataclasses import dataclass

from contracts.config import read_utf8

SCHEMA_VERSION = 1
KEYS = ("schemaVersion", "frameworkVersion", "source", "createdDir", "files")
FILE_KEYS = ("name", "sha256", "previousSha256", "backupSha256")
PLAIN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
SHA256 = re.compile(r"[0-9a-f]{64}")
JSON_INDENT = 2


class ManifestError(ValueError):
    """The manifest is unreadable or does not match the contract."""


@dataclass(frozen=True)
class Entry:
    name: str
    sha256: str
    previous_sha256: str | None
    backup_sha256: str | None


@dataclass(frozen=True)
class Manifest:
    framework_version: str
    source: str
    created_dir: bool
    files: tuple


def _check_keys(data, keys, where):
    unknown = sorted(set(data) - set(keys))
    if unknown:
        raise ManifestError(f"{where}unknown key(s): {', '.join(unknown)}")
    missing = [k for k in keys if k not in data]
    if missing:
        raise ManifestError(f"{where}missing key(s): {', '.join(missing)}")


def _check_hash(value, key, where, optional=False):
    if optional and value is None:
        return
    if not isinstance(value, str) or not SHA256.fullmatch(value):
        raise ManifestError(f"{where}{key} is not a SHA-256")


def _parse_entry(item, index):
    where = f"files[{index}]: "
    if not isinstance(item, dict):
        raise ManifestError(f"files[{index}] must be an object")
    _check_keys(item, FILE_KEYS, where)
    name = item["name"]
    if not isinstance(name, str) or not PLAIN_NAME.fullmatch(name):
        raise ManifestError(f"{where}{name!r} is not a plain file name")
    _check_hash(item["sha256"], "sha256", where)
    _check_hash(item["previousSha256"], "previousSha256", where, optional=True)
    _check_hash(item["backupSha256"], "backupSha256", where, optional=True)
    return Entry(name, item["sha256"], item["previousSha256"], item["backupSha256"])


def _parse_files(files):
    if not isinstance(files, list):
        raise ManifestError("files must be a list")
    entries = tuple(_parse_entry(item, i) for i, item in enumerate(files))
    names = [e.name for e in entries]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise ManifestError(f"duplicate file(s): {', '.join(dupes)}")
    return entries


def parse_manifest(data):
    if not isinstance(data, dict):
        raise ManifestError("must be a JSON object")
    _check_keys(data, KEYS, "")
    version = data["schemaVersion"]
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ManifestError(f"schemaVersion must be {SCHEMA_VERSION}, got {version!r}")
    for key in ("frameworkVersion", "source"):
        if not isinstance(data[key], str):
            raise ManifestError(f"{key} must be a string")
    if not isinstance(data["createdDir"], bool):
        raise ManifestError("createdDir must be true or false")
    return Manifest(data["frameworkVersion"], data["source"], data["createdDir"],
                    _parse_files(data["files"]))


def load_manifest(path):
    try:
        return parse_manifest(json.loads(read_utf8(path)))
    except json.JSONDecodeError as exc:
        raise ManifestError(f"{path}: not valid JSON ({exc.msg})") from exc
    except ManifestError as exc:
        raise ManifestError(f"{path}: {exc}") from exc


def dumps(manifest):
    data = {
        "schemaVersion": SCHEMA_VERSION,
        "frameworkVersion": manifest.framework_version,
        "source": manifest.source,
        "createdDir": manifest.created_dir,
        "files": [{"name": e.name, "sha256": e.sha256, "previousSha256": e.previous_sha256,
                   "backupSha256": e.backup_sha256} for e in manifest.files],
    }
    return json.dumps(data, indent=JSON_INDENT, sort_keys=True) + "\n"
