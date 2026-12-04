"""Shape check for the versioned JSON config, where external data enters."""
import json
import re
from dataclasses import dataclass

SCHEMA_VERSION = 1
TARGET_AGENTS_MD = "agents-md"
TARGET_CLAUDE_CODE = "claude-code"
SUPPORTED_TARGETS = (TARGET_AGENTS_MD, TARGET_CLAUDE_CODE)
REQUIRED_KEYS = ("schemaVersion", "targets", "baseline")
PIN_KEY = "frameworkVersion"
VERSION_PIN = re.compile(r"\d+\.\d+\.\d+")


class ConfigError(ValueError):
    """The config is unreadable or does not match the contract."""


@dataclass(frozen=True)
class Config:
    schema_version: int
    targets: tuple
    baseline: tuple
    framework_version: str | None = None


def _fail(src, message):
    raise ConfigError(f"{src}: {message}")


def _check_keys(data, src):
    unknown = sorted(set(data) - set(REQUIRED_KEYS) - {PIN_KEY})
    if unknown:
        _fail(src, f"unknown key(s): {', '.join(unknown)}")
    missing = [k for k in REQUIRED_KEYS if k not in data]
    if missing:
        _fail(src, f"missing key(s): {', '.join(missing)}")


def _check_pin(pin, src):
    if not isinstance(pin, str) or not VERSION_PIN.fullmatch(pin):
        _fail(src, f"{PIN_KEY} must look like 1.2.3, got {pin!r}")


def _check_targets(targets, src):
    if not isinstance(targets, list):
        _fail(src, "targets must be a list")
    if not targets:
        _fail(src, "targets must not be empty")
    for i, item in enumerate(targets):
        if not isinstance(item, str):
            _fail(src, f"targets[{i}] must be a string, got {type(item).__name__}")
        if item not in SUPPORTED_TARGETS:
            _fail(src, f"unknown target {item!r}; supported: {', '.join(SUPPORTED_TARGETS)}")
    dupes = sorted({x for x in targets if targets.count(x) > 1})
    if dupes:
        _fail(src, f"duplicate target(s): {', '.join(dupes)}")
    if TARGET_CLAUDE_CODE in targets and TARGET_AGENTS_MD not in targets:
        _fail(src, f"target {TARGET_CLAUDE_CODE!r} needs {TARGET_AGENTS_MD!r}: "
                   f"CLAUDE.md only imports AGENTS.md")


def _check_baseline(ids, src):
    if not isinstance(ids, list):
        _fail(src, "baseline must be a list of section ids")
    if not ids:
        _fail(src, "baseline must not be empty")
    for i, item in enumerate(ids):
        if not isinstance(item, str):
            _fail(src, f"baseline[{i}] must be a string, got {type(item).__name__}")
    dupes = sorted({x for x in ids if ids.count(x) > 1})
    if dupes:
        _fail(src, f"duplicate section id(s): {', '.join(dupes)}")


def parse_config(data, src="config"):
    if not isinstance(data, dict):
        _fail(src, "must be a JSON object")
    _check_keys(data, src)
    version = data["schemaVersion"]
    if type(version) is not int or version != SCHEMA_VERSION:
        _fail(src, f"schemaVersion must be {SCHEMA_VERSION}, got {version!r}")
    _check_targets(data["targets"], src)
    _check_baseline(data["baseline"], src)
    if PIN_KEY in data:
        _check_pin(data[PIN_KEY], src)
    return Config(version, tuple(data["targets"]), tuple(data["baseline"]), data.get(PIN_KEY))


def _no_duplicate_keys(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ConfigError(f"duplicate key {key!r}")
        seen[key] = value
    return seen


def read_utf8(path):
    """Read a text file as UTF-8, dropping one leading BOM (PowerShell 5.1 writes one).

    Unreadable or non-UTF-8 content is a ConfigError."""
    try:
        return path.read_bytes().decode("utf-8-sig")
    except OSError as exc:
        raise ConfigError(f"{path}: cannot read ({exc.strerror})") from exc
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{path}: not valid UTF-8 (re-save it as UTF-8; "
                          f"PowerShell 5.1 redirects write UTF-16)") from exc


def load_config(path):
    text = read_utf8(path)
    try:
        data = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except ConfigError as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    except RecursionError as exc:
        raise ConfigError(f"{path}: JSON is nested too deeply") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path}: not valid JSON ({exc.msg})") from exc
    return parse_config(data, src=str(path))
