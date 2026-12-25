"""Render portable Claude settings and preserve user changes on reinstall."""

import json
import os
import re
import shlex

from install_python import stable_python
from install_transaction import json_bytes, read_file

SETTINGS = "claude/settings.json"
STATUSLINE = "claude/statusline.py"
CLAUDE_TOKEN = "@CLAUDE_HOME@"
PYTHON_TOKEN = "@PYTHON@"
LEGACY_HOME = re.compile(r"C:[/\\]Users[/\\][^/\\]+[/\\]\.claude", re.IGNORECASE)
PROGRAM = re.compile(r'^python "(?P<path>[^"]+)"$')
BASELINE = "claude-settings-baseline.json"
ABSENT = object()


def portable_settings(settings):
    """Read legacy commands as well as the current template."""
    for hook in command_entries(settings):
        command = hook.get("command", "")
        match = PROGRAM.fullmatch(command)
        if match and LEGACY_HOME.match(match["path"]):
            path = LEGACY_HOME.sub(CLAUDE_TOKEN, match["path"]).replace("\\", "/")
            hook["command"] = f"{PYTHON_TOKEN} {path}"
    return settings


def command_entries(settings):
    for groups in settings.get("hooks", {}).values():
        for group in groups:
            yield from group["hooks"]
    if "statusLine" in settings:
        yield settings["statusLine"]


def shell_quote(value):
    if os.name == "nt":
        return '"' + value.replace('"', '\\"') + '"'
    return shlex.quote(value)


def command_map(template, claude):
    commands = (hook["command"] for hook in command_entries(template))
    python = shell_quote(stable_python().as_posix())
    return {
        command: f"{python} "
        f"{shell_quote((claude / command.removeprefix(f'{PYTHON_TOKEN} {CLAUDE_TOKEN}/')).as_posix())}"
        for command in commands if command.startswith(f"{PYTHON_TOKEN} {CLAUDE_TOKEN}/")
    }


def translate_commands(data, commands):
    for hook in command_entries(data):
        command = hook.get("command")
        if command in commands:
            hook["command"] = commands[command]
    return data


def load_object(data):
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("expected a settings object")
    return value


def merge_defaults(local, old, wanted):
    """Apply template changes while retaining divergent user values."""
    if local is ABSENT or local == old:
        return wanted
    if isinstance(local, dict) and isinstance(wanted, dict):
        old = old if isinstance(old, dict) else {}
        result = local.copy()
        for key in dict.fromkeys((*old, *wanted)):
            value = merge_defaults(local.get(key, ABSENT), old.get(key, ABSENT), wanted.get(key, ABSENT))
            if value is ABSENT:
                result.pop(key, None)
            else:
                result[key] = value
        return result
    if isinstance(local, list) and isinstance(wanted, list):
        old = old if isinstance(old, list) else []
        return [entry for entry in local if entry not in old or entry in wanted] + [
            entry for entry in wanted if entry not in local
        ]
    return local


def sync_settings(plan, source, home):
    claude = home / ".claude"
    path, baseline = claude / "settings.json", home / ".flowstate" / BASELINE
    template = portable_settings(load_object((source / SETTINGS).read_bytes()))
    commands = command_map(template, claude)
    wanted = translate_commands(template, commands)
    current, previous = read_file(path), read_file(baseline)
    if current is not None:
        local = translate_commands(portable_settings(load_object(current)), commands)
        wanted_local = merge_defaults(local, load_object(previous) if previous else {}, wanted)
    else:
        wanted_local = wanted
    plan.file("settings", path, current if current is not None and load_object(current) == wanted_local
              else json_bytes(wanted_local))
    plan.file("settings-base", baseline, json_bytes(wanted))
    status = claude / "statusline.py"
    # The statusline remains a snapshot. A local edit can be captured explicitly.
    saved = read_file(status)
    template_status = (source / STATUSLINE).read_bytes()
    if saved is not None and saved != template_status:
        print(f"LOCAL snapshot {status} (use --capture to save it to the checkout)")
    plan.file("snapshot", status, saved if saved is not None else template_status)


def capture(plan, source, home):
    template = portable_settings(load_object((source / SETTINGS).read_bytes()))
    claude = home / ".claude"
    mapping = {rendered: token for token, rendered in command_map(template, claude).items()}
    # An interpreter change since installation must not capture the previous absolute path.
    baseline = read_file(home / ".flowstate" / BASELINE)
    if baseline is not None:
        installed = list(command_entries(load_object(baseline)))
        saved = {hook["command"] for hook in installed}
        for token in tuple(mapping.values()):
            suffix = token.split(CLAUDE_TOKEN, 1)[1]
            mapping.update({command: token for command in saved if suffix in command})
    data = load_object((claude / "settings.json").read_bytes())
    plan.file("capture", source / SETTINGS, json_bytes(translate_commands(data, mapping)))
    plan.file("capture", source / STATUSLINE, (claude / "statusline.py").read_bytes())
