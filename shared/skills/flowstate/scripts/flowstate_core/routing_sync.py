"""Compare a worker host's routing setting with the primary machine's, and copy it (#2139, #2126).

The setting is `worker_routing_mode` in ~/.flowstate/config.json and the local ~/.flowstate/routing.json.
`routing-export` prints both on the primary; the host reads that file, so no transport is built in.
"""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .conductor_registry import Fail
from .store import read_user_config
from .worker_routing import KEY, MODES, NORMAL, active_mode, set_mode

VERSION = 1
FILE = "routing_json"  # the local routing.json as text, or null when the machine uses the shared one
PREVIOUS = ".previous"


def local_file():
    return Path.home() / ".flowstate" / "routing.json"


def read_file():
    path = local_file()
    try:
        return path.read_text(encoding="utf-8") if path.exists() else None
    except (OSError, ValueError) as err:
        raise Fail(f"cannot read {path}: {err}", 2) from err


def parsed(text):
    """The routing object, so formatting is not a difference. Text that is not JSON compares as itself."""
    try:
        return None if text is None else json.loads(text)
    except ValueError:
        return text


def read_export(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        mode, text = data[KEY], data[FILE]
        good = data["version"] == VERSION and mode in MODES and (
            text is None or isinstance(json.loads(text), dict))
    except (OSError, ValueError, KeyError, TypeError) as err:
        raise Fail(f"{path} is not a routing export: {err!r}", 2) from err
    if not good:
        raise Fail(f"{path} is not a routing export this version reads", 2)
    return mode, text


def differences(mode, text):
    here = read_user_config(Path.home()).get(KEY, NORMAL)  # Unchecked: a copy repairs a bad value.
    lines = [] if here == mode else [f"{KEY} differs: here {here}, source {mode}"]
    if parsed(read_file()) != parsed(text):
        have, want = ("shared default" if value is None else "a local file" for value in (read_file(), text))
        lines.append(f"routing.json differs: here {have}, source {want}")
    return lines


def write_file(text):
    """Replace the local routing.json, keeping the old one beside it."""
    path, old = local_file(), read_file()
    previous = path.with_name(path.name + PREVIOUS)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if text is None:
            os.replace(path, previous)
            return
        if old is not None:
            previous.write_text(old, encoding="utf-8")
        with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False, mode="w", encoding="utf-8",
                                newline="") as stream:
            stream.write(text)
        os.replace(stream.name, path)
    except OSError as err:
        raise Fail(f"cannot write {path}: {err}", 1) from err


def cmd_export(_):
    mode, text = active_mode(), read_file()
    if text is not None and not isinstance(parsed(text), dict):
        raise Fail(f"{local_file()} is not a JSON object; fix it before copying it", 2)
    print(json.dumps({"version": VERSION, KEY: mode, FILE: text}))


def cmd_diff(args):
    lines = differences(*read_export(args.export))
    print("\n".join(lines or ["routing setting matches"]))
    return 1 if lines else 0


def cmd_copy(args):
    mode, text = read_export(args.export)
    lines = differences(mode, text)
    if parsed(read_file()) != parsed(text):
        write_file(text)
    set_mode(mode)
    print("\n".join(["copied", *lines] if lines else ["routing setting already matched"]))


def register(sub):
    export = sub.add_parser("routing-export", help="print this machine's routing setting, on the primary")
    export.set_defaults(func=cmd_export)
    for name, func, text in (("routing-diff", cmd_diff, "exit 1 when this machine differs from an export"),
                             ("routing-copy", cmd_copy, "make this machine match an export from the primary")):
        parser = sub.add_parser(name, help=text)
        parser.add_argument("export", help="file holding the primary's routing-export output")
        parser.set_defaults(func=func)
