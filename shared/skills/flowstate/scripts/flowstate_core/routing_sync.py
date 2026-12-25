"""Compare a worker host's routing setting with the primary machine's, and copy it (#2139, #2126).

The setting is `worker_routing_mode` in ~/.flowstate/config.json and the local ~/.flowstate/routing.json.
`routing-export` prints both on the primary; the host reads that file, so no transport is built in.
"""
import json
import os
import shutil
from datetime import datetime, timedelta, timezone
from itertools import count
from pathlib import Path
from tempfile import NamedTemporaryFile

from .conductor_registry import Fail
from .store import read_user_config
from .worker_routing import KEY, MODES, NORMAL, active_mode, set_mode

VERSION = 1
FILE = "routing_json"  # the local routing.json as text, or null when the machine uses the shared one
MADE = "exported"
# An export is a snapshot of a setting the Owner can change; an hour covers moving the file to a host (#2139 review).
MAX_AGE = timedelta(hours=1)
PREVIOUS = ".previous."  # numbered, so a later copy keeps the earlier files


def local_file():
    return Path.home() / ".flowstate" / "routing.json"


def read_file():
    path = local_file()
    try:  # lexists, as routing_path does: a link to a missing file is an override that cannot be read.
        return path.read_text(encoding="utf-8") if os.path.lexists(path) else None
    except (OSError, ValueError) as err:
        raise Fail(f"cannot read {path}: {err}", 2) from err


def parsed(text):
    """The routing object, so formatting is not a difference. Text that is not JSON compares as itself."""
    try:
        return None if text is None else json.loads(text)
    except ValueError:
        return text


def same(here, source):
    """Compared as JSON text: `true` never matches `1`, and key order counts because dispatch takes the first
    matching plan. A file holding `null` is still a file, so it never matches having none."""
    return (here is None) == (source is None) and json.dumps(parsed(here)) == json.dumps(parsed(source))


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
    check_age(path, data.get(MADE))
    return mode, text


def check_age(path, made):
    try:
        fresh = datetime.now(timezone.utc) - datetime.fromisoformat(made) <= MAX_AGE
    except (TypeError, ValueError):  # no time, not a time, or a time without a zone
        fresh = False
    if not fresh:
        raise Fail(f"{path} is more than {MAX_AGE} old or does not say when it was made; "
                   "run routing-export on the primary again", 2)


def differences(mode, text):
    here = read_user_config(Path.home()).get(KEY, NORMAL)  # Unchecked: a copy repairs a bad value.
    lines = [] if here == mode else [f"{KEY} differs: here {here}, source {mode}"]
    if not same(read_file(), text):
        have, want = ("shared default" if value is None else "a local file" for value in (read_file(), text))
        lines.append(f"routing.json differs: here {have}, source {want}")
    return lines


def backup_path(path):
    names = (path.with_name(f"{path.name}{PREVIOUS}{number}") for number in count(1))
    return next(name for name in names if not name.exists())


def write_file(text):
    """Replace the local routing.json, keeping each replaced one beside it."""
    path = local_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if text is None:
            os.replace(path, backup_path(path))
            return
        if path.exists():
            shutil.copyfile(path, backup_path(path))
        with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False, mode="w", encoding="utf-8",
                                newline="") as stream:
            stream.write(text)
        os.replace(stream.name, path)
    except OSError as err:
        raise Fail(f"cannot write {path}: {err}", 1) from err


def apply(mode, text):
    """Change the file and the mode together: one without the other can leave the host unable to dispatch."""
    before = read_file()
    changed = not same(before, text)
    if changed:
        write_file(text)
    try:
        set_mode(mode)
    except Fail:
        if changed:
            write_file(before)
        raise


def cmd_export(_):
    mode, text = active_mode(), read_file()
    if text is not None and not isinstance(parsed(text), dict):
        raise Fail(f"{local_file()} is not a JSON object; fix it before copying it", 2)
    made = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(json.dumps({"version": VERSION, MADE: made, KEY: mode, FILE: text}))


def cmd_diff(args):
    lines = differences(*read_export(args.export))
    print("\n".join(lines or ["routing setting matches"]))
    return 1 if lines else 0


def cmd_copy(args):
    mode, text = read_export(args.export)  # The primary's file as it is; its own dispatch judges the policy.
    lines = differences(mode, text)
    apply(mode, text)
    print("\n".join(["copied", *lines] if lines else ["routing setting already matched"]))


def register(sub):
    export = sub.add_parser("routing-export", help="print this machine's routing setting, on the primary")
    export.set_defaults(func=cmd_export)
    for name, func, text in (("routing-diff", cmd_diff, "exit 1 when this machine differs from an export"),
                             ("routing-copy", cmd_copy, "make this machine match an export from the primary")):
        parser = sub.add_parser(name, help=text)
        parser.add_argument("export", help="file holding the primary's routing-export output")
        parser.set_defaults(func=func)
