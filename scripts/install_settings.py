"""Render portable Claude settings and preserve user changes on reinstall."""

import copy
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
ORIGINAL = "claude-settings-original.json"  # The file as the first install found it.
ABSENT = object()
SHARED_RULES = ("hooks", "permissions")  # Settings --capture saves whole.
# Personal choices an earlier template shipped, as key paths. A machine that already has one keeps it.
RELEASED = (
    ("model",), ("enabledPlugins",), ("extraKnownMarketplaces",), ("modelSettings",), ("skipWorkflowUsageWarning",),
    ("remoteControlAtStartup",), ("crossSessionInbound",), ("inputNeededNotifEnabled",), ("agentPushNotifEnabled",),
    ("env", "ENABLE_CLAUDEAI_MCP_SERVERS"),
    ("permissions", "allow", "Bash(PYTHONIOENCODING=utf-8 python:*)"),
    ("permissions", "allow", "Bash(PYTHONIOENCODING=utf-8 python3:*)"),
    *(("skillOverrides", skill) for skill in (
        "kling-cli", "plugin-authoring", "keybindings-help", "dataviz", "anthropic-skills:docs",
        "anthropic-skills:deep-research", "anthropic-skills:morning", "anthropic-skills:google-workspace",
        "anthropic-skills:import-memory", "anthropic-skills:computer-use", "anthropic-skills:chrome-browser",
        "anthropic-skills:built-in-browser")),
)


def release(settings):
    """A copy of `settings` without the released values."""
    kept = copy.deepcopy(settings)
    for *parents, last in RELEASED:
        node = kept
        for name in parents:
            node = node.get(name, {})
        if last in node:
            node.remove(last) if isinstance(node, list) else node.pop(last)
    return kept


def changed_names(before, after):
    return ", ".join(key for key in before if after.get(key, ABSENT) != before[key])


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


def shipped(local, template):
    """The part of `local` whose keys the template already ships. The rest belongs to this machine's user."""
    if isinstance(local, dict) and isinstance(template, dict):
        return {key: shipped(value, template[key]) for key, value in local.items() if key in template}
    return local


def without(local, ours):
    """`local` minus the values Flowstate added. A value the user changed stays."""
    kept = {}
    for key, value in local.items():
        added = ours.get(key, ABSENT)
        if isinstance(value, dict) and isinstance(added, dict):
            value = without(value, added) or added
        elif isinstance(value, list) and isinstance(added, list):
            value = [entry for entry in value if entry not in added] or added
        if value != added:
            kept[key] = value
    return kept


def without_linked_hooks(settings, claude):
    """Drop each hook in the folder being unlinked. A hook whose file is gone would block every tool call."""
    folders = [os.path.normcase(f"{root}/hooks/") for root in (claude.as_posix(), "~/.claude", "$HOME/.claude")]
    hooks = {}
    for event, groups in settings.get("hooks", {}).items():
        for group in groups:
            left = [hook for hook in group["hooks"]
                    if not any(folder in os.path.normcase(hook.get("command", "")) for folder in folders)]
            if left:
                hooks.setdefault(event, []).append({**group, "hooks": left})
    return {key: hooks if key == "hooks" else value for key, value in settings.items() if key != "hooks" or hooks}


def sync_settings(plan, source, home):
    claude = home / ".claude"
    path, baseline, original = claude / "settings.json", *(home / ".flowstate" / name for name in (BASELINE, ORIGINAL))
    template = portable_settings(load_object((source / SETTINGS).read_bytes()))
    commands = command_map(template, claude)
    wanted = translate_commands(template, commands)
    current, previous = read_file(path), read_file(baseline)
    if current is not None:
        local = translate_commands(portable_settings(load_object(current)), commands)
        recorded = load_object(previous) if previous else {}
        old = release(recorded)
        if names := changed_names(recorded, old):
            print(f"KEPT settings Flowstate no longer sets, now yours to keep or delete: {names}")
        wanted_local = merge_defaults(local, old, wanted)
    else:
        wanted_local = wanted
    if current is not None and previous is None and read_file(original) is None:
        plan.file("settings-original", original, current)  # for --uninstall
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


def remove_settings(plan, source, home):
    """Take back what the installer added. The user's own values and later edits stay."""
    claude, state = home / ".claude", home / ".flowstate"
    path, status = claude / "settings.json", claude / "statusline.py"
    current, baseline, original = map(read_file, (path, state / BASELINE, state / ORIGINAL))
    if baseline is None:
        return
    own = load_object(original) if original else {}
    ours = without(load_object(baseline), own)
    if read_file(status) == (source / STATUSLINE).read_bytes():
        plan.file("snapshot", status, None)
    else:
        ours.pop("statusLine", None)  # An edited status line is the user's, and so is the setting that runs it.
    if current is not None:
        kept = without_linked_hooks(without(load_object(current), ours), claude)
        plan.file("settings", path, original if original and kept == own else json_bytes(kept) if kept else None)
    for name in (BASELINE, ORIGINAL):
        plan.file("settings-base", state / name, None)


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
    # The checkout is public, so only its own keys go back. Every hook and permission is a shared rule.
    ours = release(shipped(data, {**template, **{key: data[key] for key in SHARED_RULES if key in data}}))
    if names := changed_names(data, ours):
        print(f"SKIP capture your own settings stay out of the checkout: {names}")
    plan.file("capture", source / SETTINGS, json_bytes(translate_commands(ours, mapping)))
    plan.file("capture", source / STATUSLINE, (claude / "statusline.py").read_bytes())
